# Deploy as a Databricks App

::: tip TL;DR
The simplest production setup: deploy as a Databricks App and never
manage a token — the runtime injects OAuth credentials for the app's
service principal and `get_oauth_service()` turns them into a
self-refreshing provider.

- **Use it when** your users live in Databricks and you want the
  lowest-ops production deployment.
- **Not the tool for** running outside Databricks (see
  [Databricks Integration](./integration.md) for embedding anywhere) or
  local development (`make dev`).
:::

This guide shows how to deploy Graph Lagoon Studio as a [Databricks App](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/) — the simplest production setup, because **you never manage a token**. The app runs as its own service principal and Databricks injects OAuth credentials into the runtime; Graph Lagoon's built-in [`get_oauth_service()`](#authentication-zero-token) turns those into a self-refreshing `header_provider`.

## Why Databricks Apps

- **No static token.** No `databricks_token` / PAT to rotate or leak.
- **Native identity.** The app authenticates as its own service principal, with its own Unity Catalog permissions.
- **One command to ship.** `databricks apps deploy` builds and starts the app from your source.

## Authentication (zero-token)

At runtime, Databricks Apps automatically inject these environment variables for the app's service principal:

| Variable | Injected by | Used for |
|---|---|---|
| `DATABRICKS_HOST` | App runtime | Workspace URL (token endpoint + warehouse base URL) |
| `DATABRICKS_CLIENT_ID` | App runtime | OAuth M2M client id |
| `DATABRICKS_CLIENT_SECRET` | App runtime | OAuth M2M client secret |
| `DATABRICKS_APP_PORT` | App runtime | Port your server must listen on |

Graph Lagoon ships [`get_oauth_service()`](https://github.com/graphlagoon/graphlagoon), which reads `DATABRICKS_HOST` / `DATABRICKS_CLIENT_ID` / `DATABRICKS_CLIENT_SECRET` and performs the OAuth M2M `client_credentials` exchange, caching the token and refreshing it (with a 5-minute safety margin) before it expires. Pass `get_oauth_service().get_token` as the `header_provider`:

```python
from graphlagoon import create_mountable_app, get_oauth_service

create_mountable_app(
    header_provider=get_oauth_service().get_token,  # OAuth M2M, auto-refreshed
)
```

No `databricks_token` is needed in this mode — the `header_provider` takes precedence.

::: danger This token is your security boundary
The `header_provider` is process-wide: **every** query from **every** user
runs as this one service principal, whatever their own Unity Catalog grants
are. Two consequences to decide before you ship:

1. **Give the service principal `SELECT` only**, on the schemas you actually
   visualize — see [Grant the app access](#grant-the-app-access). The app's
   read-only validator is defense in depth; these grants are what make writes
   *impossible* rather than merely rejected, and they are the only thing
   guarding [`GRAPH_LAGOON_ALLOW_RAW_SQL_SCRIPTS`](./configuration.md) if you
   ever turn it on.
2. **Scope what it can reach** with `GRAPH_LAGOON_CATALOG_SCHEMAS` and
   `GRAPH_LAGOON_ENRICHMENT_SOURCES`: a query only ever reads tables a context
   declares, and an author with the "Create graph contexts" permission can
   only list tables from those sources (see
   [Query scope](./permissions.md#query-scope)).

The M2M exchange itself requests the `all-apis` scope, so the credential is
powerful: keep `GRAPH_LAGOON_DATABRICKS_TLS_VERIFY=true` (the default) and
never log the token.
:::

## Project structure

A Databricks App is a directory deployed to your workspace. Minimal layout:

```
my-graphlagoon-app/
├── app.py            # entry point — exposes `app` (the ASGI app)
├── app.yaml          # how Databricks runs the app
└── requirements.txt  # Python dependencies
```

### `app.py`

```python
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from graphlagoon import (
    create_mountable_app,
    add_mount_redirect,
    get_oauth_service,
    Settings,
)

settings = Settings(
    databricks_mode=True,
    # DATABRICKS_HOST is injected by the App runtime (no GRAPH_LAGOON_ prefix)
    databricks_host=os.environ["DATABRICKS_HOST"].replace("https://", ""),
    databricks_warehouse_id=os.environ["DATABRICKS_WAREHOUSE_ID"],
    databricks_catalog="main",
    databricks_schema="default",
    # No databricks_token — auth comes from the header_provider below.
    # Optional persistence on a Unity Catalog Volume:
    # databricks_volume_path="/Volumes/main/default/graphlagoon_snapshots",
)

graphlagoon_app = create_mountable_app(
    settings=settings,
    header_provider=get_oauth_service().get_token,
    mount_prefix="/graphlagoon",
)


# REQUIRED when mounting: Starlette does NOT run lifespan events of mounted
# sub-apps, and Graph Lagoon's lifespan is what applies database migrations
# (Alembic), starts the Lakebase token refresh, and closes the DB pool on
# shutdown. Delegate it from the parent app, or schema changes will never
# reach your database (e.g. "column ... does not exist" after an upgrade).
@asynccontextmanager
async def lifespan(app: FastAPI):
    async with graphlagoon_app.router.lifespan_context(graphlagoon_app):
        yield


app = FastAPI(title="Graph Lagoon Studio", lifespan=lifespan)

add_mount_redirect(app, "/graphlagoon")
app.mount("/graphlagoon", graphlagoon_app)
```

::: warning Mounted apps don't get lifespan events
If you skip the `lifespan` delegation above, the app still serves traffic —
but `create_tables()` (Alembic `upgrade head`) never runs, so a database
created by an older version stays on the old schema and queries fail with
errors like `column graph_contexts.default_behaviors does not exist`. If you
compose your own parent app, always delegate the mounted app's lifespan.
:::

> `DATABRICKS_WAREHOUSE_ID` is **not** auto-injected — set it yourself in `app.yaml` (see below) or hardcode it.

### `requirements.txt`

```
graphlagoon
```

### `app.yaml`

`app.yaml` defines the start command and any extra environment variables. The port **must** come from `DATABRICKS_APP_PORT`, which Databricks substitutes at runtime:

```yaml
command:
  - "uvicorn"
  - "app:app"
  - "--host"
  - "0.0.0.0"
  - "--port"
  - "$DATABRICKS_APP_PORT"

env:
  - name: "DATABRICKS_WAREHOUSE_ID"
    value: "your-warehouse-id"
  # Production: never let an anonymous request become the dev user
  - name: "GRAPH_LAGOON_DEV_MODE"
    value: "false"
  # Verify every identity with the workspace instead of trusting the
  # forwarded header (see "Verifying who is calling" below)
  - name: "GRAPH_LAGOON_AUTH_MODE"
    value: "databricks"
  # Disable PostgreSQL persistence (in-memory store), or configure a database / Lakebase instead
  - name: "GRAPH_LAGOON_DATABASE_ENABLED"
    value: "false"
  # Optional: grant these users full access to all contexts, explorations,
  # and query templates (comma-separated, case-insensitive).
  # See Configuration → Access Control.
  - name: "GRAPH_LAGOON_SUPERUSER_EMAILS"
    value: "admin@company.com"
```

`app.yaml` keys: `command` (the exec sequence — defaults to `python app.py` if omitted) and `env` (a list of `{name, value}` or `{name, valueFrom}` entries). Everything `Settings` reads with the `GRAPH_LAGOON_` prefix can also be set here as `env` entries instead of in `app.py`.

## Deploy

Using the [Databricks CLI](https://docs.databricks.com/aws/en/dev-tools/cli/):

```bash
# 1. Create the app (once)
databricks apps create graphlagoon

# 2. Sync your local source to the workspace
databricks sync --watch . /Workspace/Users/you@example.com/graphlagoon

# 3. Deploy from the synced source
databricks apps deploy graphlagoon \
  --source-code-path /Workspace/Users/you@example.com/graphlagoon
```

After deployment, Databricks starts the app using the `command` from `app.yaml`. Open the app URL shown in the Databricks UI and append the mount prefix — e.g. `https://<app-url>/graphlagoon/`.

### Grant the app access

The app's service principal needs permission on the resources it reads:

- **SQL Warehouse** — `CAN USE` on the warehouse referenced by `DATABRICKS_WAREHOUSE_ID`.
- **Unity Catalog** — `SELECT` on the catalog/schema/tables you visualize (and `READ VOLUME` / `WRITE VOLUME` if you set `databricks_volume_path` for snapshots).
- **Workspace SCIM (optional)** — only if you use [permission groups](./permissions.md) with `databricks_group` members: the principal must be able to read workspace SCIM Users (`GET /api/2.0/preview/scim/v2/Users`) to resolve a user's groups. Without the grant, lookups fail and only email members resolve (the admin area shows a banner). Entra groups provisioned into the workspace this way already work as Databricks groups, so a separate [identity-provider layer](./identity-provider.md) is not needed.

Grant these to the app's service principal from the app's **Authorization** settings or via `GRANT` statements.

### Verifying who is calling

The Databricks Apps proxy authenticates every caller (workspace SSO for the
browser, a Databricks OAuth token for scripts and the `mcp-bridge`) and
forwards the caller's e-mail in `X-Forwarded-Email`. By default
(`GRAPH_LAGOON_AUTH_MODE=header`) the app trusts that header as the proxy set
it. `GRAPH_LAGOON_AUTH_MODE=databricks` makes the app **verify** it: the
proxy also forwards the caller's token in `X-Forwarded-Access-Token`, and the
app asks the workspace whose token it is (`/api/2.0/preview/scim/v2/Me`) and
checks it is the forwarded e-mail. An agent token is then only accepted in
its owner's hands ([REST API](./rest-api.md#how-the-security-works-on-databricks-apps)).

Before switching the mode:

1. Enable **user authorization** on the app (the Databricks App's
   authorization settings; the scope that reads the current user,
   `iam.current-user:read`, is enough), so the proxy forwards
   `X-Forwarded-Access-Token`. Without it every request answers
   `401 IDENTITY_TOKEN_REQUIRED`.
2. Open the admin area (`/admin`, superusers) → **Environment** → *Identity*:
   it lists which forwarded headers the request carried (names only). When
   `x-forwarded-access-token` shows ✓, set `GRAPH_LAGOON_AUTH_MODE=databricks`
   in `app.yaml` and redeploy.
3. Keep the app's service principal credential (`DATABRICKS_CLIENT_ID` /
   `DATABRICKS_CLIENT_SECRET`) for the warehouse as before: it is the app's
   identity toward Databricks, never a user's.

`create_mountable_app` installs Graph Lagoon's `AuthMiddleware` on the mounted
app itself, so the sample `app.py` above needs nothing more for agent tokens
and the verification to work.

::: warning Least privilege is the outer security boundary
Every query runs as this **one** service principal — Unity Catalog's per-user
grants do not apply to what users do through the app. Whatever the principal
can read, any authenticated app user can read through free-form queries (see
[permissions](./permissions.md) to gate *who* may write them). So:

- Grant **`SELECT` only** — never `MODIFY`, and never on catalogs you do not
  visualize. The app's own read-only validator is defense in depth; the
  grants are what bound the blast radius of any bypass.
- Avoid catalog- or metastore-wide grants; enumerate the schemas the app
  actually needs.
- Consider [`GRAPH_LAGOON_MAX_QUERY_ROWS`](./configuration.md) to cap result
  sizes on top of the grants.

A future evolution is Databricks Apps **on-behalf-of-user** authorization
(scope `sql:restricted-query`), where each query would run read-only under
the end user's own Unity Catalog permissions — row filters and column masks
included. Graph Lagoon does not run queries OBO yet (it only uses the
forwarded user token to verify *who* is calling, see above); least-privilege
grants on the service principal are the mechanism today.
:::

## Persistence options

| Mode | How to enable | Use case |
|---|---|---|
| **In-memory** (default) | `GRAPH_LAGOON_DATABASE_ENABLED=false` | Development, demos — resets on restart |
| **Snapshots on a Volume** | `databricks_volume_path=/Volumes/...` | Stores explorations as gzipped JSON in Unity Catalog |
| **Lakebase** (managed Postgres) | `lakebase_enabled=true` + instance name | Production on Databricks Apps |
| **External Postgres** | `database_enabled=true` + `database_url` | Self-hosted deployments |

### Lakebase (recommended for production)

[Lakebase](https://docs.databricks.com/aws/en/oltp/) is Databricks-managed PostgreSQL, and the recommended persistence layer for a Databricks App because — like the warehouse OAuth — **you never manage a database password**. Graph Lagoon mints a short-lived OAuth credential from the app's service principal and refreshes it transparently: every 50 minutes in a background loop, with exponential-backoff retries on failure, plus an on-demand refresh if it detects an auth error mid-request.

Install the extra and enable it:

```
# requirements.txt
graphlagoon[lakebase]
```

```yaml
# app.yaml
env:
  - name: "GRAPH_LAGOON_LAKEBASE_ENABLED"
    value: "true"
  - name: "GRAPH_LAGOON_LAKEBASE_INSTANCE_NAME"
    value: "my-lakebase-instance"
  # Optional — defaults to the instance name:
  - name: "GRAPH_LAGOON_LAKEBASE_DATABASE_NAME"
    value: "graphlagoon"
  # Optional — sets the Postgres search_path:
  - name: "GRAPH_LAGOON_DEFAULT_POSTGRES_SCHEMA"
    value: "graphlagoon"
```

Setting `lakebase_enabled=true` implies `database_enabled=true`. The app's service principal needs permission on the Lakebase instance.

## Troubleshooting

**`KeyError: 'DATABRICKS_HOST'` at startup** — you're running outside a Databricks App (the var isn't injected locally). For local testing, export `DATABRICKS_HOST`, `DATABRICKS_CLIENT_ID`, `DATABRICKS_CLIENT_SECRET`, and `DATABRICKS_WAREHOUSE_ID` yourself, or use a static `databricks_token` (see [Databricks Integration → Static Token](/guide/integration#static-token)).

**401 / 403 from the warehouse** — the OAuth token is being minted but the app's service principal lacks permission. Grant it `CAN USE` on the warehouse and `SELECT` on the tables.

**App starts but is unreachable** — make sure the server binds `0.0.0.0` and uses `$DATABRICKS_APP_PORT` (not a hardcoded port) in `app.yaml`.

**`column ... does not exist` after upgrading** (e.g. `graph_contexts.default_behaviors`) — database migrations run in Graph Lagoon's lifespan, and Starlette does not run lifespan events of mounted sub-apps. Your parent `app.py` is missing the `lifespan` delegation shown in [`app.py`](#app-py) above. Add it and redeploy — pending Alembic migrations are applied on the next startup. To unblock the database immediately (or if you can't redeploy right away), apply the missing columns by hand via `psql`; the statements are idempotent:

```sql
-- If GRAPH_LAGOON_DEFAULT_POSTGRES_SCHEMA is set, first:
-- SET search_path TO graphlagoon;
ALTER TABLE graph_contexts
    ADD COLUMN IF NOT EXISTS default_behaviors JSON DEFAULT '{}';
ALTER TABLE query_templates
    ADD COLUMN IF NOT EXISTS visibility VARCHAR(10) NOT NULL DEFAULT 'shared';
-- Keep Alembic's bookkeeping consistent (only if the table exists):
UPDATE alembic_version SET version_num = '008';
```

Alternatively, run the migrations from your machine against the app's database: `GRAPH_LAGOON_DATABASE_ENABLED=true GRAPH_LAGOON_DATABASE_URL=postgresql+asyncpg://... alembic upgrade head` from the `api/` directory.

## References

- [Get started with Databricks Apps](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/get-started)
- [Configure app execution with `app.yaml`](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/app-runtime)
- [Deploy a Databricks app](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/deploy)
- [Configure authorization in a Databricks app](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/auth)
