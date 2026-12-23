# Connect an MCP client with OAuth (CIMD or DCR)

::: tip TL;DR
Instead of creating a token on the Agents page and pasting it into the client,
the person adds the server URL, the client opens the browser, the person
clicks **Allow** on a Graph Lagoon page, and the client gets its own token.
Graph Lagoon is the OAuth authorization server: the client registers itself
by publishing a metadata document (**CIMD**) or by calling `POST /register`
(**DCR**).

- **Use it when** people connect MCP clients that support the MCP
  authorization flow (Claude Code, the Claude.ai custom connectors, VS Code…)
  and you would rather they never handle a `glt_…` token.
- **Not the tool for** systems without a person to click *Allow* (an
  alerting engine, a nightly job): give those a [pasted token](./agents-mcp.md#connect-an-agent).
  Not for reaching the app through the Databricks Apps proxy either: keep the
  [bridge](./agents-mcp.md#on-databricks-apps-the-local-bridge) there.
- **Needs** [agents](./configuration.md#ai-agents) on, the `mcp` extra,
  `GRAPH_LAGOON_MCP_OAUTH_ENABLED=true`, a public HTTPS
  `GRAPH_LAGOON_MCP_OAUTH_ISSUER_URL`, and the `investigation.agent`
  [permission](./permissions.md) for whoever clicks *Allow*.
:::

## How it works

```
MCP client ──► POST {issuer}/mcp, no token
           ◄── 401  WWW-Authenticate: Bearer resource_metadata="…"
           ──► GET the discovery documents (/.well-known/…)
           ──► CIMD: client_id is a URL to its metadata │ DCR: POST /register
           ──► opens the browser at {issuer}/authorize (PKCE)
                 person ──► consent page {issuer}/oauth/consent
                              └─ behind the app's login (Entra ID, Databricks…)
                        ──► Allow
           ◄── redirect to the client with code, state, iss
           ──► POST {issuer}/token (code + PKCE verifier)
           ◄── access token glt_… (short) + refresh token glr_… (rotates)
           ──► POST {issuer}/mcp  Authorization: Bearer glt_…
```

- **CIMD and DCR identify the program, not the person.** The person is
  identified once, on the consent page, by the app's normal login. A token
  from that click acts with that person's access, like a token they created on
  the Agents page.
- **An OAuth connection is an agent token.** It is listed on the Agents page
  ("via OAuth"), counts against the same rate limit, is audited as
  `agent.read`, and stops working when its owner loses `investigation.agent`
  (403 `AGENT_PERMISSION_REVOKED`). It has scope **user**: every case its owner
  can read. Tokens limited to some cases, or with the author scope, are
  created on the Agents page.
- **Access tokens are short-lived** (`GRAPH_LAGOON_MCP_OAUTH_ACCESS_TOKEN_MINUTES`,
  60 by default); the client renews them with its refresh token, which
  changes on every use. The connection lasts
  `GRAPH_LAGOON_MCP_OAUTH_REFRESH_DAYS` (30, capped by
  `GRAPH_LAGOON_AGENT_TOKEN_MAX_DAYS`); after that the person clicks *Allow*
  again.
- **Pasted tokens keep working**, on the same `/mcp`, next to OAuth.

## CIMD or DCR?

Both are on by default; a client uses whichever it supports.

| | CIMD (Client ID Metadata Document) | DCR (Dynamic Client Registration, RFC 7591) |
|---|---|---|
| How the client registers | Its `client_id` is an HTTPS URL; Graph Lagoon fetches the JSON there | It calls `POST {issuer}/register` and gets a `client_id` |
| What the consent page shows | The client's name and **the domain of that URL** | The name the client gave itself, marked **unverified** |
| Stored | Nothing (the document is fetched, cached 5 minutes) | One row per registration (`oauth_clients`), listed in the admin area |
| In the MCP spec | Preferred | Optional, deprecated since the 2026-07-28 revision, still widely used |
| Switch | `GRAPH_LAGOON_MCP_OAUTH_CIMD_ENABLED` | `GRAPH_LAGOON_MCP_OAUTH_DCR_ENABLED` |

A DCR client can call itself anything, which is why the page says
*unverified*: the person should only allow a connection they started
themselves, just now. Turning DCR off leaves only clients that publish a
metadata document.

## Turn it on

```bash
GRAPH_LAGOON_AGENTS_ENABLED=true
GRAPH_LAGOON_MCP_OAUTH_ENABLED=true
GRAPH_LAGOON_MCP_OAUTH_ISSUER_URL=https://graphs.example.com/graphlagoon
# Optional: web-based clients you allow to receive the answer
GRAPH_LAGOON_MCP_OAUTH_REDIRECT_HOSTS=localhost,127.0.0.1,claude.ai
```

- **The issuer URL** is the public address of the app **including its mount
  prefix**: the URL in front of `/mcp`, `/authorize` and `/token` as the
  client sees it. Every token is issued for `{issuer}/mcp` and works only
  there. It must be HTTPS outside dev mode, or the app does not start. In dev
  mode it defaults to `http://localhost:{port}` plus the mount prefix
  (`/graphlagoon`, or the `mount_prefix` you gave `create_mountable_app`).
  When the issuer's path differs from the mount, the app logs a warning:
  that is right only if a gateway rewrites one into the other.
- **Redirect hosts.** After consent the browser is sent back to the client's
  `redirect_uri`. Only hosts in `GRAPH_LAGOON_MCP_OAUTH_REDIRECT_HOSTS` are
  accepted, on any port: plain `http` only for `localhost` and `127.0.0.1`
  (desktop clients listen there), `https` for any listed host. A client
  that redirects elsewhere fails to register (DCR) or is refused (CIMD).
  Clients that run in a browser need their host added, e.g. `claude.ai` for
  the Claude.ai connectors, or `vscode.dev` for VS Code on the web.
- **Several replicas** need the database (`GRAPH_LAGOON_DATABASE_ENABLED=true`):
  pending requests, codes and refresh tokens live there. Without a database
  they live in memory, which works with one process only (fine for `make dev`).
- The settings appear in the admin area's **Config** tab.

### Mounted inside your own app

`create_mountable_app` serves everything under the mount, but some clients
look for the discovery documents at the **root** of the host first. Add them
there with `add_mcp_oauth_routes`:

```python
from fastapi import FastAPI
from graphlagoon import add_mcp_oauth_routes, add_mount_redirect, create_mountable_app

app = FastAPI()
add_mount_redirect(app, "/graphlagoon")
add_mcp_oauth_routes(app, "/graphlagoon")   # does nothing while OAuth is off
app.mount("/graphlagoon", create_mountable_app(mount_prefix="/graphlagoon"))
```

`create_app(...)` adds them itself; the bundled `graphlagoon.main:app` is a
host like this one and calls `add_mcp_oauth_routes`.

Everything follows the mount. Mounted at `/viz` (`mount_prefix="/viz"`,
`add_mcp_oauth_routes(app, "/viz")`, issuer `https://host/viz`):

| What | Where |
|---|---|
| MCP endpoint (what you give the client) | `/viz/mcp` |
| OAuth endpoints | `/viz/authorize`, `/viz/token`, `/viz/register`, `/viz/revoke` |
| Discovery under the mount | `/viz/.well-known/oauth-protected-resource[/mcp]`, `/viz/.well-known/oauth-authorization-server` |
| Discovery at the host root | `/.well-known/oauth-protected-resource/viz/mcp`, `/.well-known/oauth-authorization-server/viz` |
| Consent page and its API | `/viz/oauth/consent`, `/viz/api/oauth/…` |

### The host already has its own `/mcp`

Nothing collides: the host's server stays at `/mcp`, Graph Lagoon's at
`/viz/mcp`, and the discovery documents differ by path, as RFC 9728 and RFC
8414 intend for several servers on one host
(`/.well-known/oauth-protected-resource/mcp` for the host's,
`/.well-known/oauth-protected-resource/viz/mcp` for Graph Lagoon's).

- **Two servers, two connections.** A client adds each URL separately and
  the person approves each once. They share the same login in front (Entra
  ID, say) but get different tokens.
- **Auth stays apart.** Graph Lagoon's `AuthMiddleware` runs only inside the
  mount; it never sees the host's routes. Its tokens are issued for
  `{issuer}/mcp` and Graph Lagoon accepts only tokens it issued, so a token
  from either server is refused by the other (the host's server should check
  the audience too, as the MCP spec requires).
- **Watch the host's own middleware.** If the host requires a login on every
  path, exempt the Graph Lagoon paths in the table below, or clients never see
  the `401` that starts the flow.
- **One server for both** (the host's MCP exposing Graph Lagoon's tools, or
  one authorization server for both) is not supported.

### Paths your gateway must let through

If a reverse proxy or gateway sits in front, these paths must reach Graph
Lagoon (shown for the `/graphlagoon` mount):

| Path | Who calls it | Login in front? |
|---|---|---|
| `/.well-known/oauth-protected-resource/graphlagoon/mcp` | the client | **no** |
| `/.well-known/oauth-authorization-server/graphlagoon` | the client | **no** |
| `/graphlagoon/.well-known/…` | the client | **no** |
| `/graphlagoon/authorize` | the person's browser, sent by the client | **no** (it only stores the request and sends the browser to the consent page) |
| `/graphlagoon/token`, `/graphlagoon/register`, `/graphlagoon/revoke` | the client | **no** |
| `/graphlagoon/mcp` | the client, with its token | **no**: a login page in front breaks the `401` challenge clients need |
| `/graphlagoon/oauth/consent`, `/graphlagoon/api/oauth/…` | the person's browser | **yes**, the app's usual login |

The consent page is the only step with a person, and the only one behind
your login.

## Connect a client

**Claude Code**: add the URL with no header. The first call opens the
browser:

```bash
claude mcp add --transport http graphlagoon https://graphs.example.com/graphlagoon/mcp
```

Run `/mcp` inside Claude Code to see the connection, or to authenticate
again.

**Claude.ai** (custom connector): *Settings → Connectors → Add custom
connector*, with the same URL. Add `claude.ai` to
`GRAPH_LAGOON_MCP_OAUTH_REDIRECT_HOSTS` first.

**VS Code**: add an HTTP MCP server with the URL in `.vscode/mcp.json`; VS
Code runs the flow when the server first answers `401`.

The Agents page (`/settings/agents`) shows this command, with your server's
URL, when the flow is on.

## The consent page

The person sees the client's name, how it is identified (the domain of its
metadata URL, or *unverified* for DCR) and the host the answer goes to, then
chooses **Allow** or **Deny**. The page is shown every time, even for a
client already allowed: approving is creating a token.

- A request is valid for 10 minutes and only in the browser that started it.
  Opening the link elsewhere answers *This request was started in another
  browser* (`OAUTH_REQUEST_OTHER_BROWSER`), so a link sent by someone else
  cannot make you approve their client.
- **Name of this agent** is what your cases call it (`extractor`, `reviewer`);
  the client's own name if you leave it. It stays when the connection renews
  itself, and the client is not told. When the connection ended and you connect
  the same program again, the page offers the name it had, so that its messages
  and tasks still find it. It warns when one of your active agents has the name.
  Connections approved before names existed keep theirs.
- **Allow** needs `investigation.agent`; agents cannot approve.
- Approving is recorded in the audit log (`agent_token.oauth_grant`).

## And Entra ID (or another identity provider)?

- **Is the connection restricted by Entra?** When Entra sits in front of the
  app as its [first login layer](./identity-provider.md), yes: the consent page
  is behind that login, so nobody gets a token without passing through Entra.
  The client never talks to Entra.
- **Do Entra roles count for the agent?** Yes, as long as the person's claims
  are fresh (`GRAPH_LAGOON_AUTH_IDP_CLAIMS_MAX_AGE_SECONDS`, 8 hours by
  default). When they expire, the agent loses what the claims granted until
  the person signs in through Entra again. Refreshing the token does not renew
  them.
- **Without Entra** the flow works the same with the Databricks sign-in or
  the header your proxy sets.
- **Why Entra is not the authorization server here.** Entra offers neither
  CIMD nor DCR, so every MCP client would have to be registered by hand in
  your tenant, and Graph Lagoon would have to validate Entra tokens for its
  own audience. Using an external authorization server is not supported yet.

## On Databricks Apps

The Databricks Apps proxy answers every unauthenticated request with its own
login, so a client never sees the `401` challenge or the discovery documents.
Keep the [local bridge](./agents-mcp.md#on-databricks-apps-the-local-bridge)
with a pasted token there.

## Revoke

- **The person**: *Revoke* on the Agents page ends the connection (access and
  refresh token), after a confirmation: to connect again, the client asks and
  you approve it again.
- **An administrator**: the admin area's *Agent tokens* tab lists every token,
  OAuth connections included. *OAuth clients (DCR)* lists the registered
  clients; removing one revokes every connection it holds
  (`oauth_client.delete` in the audit log). It can register again, and people
  have to approve it again.
- **The client** can revoke its own tokens at `{issuer}/revoke` (RFC 7009).

## Security

- **PKCE (S256) is required**, codes are single-use and expire in 5 minutes.
- **Audience.** A token is issued for `{issuer}/mcp`. On the REST API it
  answers `403 AGENT_FORBIDDEN`; a token issued for another address answers
  `401 INVALID_AGENT_TOKEN`. A client asking for another `resource` gets
  `invalid_target`.
- **CIMD fetches** use HTTPS only, follow no redirects, read at most 64 KB and
  never connect to an address that is not public (private, loopback,
  link-local, shared CGNAT space…). A refused document is not fetched again for a minute. The document's
  `client_id` must equal its URL; only public clients
  (`token_endpoint_auth_method: none`) are accepted.
- **Redirect allow-list**, as above.
- **Registration volume.** `POST /register` takes at most 20 registrations per
  client address per hour, per process (`429` above that). Turn DCR off if
  your clients all publish a metadata document.
- **Refresh tokens rotate**: the old one stops working at once. Only hashes are
  stored.
- **Tools follow the owner's permissions**: `tools/list` hides the authoring
  tools from a token that cannot use them.
- A DCR client that registers with a `client_secret` keeps using it; the
  secret is stored as the client sent it, so prefer public clients.

## Troubleshooting

| Symptom | Cause |
|---|---|
| The client says the server needs no authentication, or fails with a login page | Something in front of `/mcp` answers before Graph Lagoon (a gateway login, the Databricks Apps proxy). See the paths table. |
| `404` on `/.well-known/oauth-protected-resource…` | `GRAPH_LAGOON_MCP_OAUTH_ENABLED` is off, or the host app mounts Graph Lagoon without `add_mcp_oauth_routes`. |
| The app does not start: *must be HTTPS outside dev mode* | Set `GRAPH_LAGOON_MCP_OAUTH_ISSUER_URL` to the public HTTPS URL. |
| Registration fails: `invalid_redirect_uri` | The client's redirect host is not in `GRAPH_LAGOON_MCP_OAUTH_REDIRECT_HOSTS`. |
| A CIMD client is refused at `/authorize` (client not found) | The document is unreachable, over 64 KB, on a private address, its `client_id` differs from its URL, or a redirect host is not allowed. The server log says which. |
| *This request was started in another browser* | The consent link was opened in a different browser from the one the client opened. Start again from the client. |
| *You don't have the permission to use agents* | Ask an administrator ([Permissions](./permissions.md)). |
| The token works on MCP but REST answers `403 AGENT_FORBIDDEN` | By design: OAuth tokens work on `/mcp` only. Use a pasted token for scripts. |
| `401 INVALID_AGENT_TOKEN` after changing the issuer URL | Tokens are bound to the old `{issuer}/mcp`. Reconnect the client. |
| Works with one replica, codes fail with several | Enable the database so every replica shares the OAuth state. |
