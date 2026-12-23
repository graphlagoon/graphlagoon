# Groups & Permissions

::: tip TL;DR
Superuser-managed **groups** (members: emails and/or Databricks workspace
groups) plus **allow/deny rules** that decide who may perform app actions —
today: creating graph contexts (which also governs catalog browsing and how
wide a query may reach), saving explorations, and creating, uploading to,
exporting and handing agents an [investigation](./investigations.md).

- **Use it when** only some people should author contexts and query across
  the warehouse, a team's Databricks group should map straight onto app
  capabilities, or a set of users must be blocked from an action without
  enumerating everyone else.
- **Not the tool for** per-resource access — who can *open or edit a
  specific* context, exploration or case is decided by ownership and
  [sharing](./explorations.md) (with a person, a domain, everyone, or
  [a group](#groups-as-share-targets)); or for managing
  superusers, who come from
  [`GRAPH_LAGOON_SUPERUSER_EMAILS`](./configuration.md) and bypass every
  rule here.
:::

Out of the box Graph Lagoon is open: anyone who can log in can create
contexts, save explorations, query and open investigations. That is right
for a team of five and wrong for a workspace of five hundred — you may want graph modeling and
warehouse-wide SQL in the hands of a data team while everyone else explores
what they publish. Groups & permissions adds that boundary without touching
the default: **until an admin writes a rule, nothing changes for anyone.**

## The permission catalog

| Permission | Gates |
|---|---|
| `agent.author` | Minting an agent token of the **author** scope, which may create graph contexts and propose case types and library docs as drafts ([Configuring the platform](./agents-mcp.md#configuring-the-platform)). **The one exception to the default:** it starts *restricted* with no rules, so nobody holds it until an admin allows a group, and being a superuser does not grant it. |
| `context.create` | Creating graph contexts; browsing the warehouse catalog (listing catalogs/schemas/tables, table schema and preview, type discovery); and the **wide** query tier — see [Query scope](#query-scope) below. |
| `exploration.save` | Saving or updating explorations. Exploring and querying stay open — this only gates persisting the result. |
| `exploration.edit_graph` | Adding your own data to an exploration you can write: enriching nodes or edges from a file, adding nodes and edges from a file or JSON, drawing them by hand ([Bring your own data](./bring-your-own-data.md#in-an-exploration-your-layer)). Without it the **Your data** button and the drawing actions are hidden; a layer someone saved still shows. |
| `investigation.create` | Opening new [investigation](./investigations.md) cases (also by an agent acting for you). Working on a case someone shared with you or assigned to you stays open. |
| `investigation.upload` | Uploading files (statements, registries, any CSV or fixed-width file) to an [investigation](./investigations.md#case-files), by hand or through an agent's `upload_file`. Reading material already in a case stays open to its readers. |
| `investigation.decide` | Recording and reviewing [decisions](./investigations.md#decisions) of a case (a closing one freezes it). Analysing, writing and proposing in the case stay open to its editors. |
| `investigation.share` | Sharing a case with named people and assigning it to someone else (assigning shares the case as editor; assigning yourself needs no permission). Only the owner (or a superuser) can; this gate decides who may at all. |
| `investigation.agent` | Creating personal [agent tokens](./agents-mcp.md), so an AI agent can work on investigations with your access. Only when `GRAPH_LAGOON_AGENTS_ENABLED` is on. Using a token needs it too: when its owner loses it, the token answers 403 until the permission is back. |

## Query scope

Querying itself is never denied — what changes is **which tables a query may
read**, and the rule is the same for everyone, whatever their permissions: a
query reads **only the tables its context declares**.

| A query on a context may read | Who decides it |
|---|---|
| The context's edge and node tables | Whoever creates or edits the context. |
| The context's [enrichment tables](./bring-your-own-data.md#enrich-from-databricks-tables) | A context author with `context.create`, and only among the **allowed sources** below. |

The **allowed sources** are a deployment setting: the `catalog.schema` pairs
allowed for graphs (`GRAPH_LAGOON_CATALOG_SCHEMAS`) plus the schemas or single
tables allowed for enrichment only (`GRAPH_LAGOON_ENRICHMENT_SOURCES`, for
example `main.kyc,main.fraud.transactions`). A table in an allowed schema that
no context lists is not readable: `context.create` lets you *list* it in a
context, not query it directly. When an administrator removes a source, every
context that listed a table from it stops reading that table at once (raw SQL,
lookups and enrichment queries alike), without anyone editing the context.

Enforcement parses the statement, so a table smuggled in through a `JOIN`, a
subquery or a `UNION` is caught the same as one in the `FROM` clause; CTE
names are not mistaken for tables. The **CTE pre-filter** is checked too, on
every mode — it is client SQL spliced into the query, so it is the one place
a foreign table could otherwise ride along. A blocked query returns **403**
with code `QUERY_SCOPE_DENIED` naming the offending tables.

Plain Cypher needs no statement check — the transpiler renders against the
open context's schema, so it can only ever name that context's tables. Native
graph datasources (Neptune, REST) are not scoped here at all: they have no
tables to name, and their own system owns access control.

::: warning BEGIN…END scripts
A Databricks compound statement cannot be scoped: its body is opaque to the
parser and `EXECUTE IMMEDIATE` builds SQL at runtime. Hand-written scripts on
the raw-SQL path are therefore refused unless an administrator sets
`GRAPH_LAGOON_ALLOW_RAW_SQL_SCRIPTS=true` — and with that flag on, scripts
bypass both the read-only validator and the scope check, leaving read-only
Unity Catalog grants as the only enforcing layer. Procedural Cypher is
unaffected either way: its script is generated server-side and stays bound to
the context.
:::

## The model in one table

| Concept | What it is |
|---|---|
| **Group** | A named set of members. Three member kinds: an exact **email**, a **Databricks group** name (workspace membership grants app membership), or an **IdP claim** (a role or group your identity provider handed over at sign-in, see [below](#groups-from-your-identity-provider)). |
| **Permission** | A fixed catalog entry naming an app action (see the table above). The catalog grows with the product — rules for it are data. |
| **Mode** | Per permission: `everyone` (default — behaves like today) or `restricted` (only allow-rule groups). |
| **Rule** | `allow` or `deny` of one permission for one group. |

Evaluation order, per request:

| Step | Outcome |
|---|---|
| 1. Superuser? | **Allowed** — lockout-proof by construction |
| 2. Member of a group with a **deny** rule? | **Denied** — deny always wins, even in `everyone` mode |
| 3. Mode `restricted`? | Allowed only via a group with an **allow** rule |
| 4. Otherwise (`everyone`) | **Allowed** |

The two governance postures both fit:

- **Allow-list** ("only the data team creates contexts"): set
  `context.create` to `restricted`, add an allow rule for `data-team`.
- **Deny-list** ("contractors cannot save explorations"): leave
  `exploration.save` on `everyone`, add a deny rule for `contractors`.

## Managing it

Everything lives in **Admin → Groups & permissions** (superusers only):

![Groups & permissions tab](/screenshots/permissions-admin-groups.png)

- **Groups** — create/edit/delete; a member row is either an email or a
  Databricks group name.
- **Permissions matrix** — one row per catalog entry: the mode toggle and
  one chip per group cycling **— → allow → deny**. Each row saves as a full
  replacement. Setting `restricted` with no allow rule warns you: only
  superusers would keep the permission.
- **Inspector** — type an email and see, per permission, allowed/denied,
  *why* (which rule and group matched), and which Databricks groups
  resolved for that user. This is the answer to "why can't they?" before it
  becomes a support ticket.

Every mutation lands in the [audit trail](./configuration.md) as
`group.create/update/delete` and `permission.update`.

## Groups as share targets

A group is also something a context, an exploration or an investigation can
be shared with. In any share modal, choose **A group** (the option appears
when at least one group exists), pick the group and the permission; the
entry shows the group's name with a **Group** badge. The REST value is
`group:<uuid>` in the same `email` field as a person (`GET /api/groups`
lists the ids and names; it is open to every signed-in person, the members
stay in the admin area). A case accepts a group too: its members are named,
so need-to-know holds.

What follows from "membership is read on every request":

- Removing someone from the group takes their access to everything shared
  with it on their next request; adding someone grants it. There is nothing
  to re-share. Databricks-group members change when the
  [group cache](#databricks-groups) refreshes.
- Deleting the group removes its shares everywhere (the audit entry says how
  many); renaming it changes nothing.
- A group share never makes anyone an owner: sharing, unsharing and deleting
  stay with the owner and superusers.

## What a blocked user sees

The UI hides what you cannot do: no **New context** button on Contexts, no
**Save** affordance in the toolbar, no **Discover** button and no **Add a source** without
`context.create`. The Contexts page itself never disappears — viewing is not
gated. An empty contexts list tells a blocked user to ask an administrator
instead of dead-ending. The backend enforces regardless of the UI: a direct
API call gets **403** with code `PERMISSION_DENIED` naming the permission,
and an out-of-scope query gets **403 `QUERY_SCOPE_DENIED`** listing the
tables it may not read.

## Databricks groups

A `databricks_group` member ties app capability to workspace governance:
join the `data-analysts` group in Databricks, inherit whatever its Graph
Lagoon groups grant — no app-side change needed.

How it resolves:

- The app looks a user's workspace groups up via **SCIM** using its own
  service principal (or PAT) — there is no per-user token. Grant the app's
  principal permission to read workspace SCIM Users, or lookups 403 (see
  [Deploy as a Databricks App](./databricks-apps.md)).
- Results are cached per user for `GRAPH_LAGOON_GROUP_CACHE_TTL_SECONDS`
  (default 600 s) — this is also how long a Databricks-group member keeps,
  or waits for, access to something [shared with the group](#groups-as-share-targets)
  after their workspace membership changes.
- **Direct membership only**: nested Databricks groups are not expanded.
- In local dev (`databricks_mode=false`) there is no SCIM — only email
  members resolve.

## Groups from your identity provider

When an identity layer sits in front of graphlagoon (Entra ID, Okta,
Keycloak…) and the host app hands over what it returned with an
[`ExternalIdentity`](./python-api.md#claims-from-an-identity-provider-externalidentity),
a group can list an **IdP claim** member: `claim:value`, for example
`roles:graph.analyst` or `groups:3f2a…` (an Entra group object id). Anyone
whose sign-in carried that claim belongs to the group.

The layer is optional. Without it, IdP-claim members simply match nobody, and
email and Databricks members work as before.

- **Prefer app roles to groups.** In Entra, define app roles on the app
  registration (`Graph.Analyst`, `Graph.Admin`) and assign them to Entra
  groups. Role names are short and readable, and they belong to this app. The
  `groups` claim carries object ids and is cut off past 200 groups (overage),
  so a user in many groups would silently lose memberships.
- **It is a snapshot from sign-in.** A role removed in the IdP stops counting
  when the host's session ends, not before.
- **When the person is not on the request** (an agent token acting for them,
  the admin inspector), their last-seen claims count for
  `GRAPH_LAGOON_AUTH_IDP_CLAIMS_MAX_AGE_SECONDS` (default 8 h). After that they
  count as none: an **allow** through a claim no longer matches. The same goes
  for a **deny**: a deny rule on an IdP-claim group does not apply once the
  claims expire. Put critical deny rules on email or Databricks members.
- **No header.** Claims never travel in an HTTP header. A header between your
  app and graphlagoon, in the same process, would only add a way to forge them.
- **In Databricks Apps** you usually don't need this: Entra groups provisioned
  into the workspace through SCIM already work as [Databricks groups](#databricks-groups).

The inspector shows where a user's claims came from: on this request,
persisted (and how old), or expired.

Step by step, from the Entra app roles to the inspector: [Use an identity provider as a first layer](./identity-provider.md).

## When something is wrong

| Symptom | What is happening | What to do |
|---|---|---|
| A user with the IdP role gets 403 through an agent token | Their claims are older than `GRAPH_LAGOON_AUTH_IDP_CLAIMS_MAX_AGE_SECONDS`: they haven't used the app recently. | They open the app once, which refreshes the claims; or raise the max age. |
| `401 IDENTITY_MISMATCH` | The IdP's session and the graphlagoon login belong to different people. | Sign out of both and sign in again. If the e-mails legitimately differ (UPN ≠ mail), set `GRAPH_LAGOON_AUTH_IDP_EMAIL_MUST_MATCH=false`. |
| "User X should be allowed but gets 403" | Membership didn't resolve, or a deny rule matches somewhere. | Admin → Inspector: it names the matched rule and shows the resolved Databricks groups (and any SCIM error). |
| Banner: *Databricks membership lookups are failing* | SCIM is unreachable or the principal lacks the read grant. Rules keep using each user's **last-known-good** membership; users never resolved simply don't match Databricks-kind members. | Fix the grant/connectivity; **Refresh cache** re-resolves on the next check. Critical **deny** rules should use email members — they never depend on SCIM. |
| Someone kept access after leaving a Databricks group | The per-user cache (default 10 min) hasn't expired. | Wait out the TTL or hit **Refresh cache**. |
| Everyone (but superusers) lost an action | Its mode is `restricted` with no allow rule — the matrix warns about exactly this. | Add an allow rule or set the mode back to `everyone`. |
| A query returns `QUERY_SCOPE_DENIED` | It reads a table the open context does not declare (its edge and node tables, and its enrichment tables still inside the allowed sources). | Query the context's tables, or ask a context author to list the table under **Enrichment tables** (an administrator may first need to add it to `GRAPH_LAGOON_ENRICHMENT_SOURCES`). |
| `SCRIPT_NOT_ALLOWED` on a hand-written `BEGIN…END` | Raw scripts are off by default — they cannot be validated or scoped. | Run the Cypher it came from, or enable `GRAPH_LAGOON_ALLOW_RAW_SQL_SCRIPTS` with read-only warehouse grants. |
| Admin locked themselves out? | Impossible via rules: superusers bypass all of them, and the superuser list is an env var, not data. | — |
