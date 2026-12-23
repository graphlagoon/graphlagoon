# Python API Reference

::: tip TL;DR
The reference for **embedding** Graph Lagoon in your own FastAPI or
Databricks app: entry points, auth hooks, and the three extension
registries.

- **Use it when** you're mounting the studio inside an existing app,
  plugging in your auth, or registering similarity / REST / precomputed
  providers.
- **You don't need it** to just run the studio — `graphlagoon serve` and
  environment variables ([Configuration](./configuration.md)) cover the
  standalone case entirely.
:::

Everything the `graphlagoon` package exports for embedding the studio in
your own FastAPI application. This page is the map: signatures, the
contracts that aren't obvious from them, and links into the deep guides
that cover each subsystem. If you only read one section, read the
[mounting checklist](#the-mounting-checklist) — it covers the four things
every embedder gets wrong.

```python
from graphlagoon import (
    create_app, create_mountable_app, create_api_router,
    create_frontend_router, add_mount_redirect, add_mcp_oauth_routes,
    configure_auth, get_oauth_service,
    register_similarity_endpoint, register_rest_connection,
    register_precomputed_graph_provider, volume_provider,
    Settings, get_settings,
)
```

## Entry points

### `create_mountable_app(...)` — embed in your app

```python
def create_mountable_app(
    settings: Settings | None = None,
    include_frontend: bool = True,
    mount_prefix: str = "/",
    header_provider: HeaderProvider | None = None,
    user_provider: UserProvider | None = None,
    databricks_catalog: str | None = None,
    databricks_schema: str | None = None,
    catalog_schemas: list[tuple[str, str]] | None = None,
    similarity_endpoints: list | None = None,
    rest_connections: list | None = None,
    precomputed_graph_providers: list | None = None,
    enrichment_providers: list | None = None,
    table_providers: list | None = None,
) -> FastAPI
```

Builds a complete sub-application (API + SPA + static assets + `/health`)
meant for `parent.mount(prefix, ...)`. The full walkthrough lives in
[Databricks Integration → Minimal Setup](/guide/integration#minimal-setup).

### `create_app(...)` — standalone

Same options minus `mount_prefix`/`user_provider`, plus `cors_origins`.
The differences that matter:

| | `create_app` | `create_mountable_app` |
|---|---|---|
| Mount path | fixed `/graphlagoon` (`/` redirects) | your `mount_prefix` |
| CORS middleware | yes (`cors_origins` or `*`) | no — the parent decides |
| Auth middleware | **installed** | **not installed** (see below) |
| Identity hook | `configure_auth()` directly | `user_provider=` argument |

### Routers à la carte

`create_api_router(settings)` returns just the `/api/...` routers (included in
your app, they appear in your app's own `/docs`; mounted with
`create_mountable_app`, they are documented at `{prefix}/docs` instead — see
[REST API & Integrations](./rest-api.md#the-reference-openapi-and-swagger));
`create_frontend_router(...)` serves the SPA with config injection.
Combining them yourself means the `configure_*` wiring
`create_mountable_app` does is on you — see
[Integration → API-only](/guide/integration#api-only). The frontend router
registers a catch-all route: include it **last**.

## The mounting checklist

Four requirements, each with a silent failure mode:

**1. Delegate the lifespan** (mandatory with `database_enabled` or
`lakebase_enabled`). Starlette never runs a mounted app's lifespan, and
that's where migrations run and the Lakebase token refresh lives. Skipping
it produces `column ... does not exist` at first request.

```python
graphlagoon_app = create_mountable_app(settings=settings, mount_prefix="/graphlagoon")

@asynccontextmanager
async def lifespan(app: FastAPI):
    async with graphlagoon_app.router.lifespan_context(graphlagoon_app):
        yield

app = FastAPI(lifespan=lifespan)
```

**2. Match `mount_prefix` to the actual mount path.** It drives the SPA's
router base and API prefix; a mismatch renders a blank page.

**3. Add the redirect before mounting.**
`add_mount_redirect(app, "/graphlagoon")` makes the no-trailing-slash URL
work. It must be called **before** `app.mount(...)`.

**4. Auth comes with the mounted app.** `create_mountable_app` installs
`AuthMiddleware` on the app it returns (agent tokens, the sign-in session and
`auth_mode=databricks` live there). Pass `install_auth_middleware=False` only
when your host installs `AuthMiddleware` itself — see the next section.

**With MCP over OAuth** (`mcp_oauth_enabled`), also call
`add_mcp_oauth_routes(app, "/graphlagoon")` before mounting: it serves the
OAuth discovery documents at the host's root, where some MCP clients look
first. It does nothing while OAuth is off. See
[MCP over OAuth](./agents-mcp-oauth.md#mounted-inside-your-own-app).

## Authentication: `configure_auth` and `UserProvider`

```python
UserProvider = Callable[[Request], str | ExternalIdentity | Awaitable[str | ExternalIdentity]]

def configure_auth(user_provider: UserProvider | None = None) -> None
```

A `UserProvider` maps an incoming request to the user's email — the
identity that owns contexts and explorations, matches
[superusers](/guide/configuration#superusers), and receives shares. Plug
your existing auth in:

```python
# Your middleware already authenticated the request:
configure_auth(lambda request: request.state.current_user.email)

# Or async:
async def provider(request):
    return (await get_user_from_token(request.headers["authorization"])).email
configure_auth(provider)
```

Resolution order at request time: an agent token (`glt_…`) → your provider
→ the request's own identity (the `x-forwarded-email` header as the proxy set
it; with [`auth_mode=databricks`](/guide/configuration#identity-verification)
verified with the workspace, or a Bearer user token, or the sign-in session)
→ in `dev_mode`, the fallback `dev@graphlagoon.local` → otherwise the request
is rejected.

::: warning The provider only runs inside `AuthMiddleware`
`create_mountable_app` installs the middleware on the mounted app, so
`create_mountable_app(user_provider=...)` works as is. If your host installs
`AuthMiddleware` itself (it covers the mounted routes too, and the mounted
copy then steps aside), pass `install_auth_middleware=False`:

```python
from graphlagoon.middleware.auth import AuthMiddleware  # not in __all__

app = FastAPI(lifespan=lifespan)
app.add_middleware(AuthMiddleware)
app.mount("/graphlagoon", create_mountable_app(install_auth_middleware=False, ...))
```

Alternatively, skip Graph Lagoon's middleware entirely and have your own
middleware set `request.state.user_email` — Starlette propagates request
state into mounted apps, and every handler reads it. Without any middleware,
an agent token or `auth_mode=databricks` answers `500 AUTH_MISCONFIGURED`
rather than silently falling back to the header.
:::

Two more behaviors worth knowing:

- **A provider that raises rejects the request** with
  `401 AUTH_PROVIDER_FAILED` (it never falls through to the forgeable
  header). A provider that returns `None` lets the header resolution run.
- **`dev_mode` defaults to `true`.** A deployment that forgets
  `GRAPH_LAGOON_DEV_MODE=false` authenticates every anonymous request as
  the dev user. Set it explicitly in production; the server logs a warning
  at startup when Databricks mode runs with `dev_mode` on.

The provider is a process-wide global: one per interpreter, cleared with
`configure_auth(None)`.

### Claims from an identity provider: `ExternalIdentity`

The full setup (IdP roles, groups, inspector, settings) is in [Use an identity provider as a first layer](./identity-provider.md).

When an identity layer sits in front of graphlagoon (Entra ID, Okta, Keycloak,
your own OIDC gate), the provider can hand over the roles or groups that layer
returned, so an admin can map them to [groups](./permissions.md#groups-from-your-identity-provider):

```python
from graphlagoon import ExternalIdentity, configure_auth

def provider(request):
    dbx_email = databricks_session_email(request)   # who queries the data
    entra = read_entra_session(request)              # validated by your app at login
    if entra is None:
        return dbx_email                             # no identity layer: as before
    return ExternalIdentity(
        email=dbx_email,
        claims={"roles": entra["roles"], "groups": entra.get("groups", [])},
        idp_email=entra["email"],
    )

configure_auth(provider)
```

- `email` stays the identity: it owns explorations, matches superusers and
  receives shares. Claims only **add** group memberships.
- `idp_email`, when given, must be the same person as `email`
  (case-insensitive), or the request is `401 IDENTITY_MISMATCH`. This catches two
  independent sign-ins (the IdP's and Databricks') belonging to different people
  on the same browser. Turn it off with `GRAPH_LAGOON_AUTH_IDP_EMAIL_MUST_MATCH=false`
  only when the two e-mails legitimately differ.
- graphlagoon does not validate IdP tokens: your app did that at login. Claims
  travel in process, never in a header.
- Claims are normalized to `claim:value`, lowercased, at most 500 per request,
  and stored on the user for checks made while the person is not on the request.
- An `ExternalIdentity` needs `AuthMiddleware` (installed by
  `create_mountable_app`). Without it the request is `500 AUTH_MISCONFIGURED`,
  rather than the claims being silently ignored.

## Warehouse auth: `HeaderProvider` and Databricks OAuth

```python
HeaderProvider = Callable[[], str | Awaitable[str]]
```

A zero-argument callable returning a **bearer token string** (not a header
dict); the framework wraps it as `Authorization: Bearer <token>` on every
warehouse call. It takes precedence over `settings.databricks_token`, and
is the way to do token refresh:

```python
from graphlagoon import create_mountable_app, get_oauth_service

app = create_mountable_app(
    header_provider=get_oauth_service().get_token,  # cached, auto-refreshing
    ...,
)
```

`get_oauth_service()` returns a cached `DatabricksOAuthService` configured
from the `DATABRICKS_HOST` / `DATABRICKS_CLIENT_ID` /
`DATABRICKS_CLIENT_SECRET` environment variables that a Databricks App
injects — the zero-token setup described in
[Databricks Apps → Authentication](/guide/databricks-apps). You can also
construct `DatabricksOAuthService(workspace_url, client_id, client_secret)`
yourself. Tokens are cached with a five-minute expiry margin;
`refresh_token()` forces a re-exchange.

::: warning
This provider is process-wide: every user's query runs as that one service
principal, not as themselves. Grant it **`SELECT` only** on the schemas you
visualize and bound its reach with `GRAPH_LAGOON_CATALOG_SCHEMAS` — see
[Databricks Apps → Authentication](/guide/databricks-apps#authentication-zero-token)
and [Query scope](/guide/permissions#query-scope).
:::

## Extension registries

Four registries let the parent app plug custom capabilities in. Each has
a dedicated guide; the signatures and registration gotchas are summarized
here.

### Similarity endpoints

```python
register_similarity_endpoint(SimilarityEndpointSpec(
    name="embedding-knn",
    description="Nearest neighbours by embedding",
    endpoint="/my/similarity/knn",   # absolute path on YOUR app
    params=[SimilarityEndpointParam(name="k", type="int", default=10)],
))
```

Graph Lagoon only advertises the endpoint; your app implements it and the
browser calls it directly. Contract and parameter types:
[Similarity System](/guide/similarity#registering-endpoints). Registering
the same name twice silently overwrites — the one registry that does.

### REST connections

```python
register_rest_connection(RestConnectionSpec(
    name="fraud-api",
    ui=RestConnectionUI(label="Fraud Graph Service"),
    base_url="https://fraud.internal",
    response_mapper=my_mapper,
))
```

Validated eagerly at registration (name pattern, URL, callables); a
different spec under an existing name raises. Capabilities (expand,
subgraph, node fetch, discovery) come from which builders you declare —
there is no override flag. Secrets never reach the browser: only the UI
payload is exposed. Full contract:
[REST Connections](/guide/rest-connections#registering-connections).

### Precomputed graph providers

```python
register_precomputed_graph_provider(PrecomputedGraphProvider(
    name="volume-bfs",
    resolve=my_async_resolver,          # must be async def
    params=[ParamSpec(name="depth", type="int", min=1, max=4, default=2)],
))
```

Providers form a chain consulted in order; `resolve` returning `None`
declines to the next one. `resolve` must be `async def` (checked at
registration), `delete` requires `save`, and the param names `precomputed`,
`style`, `exploration` and the `layout*` prefix are reserved. The built-in
`volume_provider(writable=False)` is the right shape for a store fed by a
batch job. Chain semantics, guarantees, and six worked examples:
[Precomputed Graphs](/guide/precomputed-graphs#writing-a-provider).

### Enrichment providers

An enrichment provider adds properties to the edges or nodes on screen after a query, like a context's
[enrichment query](/guide/bring-your-own-data#enrich-from-databricks-tables), but computed by your code instead
of SQL on the warehouse — typically a lookup in Lakebase. You register it; a context author picks it in
the context's **Sources** ([Enrich from a provider](/guide/bring-your-own-data#enrich-from-a-provider)).

```python
from graphlagoon import (
    EnrichmentProvider, EnrichmentProviderError, EnrichmentProviderRequest, ParamSpec,
    create_mountable_app,
)

async def kyc_profile(request: EnrichmentProviderRequest) -> dict[str, dict]:
    # request.target is "nodes" or "edges"; request.nodes / request.edges are plain dicts
    # ({node_id, node_type, properties} / {edge_id, src, dst, relationship_type, properties}).
    ids = [n["node_id"] for n in request.nodes]
    ...  # read your source, binding `ids` as a parameter
    # request.params holds the declared parameters, typed: {"as_of_days": 30, "source": "internal"}
    return {"acc-1": {"kyc_tier": "high", "kyc_score": 0.91}}   # id -> new properties

app = create_mountable_app(
    enrichment_providers=[EnrichmentProvider(
        name="lakebase-kyc",            # lowercase slug; what contexts store
        enrich=kyc_profile,             # must be async def
        targets=("nodes",),             # what it can enrich
        label="KYC profile (Lakebase)",
        description="KYC tier and score of each account, from the KYC table. Use before "
                    "grouping or filtering by risk; one indexed read per batch.",
        timeout_seconds=15,
        params=[                        # optional: what a context (and a run) may set
            ParamSpec("as_of_days", type="int", default=30, min=1, max=365,
                      description="How far back a KYC review still counts"),
            ParamSpec("source", choices=["bureau", "internal"], default="internal"),
        ],
        columns=("kyc_tier", "kyc_score"),   # optional: the properties it writes
        applies_to=lambda context: context.edge_table_name.startswith("main.fraud."),  # optional
    )],
)
```

**Parameters.** `params` takes the same `ParamSpec` a
[precomputed graph provider](#precomputed-graph-providers) declares: `type` (`str`, `int`, `float`, `bool`),
`default` or `required`, `choices`, `min` / `max`, `max_length`, `description`. A context author sets values
in the entry (`provider.params`) and lists in `provider.runtime_params` the parameters whoever runs it by hand
(a person in **Your data**, or an AI agent) may change. Nothing is changeable at run time unless the author
listed it, and an automatic run always uses the context's values. `request.params` then holds every declared
name, coerced to its type and inside its bounds; a value outside them is refused when the context is saved and
when it runs (`ENRICHMENT_PARAM_INVALID`), before your code is called. A coerced `str` is still user text:
bind it, never interpolate it; give `choices` to anything that picks a table or a column and `min` / `max` to
anything that becomes a limit or a window.

**Declared columns.** With `columns`, the form, **Your data** and `describe_context` say what the provider
adds before anyone runs it, and any other key it returns is dropped (and logged). Leave it out and whatever is
returned becomes a property.

**Which contexts.** `applies_to(context)` returning false refuses the provider for that context, when its
entry is saved and on every run (`ENRICHMENT_PROVIDER_NOT_ALLOWED`). Without it, anyone who may attach
enrichments can attach it to any context.

**Identity.** `request.user_email` is always the caller. `request.user_token` is the caller's own access
token when the request carried one (the Databricks Apps proxy's `X-Forwarded-Access-Token`), so the service
you call can apply that person's permissions; it is `None` otherwise, and always `None` for an agent run. With
`None` your code has only the app's credentials: authorize by `user_email`.

**What reaches it.** Ids and types always. Node properties only when the entry sets `node_props`, edge
properties only when it sets `edge_props`: say in the `description` when your provider needs them.

**The framework guarantees** that the caller can read the context, that at most
`GRAPH_LAGOON_ENRICHMENT_MAX_KEYS` targets arrive per call, and that the target is one you declared. It drops
returned ids that were not sent, keeps at most `GRAPH_LAGOON_ENRICHMENT_MAX_ROWS` rows (marking the result
truncated), coerces values to JSON scalars (anything else becomes its `str`), and cancels the call after
`timeout_seconds` (`ENRICHMENT_PROVIDER_TIMEOUT`).

**You owe**: binding ids as parameters, never interpolating them into SQL; row-level authorization narrower
than the context (`request.user_email` is given); never blocking the event loop — a synchronous driver call
inside `enrich` cannot be cancelled by the timeout, so use an async driver or `asyncio.to_thread`. Raise
`EnrichmentProviderError("…")` for a message the user should read; any other exception reaches the user as
*The provider failed* and is logged with the provider's name.

A Lakebase lookup, as a starting point (not shipped, not tested here; adapt the connection to how your app
reaches Lakebase):

```python
import asyncpg

async def kyc_profile(request: EnrichmentProviderRequest) -> dict[str, dict]:
    ids = [n["node_id"] for n in request.nodes]
    conn = await asyncpg.connect(LAKEBASE_DSN)   # e.g. a token from generate_database_credential
    try:
        rows = await conn.fetch(
            "SELECT account_id, tier, score FROM kyc.profiles WHERE account_id = ANY($1::text[])", ids,
        )
    except asyncpg.PostgresError as e:
        raise EnrichmentProviderError("The KYC table could not be read") from e
    finally:
        await conn.close()
    return {r["account_id"]: {"kyc_tier": r["tier"], "kyc_score": float(r["score"])} for r in rows}
```

`enrichment_providers` is the complete list: each `create_mountable_app` / `create_app` call replaces the
providers registered before. Registered providers are listed in `/api/config` (`enrichment_providers`: name,
label, description, targets, parameters, columns — never anything operational). The dev server registers a
pure-Python demo, `graphlagoon/dev/enrichment_demo.py`.

**Write the `description` for someone choosing.** It is what a context author reads when picking the
provider, what people and [AI agents](./agents-mcp.md#enrichments) read for an entry whose author wrote none,
and what the form's *Ask an AI* prompt gives the assistant. Say what it adds, when to use it, and what it
costs (slow, rate-limited, needs node properties).

**Known limits** (yours to handle):

- No cache, de-duplication or rate limit. An entry set to run after every query calls your code on every
  query and expand of every user. Cache inside the provider when the service behind it is slow or metered.
- A value cannot be cleared: a `None` is ignored, and a value the item already has stays unless the entry
  says **Replace values**.
- Lists and objects become their text. Return scalars; for many rows about one item, register a
  [table provider](#table-providers).
- A synchronous call inside `enrich` blocks the server and is not cancelled by the timeout.
- An agent's run over a whole exploration stops after 20 batches or 120 seconds and reports `truncated`; a
  batch that fails after others succeeded keeps what those returned (`partial: true`).

### Table providers

A table provider returns **rows about one node or edge**: the transactions of this account from the ledger
service, the tickets of this customer. Registering one does not make it usable anywhere yet. A context has to
**declare it as a table source** ([Bring your own data → Declare a table source](./bring-your-own-data.md#declare-a-table-source)),
which takes the *Create graph contexts* permission; from then on, and only in that context:

- a right-click action shows its rows ([Table from a provider](./context-menu-actions.md#table-provider)), in
  the same window as a query template's table, with CSV export and **Add to case**, on a case canvas too;
- [AI agents](./agents-mcp.md#a-context-as-a-data-catalog) find it with `describe_context` and ask it with
  `query_source`, or run the action with `run_entity_action`.

```python
from graphlagoon import (
    ColumnSpec, ParamSpec, TableProvider, TableProviderError, TableProviderRequest, TableProviderResult,
    create_mountable_app,
)

async def tx_history(request: TableProviderRequest) -> TableProviderResult:
    # request.params: {"account": "acc-1", "days": 90}; request.row_limit: how many rows to return
    # request.target: the clicked item, {"type": "node", "id": "acc-1", "node_type": "Account"} (no
    # properties) — and {} when an agent asks the source directly: read ids from params, not from here.
    try:
        rows = await ledger.transactions(request.params["account"], request.params["days"],
                                         limit=request.row_limit + 1, token=request.user_token)
    except LedgerDown as e:
        raise TableProviderError("The ledger service is not answering") from e
    return TableProviderResult(
        columns=["at", "amount", "counterparty"],
        rows=[[r.at, r.amount, r.counterparty] for r in rows],   # lists, or dicts keyed by column
    )

app = create_mountable_app(
    table_providers=[TableProvider(
        name="tx-history",
        run=tx_history,                 # must be async def
        targets=("node",),              # "node" and/or "edge"
        label="Transactions (ledger)",
        description="Transactions of one account from the ledger service, newest first. "
                    "Use for an account's recent activity; one call per click.",
        params=[
            ParamSpec("account", required=True, description="Account id"),
            ParamSpec("days", type="int", default=90, min=1, max=365, description="How many days back"),
        ],
        columns=(                       # optional: what it returns, for whoever reads it
            "at", "counterparty",
            ColumnSpec("amount", type="float", description="Amount moved; negative is a debit", unit="BRL"),
        ),
        timeout_seconds=20,
    )],
)
```

**Who sets each parameter.** The context's entry gives its own values and lists the parameters a caller may
set. One it does not list always takes the context's value (or your default): nobody downstream changes it.
One it lists comes from, in order: a value the action **fixes**, the value typed in the table window or passed
by an agent, the action's **binding** to the clicked item (`{node_id}`, `{prop:x}`), the context's value, your
default. A required parameter with no value means your code is not called: the window, or the agent's error,
asks for it.

**`columns`** describes what you return to whoever reads it before running anything: plain names, or
`ColumnSpec(name, type, description, unit)`. It is documentation, shown in the context's **Sources**, the action editor
and an agent's `describe_context`; nothing is checked against it and an undeclared column is returned all the
same. An enrichment provider's `columns` takes `ColumnSpec` too (there, an undeclared key is dropped).

**`about`, `origin` and `data_until`** are optional, and make a source easier to find and to trust
([Sources](./sources.md#register-an-api)). `about="account"` names the parameter that takes the item's id: agents then
get your source offered for an entity with no action written for it, and may pass only the id.
`origin=Origin("api" | "topic" | "database" | "computed", "Ledger API", max_age_minutes=…)` says where it reads
from: a name, since it is shown to everyone who reads the context (a URL is refused at startup). An enrichment
provider takes `origin` too. Return `TableProviderResult(data_until=…)` when the data is not live; past `max_age_minutes` the
source is shown as late. Graph Lagoon keeps how the last question to each source went (time, duration, and the code of a
failure, never its message) and shows it on the context's page and to agents.

**The framework guarantees** that the context declares a source for your provider and the caller can read
that context, that the clicked item's kind is one you declared, that `applies_to(context)` (when given)
accepted the context (when the source is declared and on every call), and that `request.params` holds only
declared names, typed and inside their bounds. Afterwards it keeps at most `row_limit` rows (more are cut and
the table says so), turns every cell into text, and cancels the call after `timeout_seconds`
(`TABLE_PROVIDER_TIMEOUT`). The clicked item's properties are **not** sent: what you need from the item
arrives as a bound parameter, so the action's author decides what leaves.

**You owe** the same as for an enrichment provider: bind values, authorize by `user_email` (and use
`user_token` when it is there), honour `row_limit` at the source, do not block the event loop. Raise
`TableProviderError("…")` for a message the user should read.

`table_providers` is the complete list, replaced on every `create_mountable_app` / `create_app` call, and
listed in `/api/config` (`table_providers`: name, label, description, targets, parameters). The
`description` is what the action editor shows, what its *Ask an AI* prompt gives the assistant, and what an
agent reads in `list_entity_actions`. The dev server registers `demo-activity`
(`graphlagoon/dev/enrichment_demo.py`).

::: tip Registries are process-wide
Similarity, REST, and precomputed registrations — like the auth provider —
live in module globals shared by every app instance in the process. The
precomputed chain is the exception: `create_mountable_app` resets it on
every call, so passing `precomputed_graph_providers=None` keeps the
default `volume_provider()` while `[]` disables precomputed graphs.
:::

## `Settings` and `get_settings`

`Settings` is a Pydantic settings class reading `GRAPH_LAGOON_*`
environment variables (and `.env`); every field can also be set in code:

```python
from graphlagoon import Settings, create_mountable_app

settings = Settings(
    databricks_mode=True,
    databricks_host="adb-123.azuredatabricks.net",
    databricks_warehouse_id="abc123",
    database_enabled=True,
)
app = create_mountable_app(settings=settings, ...)
```

The full variable-by-variable reference is
[Configuration](/guide/configuration). Behaviors to know:

- `lakebase_enabled=True` forces `database_enabled=True` and requires
  `lakebase_instance_name` — enforced at construction.
- Some Databricks fields are validated **lazily**: a missing
  `databricks_warehouse_id` surfaces at the first query, not at startup.
- A missing `databricks_token` is fine when a `header_provider` is
  supplied.
- `get_settings()` is cached (`lru_cache`); tests that mutate env vars
  must call `get_settings.cache_clear()`.
- Passing `databricks_catalog`/`databricks_schema`/`catalog_schemas` to an
  app factory rebuilds the `Settings` object — the instance you passed is
  not the one used afterwards.

## Data models

The vocabulary used by precomputed providers and anything constructing
graphs in Python:

```python
class Node:  node_id: str; node_type: str; properties: dict | None
class Edge:  edge_id: str; src: str; dst: str; relationship_type: str
             properties: dict | None

class PrecomputedGraphData:   nodes: list[Node]; edges: list[Edge]
                              truncated: bool = False
class PrecomputedGraphSource: kind: "cypher"|"sql"|"subgraph"|"manual"
                              query: str | None
class PrecomputedGraphPayload: ...   # envelope: name, context_id, counts,
                                     # source, created_by, graph
```

Two rules save real debugging time:

- These are the **internal** field names. The REST-connection wire format
  is different by design (`id`/`label`, `source`/`target`) — your
  `response_mapper` translates between them; see
  [REST Connections → Response Contract](/guide/rest-connections#the-response-contract).
- Never hand-assemble a `PrecomputedGraphPayload`. Use
  `PrecomputedGraphResult.from_graph(...)`, which derives the counts,
  version, and completeness flags; `from_raw(...)` accepts bytes that are
  already `gzip(json(payload))` and streams them through untouched.

## Importable from submodules

Useful symbols that are intentionally not in the top-level `__all__`:

| Symbol | Module | Why you'd need it |
|---|---|---|
| `AuthMiddleware` | `graphlagoon.middleware.auth` | Host-level auth when mounting |
| `get_current_user` | `graphlagoon.middleware.auth` | Your own routes sharing Graph Lagoon identity |
| `clear_registry` / `clear_rest_registry` / `clear_precomputed_graph_registry` | respective registry modules | Test isolation |
| `is_superuser` | `graphlagoon.utils.authz` | Reusing the superuser check |
