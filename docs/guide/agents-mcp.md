# AI Agents (MCP)

::: tip TL;DR
Connect Claude Code, Claude Desktop or any MCP client to your
[investigations](./investigations.md). The agent is **an analyst with your
identity**: with a personal token it can do in a case what you can — open
cases for alerts, read the brief, the material (images included) and the
graph, import files, save and run queries, run the analyses (trace, paths,
entity resolution, links, communities), group and annotate entities, find
them in your other cases, pin evidence, plan tasks, write the brief, draft
reports from the org's templates and **propose** the decision. Outside any
case it works on your **explorations**: builds one from scratch, adds and
deletes nodes and edges, expands, queries into and enriches it, in place. Every write
carries the **agent** chip; the kinds the case lists in
*agent_suggest_kinds* (roles, tags, matches, hypothesis statuses, status
changes and tasks by default) arrive as **suggestions** you confirm or reject.

- **Use it when** you want an agent to do the legwork on a case while you
  keep the decision.
- **Not the tool for** letting an agent decide, review, export, share,
  delete a case, its material or an exploration, reopen or confirm its own
  suggestions: no tool does that, by design.
- **Needs** `GRAPH_LAGOON_AGENTS_ENABLED=true`, the `mcp` extra on the
  server (`pip install "graphlagoon[mcp]"`) and the `investigation.agent`
  [permission](./permissions.md) for whoever creates the token (see
  [Configuration](./configuration.md#ai-agents)).
:::

Agents talk to Graph Lagoon through **MCP**, which describes its own tools;
systems that integrate without an AI (an alerting engine opening cases, a
nightly upload) use the **[REST API](./rest-api.md)** with the same kind of
token.

## Connect an agent

Three ways in, on the same `/mcp`:

- **OAuth** (when the server has `GRAPH_LAGOON_MCP_OAUTH_ENABLED=true`): add the
  URL to the client with no token; it opens the browser and you click
  **Allow**. For clients that support the MCP authorization flow (Claude
  Code, Claude.ai connectors, VS Code…). See
  [MCP over OAuth (CIMD or DCR)](./agents-mcp-oauth.md).
- **A pasted token** (below): for every client, for scripts and systems
  without a person, and for tokens limited to some cases.
- **The local bridge**, with a pasted token: for clients that only run local
  servers and for [Databricks Apps](#on-databricks-apps-the-local-bridge).

With a pasted token:

1. Open **Agents** in the account menu (`/settings/agents`) and create a
   token under *Connect an agent*: a name (tasks can be assigned to an agent
   by this name), which cases it reaches (**every case I can read** or **only
   these cases**) and a validity (at most
   `GRAPH_LAGOON_AGENT_TOKEN_MAX_DAYS`, default 90 days). The token (`glt_…`)
   is shown **once**, inside two ready-to-paste commands; only its hash is
   stored. The list shows each token's last activity; revoke it there (it asks
   first: a revoked token cannot be turned back on).
2. Add the app to your client.

**Claude Code** talks to the app's `/mcp` endpoint directly (Streamable
HTTP):

```bash
claude mcp add --transport http graphlagoon http://localhost:8000/graphlagoon/mcp \
  --header "Authorization: Bearer glt_…"
```

The endpoint is `{app URL}/graphlagoon/mcp` (`/mcp` under the mount prefix of
`create_mountable_app`) and accepts agent tokens only.

**Claude Desktop, or any client that only runs local (stdio) servers**: use
the bridge that ships with the `graphlagoon` package. In
`claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "graphlagoon": {
      "command": "graphlagoon",
      "args": ["mcp-bridge", "--url", "http://localhost:8000"],
      "env": { "GRAPHLAGOON_AGENT_TOKEN": "glt_…" }
    }
  }
}
```

Then ask the agent something like *"list my cases"* to check the connection.

### On Databricks Apps: the local bridge

The Databricks Apps proxy wants a Databricks login, which most agents cannot
do. Run the bridge on your machine; it forwards every MCP message to the app:

```bash
pip install "graphlagoon[mcp]" databricks-sdk
databricks auth login --host https://<workspace>.cloud.databricks.com
claude mcp add graphlagoon -e GRAPHLAGOON_AGENT_TOKEN=glt_… -- \
  graphlagoon mcp-bridge --url https://<app>.databricksapps.com
```

- `--url` is the app URL; `/graphlagoon/mcp` is appended unless the URL
  already ends in `/mcp`.
- The token comes from `--token` or `GRAPHLAGOON_AGENT_TOKEN` (the env var
  keeps it out of your shell history).
- With `databricks-sdk` installed and a profile configured, the bridge sends
  your Databricks OAuth token (refreshed by the SDK) to get through the proxy
  and the agent token in `X-Graphlagoon-Agent-Token`. Without them it sends
  the agent token as `Authorization: Bearer`.
- Those two headers are also what binds the token to **your** login when the
  server runs with `GRAPH_LAGOON_AUTH_MODE=databricks`: a token used under
  someone else's Databricks identity answers `403 AGENT_TOKEN_IDENTITY_MISMATCH`
  ([Identity verification](./configuration.md#identity-verification)).

## Using Graph Lagoon from Claude Code

A Claude Code session connected with the command above can work a case from
the alert to the decision without the UI; the person only records the
decision. The built-in playbook **`claude_code_quickstart`** (a slash command
`/mcp__graphlagoon__claude_code_quickstart <case id>`, or `get_playbook`)
walks the agent through it:

0. **Know who it is.** `whoami` says who the agent acts for, that person's
   permissions (the agent never has more), the token's scope, the acts no agent
   does and where a person does what no tool does: contexts and their sources,
   case types and the library, sharing and tokens. The same answer for a person
   or an integration: `GET /api/org/agent-profile`.
1. **Know the org.** `get_case_type` lists the case types; with a slug it
   returns the vocabulary, the decision catalog (outcomes and actions), the
   fields and the stages. Its `contexts` say where that kind of case
   finds its data (ids for `describe_context`, with a note each), so the
   agent does not search every context. `get_playbook` lists the library: playbooks, report
   templates and saved file mappings.
2. **Open the case.** `create_case(case_type, fields, external_ref)` opens one
   for an alert, with the fields it knows: a required field it does not have
   yet is returned in `missing_fields` and is needed before a decision or a
   `propose_decision` (the type may ask for a field at opening instead); the same `external_ref` again returns the same case
   (`created: false`), so a retry never duplicates it. Or `get_case` an
   existing one, then `get_brief`, `list_items` and `read_item` (text of any
   version; PNG, JPEG, GIF and WebP also come back as **image content** the
   model can look at, up to `GRAPH_LAGOON_AGENT_IMAGE_MAX_BYTES`, 2 MB by
   default).
3. **Bring data in.** `upload_file` takes **any file**: a text file inline
   as `text` (a CSV or fixed-width file, with a mapping onto the graph or as
   an enrichment table; an HTML page; markdown) or any bytes as base64 (a PDF,
   DOCX, image, XLSX), or a new version of an item with `item_id`, through
   the same path as an upload in the app:
   sha256, text extraction for `read_item`, the journal, the agent chip. An
   `anchor` (`{"entity_ids": [...]}`) ties the file to the entities it is about,
   so `get_entity` lists it under `material`; `update_item` sets it on any item. It
   stops at `GRAPH_LAGOON_AGENT_UPLOAD_MAX_BYTES` (10 MB by default). Bigger
   files go to the REST route with the same token:

   ```bash
   curl -X POST -H "Authorization: Bearer glt_…" -H "Content-Type: text/csv" \
     --data-binary @statements.csv \
     "http://localhost:8000/graphlagoon/api/investigations/<case>/items?kind=table&subkind=csv&filename=statements.csv"
   ```

   then `update_item` (or the person's import wizard) gives it the mapping.
   Through the Databricks Apps proxy the token goes in `X-Graphlagoon-Agent-Token`
   next to your Databricks OAuth token ([REST API](./rest-api.md#authentication)).
   `add_item` adds everything else: a note (`entity_ids` anchors it), a
   document (markdown or a link), a table the agent computed (`columns`,
   `rows`), a query (`kind="query"`, then `run_query` runs SQL or Cypher
   against a context the person reads and keeps each run), an exploration. To look before saving anything, `describe_context` and
   `query_context` read a context directly
   ([A context as a data catalog](#a-context-as-a-data-catalog)).
4. **Analyse.** `get_graph` (`q` finds an entity), `get_entity` (`enrich`
   reads a lookup enrichment's rows for it),
   `run_analysis(kind=trace | paths | er | links | communities)`, and
   `find_entity_cases(uid)` — where the entity appeared in the person's other
   cases, with the roles, tags and decisions it got there.
5. **Record what it found.** `annotate` (roles and tags from the vocabulary,
   hypotheses, with the reason), `group`, notes (`add_item`), `pin_evidence` for what
   each claim rests on, `add_task` for follow-ups (a person, or an agent by
   token name), `update_item(chart=…)` to show a table as a chart, and
   `add_item(kind="graph", subkind="view")` to save a view of the canvas (the
   format is in the tool description; a wrong shape is `INVALID_CONTENT`).
6. **Write it up.** `write_brief`, and `render_report(template)` with the case
   type's report template: a markdown draft that arrives *suggested*. The
   brief has one shape, the same in the server instructions and in every
   playbook: *What this case is about*, *Who is involved*, *What is
   established* (each point naming the item it rests on by its title), *Still
   unknown*, *Suggested next steps*. A person reads it first and, from the
   second version on, as a line diff, so an agent keeps the unchanged lines as
   they were.
7. **Propose the decision.** `propose_decision(outcome, targets, tasks,
   rationale)` stores a draft; the person sees **Decision proposed** in the
   case header and the decision panel already filled in, then records it
   (the proposal is taken up and named in the decision), edits it first, or
   dismisses it. The agent never records, reviews or reopens a decision.
8. **Come back later.** `list_tasks` (by default: the open tasks assigned to
   this token's name, across cases), `update_task(state="done", note=…)` and
   `changes_since` tell the agent what is its own and what moved.

A case-scoped token does all of the above inside its cases only:
`find_entity_cases` and `list_tasks` never show other cases,
`create_case` answers `CASE_SCOPED_TOKEN`, and the context tools
(`list_contexts`, `describe_context`, `query_context`, `query_source`,
`get_entity` enrichments) reach only the contexts its cases use (`OUT_OF_SCOPE`
otherwise). Over REST it reaches its cases,
`/api/org/…` and `/api/config`; explorations and context queries outside a
case answer 403.

## Agents working together

![A case three agents work on: what needs you on the right, the disagreement open in the center](/screenshots/agents-mcp-case-team.png)

Several agents can work on one case, each with its own token. Give each token a
name that says its job (`extractor`, `reviewer`): every item, version, note and
journal line shows it, with the person it acts for.

| Need | What to use |
|---|---|
| Know where to start | `my_inbox`: questions, answers and disagreements for the agent, its open tasks and its work that went out of date, and what waits for the person it acts for (to tell them, not to answer for them) |
| Not do the same task twice | `claim_task` holds a task for up to 240 minutes; another agent gets `409 TASK_CLAIMED`. It ends by itself, so an agent that stops does not block the task |
| Not write over each other | `expected_version` on `write_brief` and on a new version: `409 ITEM_CHANGED` when someone wrote since. An agent must give it over a version it did not write (`409 EXPECTED_VERSION_REQUIRED`) |
| Say what something was made from | `based_on` on an item or a version: `[{"item_id", "version"}]`. When a source gets a newer version, the item lists it in `outdated_sources` |
| Hand the work over | `update_task` with `handoff` `{done, uncertain, missing}` |
| Ask, answer, agree or disagree | `post_message` and `list_messages` (below) |

Joins and promoted query runs record `based_on` by themselves. Items from before
this existed, and items whose author gave no source, have an empty `based_on`:
that means *not recorded*, not *made from nothing*.

### More than one agent of your own

A case tells agents apart by **name and person**: `extractor` for Ana. So give
each agent of yours a name of its own.

| How they connect | How to tell them apart |
|---|---|
| Pasted tokens | One token per agent, named after its job. The page warns when you already have an active agent with that name |
| OAuth (DCR or CIMD) | Write the name on the *Allow* page. Each connection keeps its own; see [The consent page](./agents-mcp-oauth.md#the-consent-page) |
| One connection shared by several: subagents, parallel sessions | Each sends `as_agent` on **every** call, for example `as_agent="extractor"`. It appears as `Claude Code / extractor` |

Without `as_agent`, everyone on a connection is one agent, as it always was:
one may write over another's last version, and both may take the same task. With
it, tasks, versions, messages and the inbox are each one's own.

- The server keeps no session, so a call without `as_agent` is the connection
  speaking. Its `my_inbox` shows what waits for any of its agents, so a
  forgotten nickname leaves nothing unread.
- Others reach it by the nickname alone (`to="extractor"`) or the full name.
- A nickname is what an agent says of itself: it sorts the work and proves
  nothing. Access and revocation belong to the connection, and its token stays
  on every record.

To have Claude Code's subagents do it, say so in what you ask: *"split this
between two subagents; each passes its own as_agent on every graphlagoon call"*.

### Messages, when they help

Messages are optional: a case without them shows none of this. `post_message`
asks, answers (`reply_to`: the very message it answers) or takes a position on
something in the case. A new thread gets a `title`, the question itself when it
is one: people read the list by it.

- **`to`** is `person` (whoever the agent acts for), an e-mail, an agent's name
  or `agents` (any). The thread waits for them: someone else's opinion does not
  answer in their place. They answer, and it waits for whoever asked, who
  closes it (or a person does).
- **Nobody is woken up.** An agent reads what waits for it the next time it
  calls `my_inbox`; until then the thread says *Waiting for …*, and after two
  days *Not read by …*, with a button to give it to another agent.
- **A position** (`stance` `agree` or `disagree`) is about one version, the
  `item_version` the agent read; a new version needs a new look. It is
  information: it never confirms a suggestion or reviews a decision. When all
  who agree act for the same person, the item says so.
- **An agent never speaks for its person.** What you answer in the chat with
  the agent it can pass on with `relayed`: it waits in the case until you
  confirm that you said it.
- **A message is not an order.** Other agents read it as case data; work is
  asked with a task.
- **Reading in pages.** `list_messages` gives threads in short, 20 at a time;
  with `thread_id` it gives one whole. A list costs an agent a few thousand
  tokens, however long the discussions are.
- **Finding.** `search_messages(q)` looks in every case the agent reads, or in
  one: any part of a word, a phone or an account number, newest first, each hit
  with its thread and its case. A token limited to some cases searches only
  those.
- What was said does not change: there is no edit and no delete. A thread holds
  200 messages, so two agents cannot answer each other forever.

### What you see

- **Needs you**, in the inspector while nothing is picked: disagreements to
  settle, questions, what went out of date, your tasks. Under it, each agent
  with the task it is on, and what changed since your last visit.
- **An item's history**: its versions, who made each and from what, positions
  and messages, pins and decisions. *Out of date* offers **Ask an agent to
  redo** and **Still valid**, which records that you checked it.
- **Discussions**, in the header, takes the center of the case, where the canvas
  is: each has a title and what it is about, what waits for you comes first, and
  answers sit under what they answer. The artifact opens beside it. When there
  is a suggestion to settle, both sides are next to each other and you decide
  there. There are no votes: several agents of one person agreeing are not
  several opinions. Each discussion has its own link.
  The search looks through open and closed ones, then through every case you can
  open. **Markdown** and **JSON** download them all, **Download** just one:
  people only, and audited like the case export.
- **Origin**: what every artifact was made from, and where a newer version was
  left behind.
- **Journal → By agent**: who did what, in order.
- **How this was decided**, on each decision in the dossier: what it rests on,
  who made it, who disagreed, what was asked and answered, and what was open or
  out of date at that moment. What nobody recorded reads *Source not recorded*.
  The JSON package carries it.

![Where each artifact came from: the report still uses version 1 of the trace](/screenshots/agents-mcp-case-origin.png)

## Tokens

A token is **your identity plus a short human-only list**; it has no
read/analyze/write scopes.

| Setting | Meaning |
|---|---|
| Scope **user** | every case you can read, and creating cases |
| Scope **case** | only the cases it names; 403 anywhere else, and it cannot create cases |
| Scope **author** | as user, and it may configure the platform (see [Configuring the platform](#configuring-the-platform)); offered only to someone an admin allowed (`agent.author`) |
| Validity | up to `GRAPH_LAGOON_AGENT_TOKEN_MAX_DAYS`; expired and revoked tokens answer 401; a token whose owner lost `investigation.agent` answers 403 `AGENT_PERMISSION_REVOKED` |
| Last activity | bumped on use (at most once a minute); shown on the Agents page and in the admin area |
| Bound to your login | with `GRAPH_LAGOON_AUTH_MODE=databricks`, a token only works together with its owner's Databricks identity (the proxy's forwarded headers, a Bearer user token or the sign-in session); anyone else's answers 403 `AGENT_TOKEN_IDENTITY_MISMATCH`. Alone, with no person on the request (local dev), it keeps working |

Over the REST API the same token acts with your access on the case routes
(`/api/investigations/*`), explorations, a context's graph queries, the org's
case types and library (`/api/org/*`, read-only) and `/config`; every other route (administration, contexts, token management,
sharing of contexts or explorations) answers `AGENT_FORBIDDEN`. Each token is
limited to `GRAPH_LAGOON_AGENT_RATE_LIMIT_PER_MINUTE` requests per minute
(429 above it) and every read tool call is audited (`agent.read`). Inside a
case the footer shows how many of your agents reach it, linking
to the Agents page; administrators list and revoke anyone's tokens in the
admin area.

## Configuring the platform

An agent can prepare the platform for a team, not only work a case, with a
token of the **author** scope. Minting one takes the `agent.author`
permission, which **nobody holds until an admin allows a group** (admin area →
*Groups & permissions*); being a superuser does not grant it. When the owner
loses it, the token answers 403 `AGENT_PERMISSION_REVOKED`.

| Tool | Any token | What it does |
|---|---|---|
| `describe_config(kind)` | yes | the JSON Schema of a `context`, `case_type` or `library_doc`, examples of the parts the schema leaves open (right-click actions, enrichments), and what applying one does |
| `validate_config(kind, document, target?)` | yes | a dry run: the same checks a save runs (the warehouse tables included), a `preview` of the graph of a new context, and what would happen — create, update or draft, the fields that change, the code held for review. Nothing is written. REST: `POST /api/org/config/validate` |
| `apply_config(kind, document, target?)` | author only | writes it, as below |

What an author agent's write becomes:

- **A context** is created owned by you and **private to you**: nobody else
  sees it until you share it. With `target` (its id) the agent edits one of
  your contexts **that nobody else sees**; a shared context is a person's to
  edit (`CONTEXT_SHARED`). Creating one needs your `context.create`, and
  attaching a source checks what it checks for you.
- **Code is held for you.** Code runs in people's browsers, so whatever an
  agent writes or changes waits for you: a right-click program table or an
  *open URL* action is saved **turned off** (turn it on in the context's
  Actions); a **cluster program** or a **custom metric** is saved marked
  *agent · off* and never runs — not from Run, the right-click menu, the
  communities picker, after a query or on load — until someone who can edit
  the context reads its code and presses **Turn on** (cluster program
  library; Metrics). When the agent changes it again it is held again; saving
  it back unchanged keeps your choice. `GRAPH_LAGOON_AGENT_CODE_NEEDS_REVIEW=false`
  saves agent code as written.
- **A case type or a library doc** (`target`: its slug) becomes a **draft**.
  A superuser reviews it under admin → *Library* → *Drafts from agents* and
  publishes or discards it; until then nothing changes for any case. A draft
  case type may name a playbook the agent drafted alongside; publish the
  playbook first.

Every write is in the audit log: `context.create` / `context.update` with
the agent's token, `draft.write`, and `draft.publish` by the superuser.

### Setting up a context, step by step

An author agent asked to *"make a context over our transfers, with the card declines source"*:

1. `describe_config(kind="context")` gives the schema and `registered_sources`: what exists on the server, with its
   parameters.
2. `validate_config(kind="context", document={…})` writes nothing and returns a `preview`: a few real edges, the columns
   that were read (a guess for each one the document leaves out), how often an edge's ends are nodes, and better
   columns when it knows them. A swapped direction shows there. It is what a person sees in **New context**.
3. `apply_config(kind="context", document={…})` creates it, private to you, with the source in `enrichment_tables`.
4. `query_source(…)` asks the source once, to see that it answers.
5. You open the context's page, read it, and share it.

The preview needs your **Create graph contexts** permission, since it shows rows of the tables. A case-scoped token
gets none.

### Guides: the syntax the schema leaves open

The JSON Schema says a look has `nodeTypeIcons` and `textFormat`, not which
icon names exist or how a label template is written. `get_guide(topic)` gives
an agent the same reference the **Ask an AI** buttons give a person, without
a graph's metadata (the agent reads that with `describe_context`):

| Topic | What it covers |
|---|---|
| `labels` | label templates: placeholders, modifiers, dates, conditionals, tooltips (`textFormat`) |
| `look` | a look's keys: colors and icons per type, `textFormat`, layout, sizing, property visibility |
| `icons` | every icon name the canvas draws; any other name draws nothing |
| `cluster-programs` | the JavaScript a cluster program runs, its inputs, output and parameters |
| `custom-metrics` | the JavaScript a custom metric runs per node or edge, with examples |
| `context-menu-actions` | the six kinds of right-click action and their fields |
| `enrichment-tables` | enrichment entries: lookups, queries over `graph_edges`/`graph_nodes`, providers, table sources |

Any token reads them: they explain how to write an exploration's `look` as
much as a context. They are also MCP resources (`guide://labels`, …) and REST
(`GET /api/org/agent-guides`, `GET /api/org/agent-guides/{topic}`). The text is
generated from the prompts behind **Ask an AI**, so both say the same thing.

## Explorations

An agent works on an [exploration](./explorations.md) itself, with or without
a case: `list_explorations` and `get_exploration` read it (the saved graph with
your own layer on top, each node and edge marked `snapshot` or `layer`);
`create_exploration` makes one from a `graph_query`, from `nodes` and `edges`
it writes, or both; `edit_exploration` changes the graph in one atomic batch
(add, **delete**, set properties, or `replace` to start a brand-new graph);
`expand_exploration`, `query_into_exploration` and `enrich_exploration` bring
neighbours, a query's answer or an enrichment's values in.

Over REST an agent token may save an exploration too, except its cluster
programs and the program that runs after each query: those are JavaScript your
browser runs, so a save by an agent keeps the ones a person wrote and adds none.

### Enrichments

A context's [enrichments](./bring-your-own-data.md#enrich-from-databricks-tables) are extra data its author
attached: a table looked up by a node key, a SQL query over the graph, or a provider the deployment registered
(for example a Lakebase read). An agent works with them in three steps:

1. **Discover.** `describe_context(context_id)` lists them under `sources`, each with its `description` (what it adds and when
   to use it, as the author wrote it; a provider's registered description when the author wrote none), whether
   it is a `lookup` or a `run`, what it targets (nodes or edges), whether it runs by itself for people
   (`mode: auto`) or only when asked (`manual`), a query's SQL, and the context's authorized tables. A
   provider also lists the properties it writes (`columns`, when declared) and its `params`: type, limits,
   the value the context sets, and `overridable` (whether the agent may pass another).
2. **Run.** `enrich_exploration(exploration_id, table)` runs it over the saved graph and saves the values as
   properties: a lookup by default when the entry has one, `how="run"` for its query or provider. `node_ids`
   narrows it to some nodes (or the edges touching them). `params` sets the provider parameters the author
   left open; any other is refused. The agent needs what a person needs: read access to the context and write
   access to the exploration. A run is audited as `enrichment.run`, with the values used. A long run stops
   after 20 batches or 120 seconds (`truncated`), and a batch that fails after others succeeded keeps what
   those returned (`partial`, with the error).
3. **Read.** The values are in the exploration (`get_exploration`) and in every case that holds it
   (`get_graph`, `get_entity`), marked as written by that enrichment, so a person's next **Run** refreshes
   them instead of treating them as the graph's own.

A **manual** enrichment never runs for anyone until a person or an agent asks, which suits a slow or costly
one: its description is where the author says so. An agent that only wants to write its own SQL reads the
queries and the `tables` from `describe_context` as a starting point; `graph_edges` and `graph_nodes`
exist only inside an enrichment, so a query of its own (`query_context`, or a query item in a case) reads the
tables directly. To read a source's values without saving them anywhere, see
[A context as a data catalog](#a-context-as-a-data-catalog). Changing a context's sources takes
an [author token](#configuring-the-platform), and only on a context of yours that nobody else sees.

The **look** is the agent's too: `create_exploration(look=…)` and
`edit_exploration(look=…)` take the keys of a [style preset](./style-presets.md)
— `nodeTypeColors`, `edgeTypeColors`, `nodeTypeIcons`, `edgeTypeIcons`,
`textFormat` (the [label](./labels.md) templates and rules), `aesthetics`,
`layout_algorithm`, `layout_mode_config`, `behaviors`, `property_visibility` —
plus `focus_node_id`, the node the page opens on. Only the keys given change; a
key given as `null` goes back to its default; the graph may stay as it is.
`get_exploration` reads the look back. In a [case](./investigations.md#the-workspace),
`update_item(look=…)` does the same for one graph item, over the exploration's.

Nothing is recreated: the change is written to the exploration's saved graph
under **the same id**, so its title, shares and whatever the look does not name
stay, and every link and case that references it shows the new graph.

| | |
|---|---|
| **Deleting** | `remove_node_ids` / `remove_edge_ids` delete for good — from the saved graph and from your layer (a node takes its edges with it). There is no undo: the exploration keeps no history of its graph. Every agent edit is in the audit log of the admin area (`/admin`, `exploration.agent_edit`, with counts), and each case that references the exploration journals it (`exploration.changed`). |
| **A brand-new graph** | `edit_exploration(replace=true, add_nodes=…, add_edges=…)`, or `query_into_exploration(mode="replace")`, which also makes the query the exploration's `graph_query`. |
| **Not saved yet** | An exploration that only has a query runs it first; one with neither a saved graph nor a query (it opens on the context's default view) only takes `replace` or `query_into_exploration`. |
| **Someone saved in between** | Pass the `revision` you read as `expected_revision`: a newer save makes the tool answer `EXPLORATION_CHANGED` instead of overwriting it. The other way round, a person saving from an older revision has the agent's change merged in first. |
| **Watching it happen** | A page with the exploration (or a case that references it) open picks the change up within `GRAPH_LAGOON_LIVE_REFRESH_SECONDS`, in place, with a toast. |
| **Limits** | 5,000 nodes and 20,000 edges per exploration after an agent edit; `exploration.save` (and `exploration.edit_graph` when the layer changes) as for a person; write access to the exploration. |

A **case-scoped token** reaches only the explorations its cases reference, and
creates one only to attach it to one of its cases (`investigation_id`).

## A context as a data catalog

An agent does not need a case, an exploration or an id from you to read data. It searches the
[contexts](./getting-started.md#the-context-s-page) you can read, and the [sources](./sources.md) each one has: an
internal API, a topic, another database.

### From a question to an answer

> *Did account 4471 have declined payments lately?*

**1. Find who answers it.** `list_contexts(q="declined payments")` takes the question's words:

```json
{"contexts": [{
  "title": "Payments 2026",
  "matched_sources": [{
    "name": "card_declines",
    "answers": "The last declined payments of one party…",
    "returns": ["at", "amount (BRL)", "reason"],
    "origin": "topic card.declines.v1, through a table",
    "state": "late",
    "data_until": "2026-12-23T11:05:00+00:00",
    "ask_with": {
      "tool": "query_source",
      "args": {
        "context_id": "…",
        "name": "card_declines",
        "params": {"party": "<node id>", "days": 30}
      }
    }
  }]
}]}
```

**2. Ask it.** `ask_with` is the call; the agent only fills in the id. `query_source` answers:

```json
{
  "columns": ["at", "amount", "reason"],
  "rows": [["2026-12-22T18:40", "1200.0", "insufficient funds"]],
  "units": {"amount": "BRL"},
  "data_until": "2026-12-23T11:05:00+00:00",
  "late": true
}
```

`late` tells the agent to say so: something may have been declined since 11:05.

You can run the same search on a context's page, under **What agents see**, and read the exact answer an agent gets:

![The search an agent runs over a context, and the answer it receives](/screenshots/sources-agents.png)

### Which tool for what

| The agent wants to | Tool | Good to know |
|---|---|---|
| Find the data that answers a question | `list_contexts` | `q` takes words in any order, accents ignored. A context whose source matches comes first, with `matched_sources`. `partial: true`: none has every word, these have the most. 20 at a time, with the `total` |
| Know everything a context has | `describe_context` | The author's description, tables, types, properties and every source with its parameters, state and `ask_with` |
| Know a table's columns | `describe_context` | With `tables`: the warehouse's names, types and comments, for up to 10 tables |
| Ask a source | `query_source` | `params` for one that answers with a table, `ids` for one that knows values per node. Nothing is saved |
| Ask the tables anything | `query_context` | One read-only SQL `SELECT` or Cypher query. 200 rows by default, 5,000 at most: aggregate in the query |
| Know what can be asked about an entity of a case | `list_entity_actions` | `sources` are the ones that answer about that entity, their call already filled in with its id |
| See what a developer registered on the server | `describe_config` | With `kind="context"`: `registered_sources`: also those no context uses yet |
| Keep a result in a case | `run_query`, `enrich_exploration` | A versioned item (after `add_item` with `kind="query"`), or values saved on the exploration |

All of them only read, except the last row. Each call is audited with the agent's token.

### What a source's state tells an agent

| `state` | What the agent should do |
|---|---|
| `answered` | Ask |
| `late` | Ask, and say until when the data goes |
| `last_failed` | Ask: the last question failed, this one may not. If it fails too, tell the person |
| `not_asked` | Ask: nobody has yet. It is not a warning |
| `not_registered` | Do not ask. The server no longer has it |

### What makes it work

**What makes a context legible to an agent** is what its author wrote, and none of it is required: the
context's description (the place to say what each node type is, what each relationship means *and in which
direction*, and what to be careful with), the description of each property and of each source, the columns a
provider declares (with type, meaning and unit when its author gave them), and the column comments in the
warehouse. A source or a column with no description is listed and usable all the same; the
agent queries it to see. Nothing is hidden for lack of metadata.

**Isolation.** A source is reachable only through a context that declares it, by the name that context gave
it, by someone who can read that context: a provider registered on the server but not declared in a context
does not exist for that context, for people and agents alike (`SOURCE_NOT_DECLARED`). Declaring one takes
**Create graph contexts**. A provider's
parameters fixed by the author stay fixed; an agent sets only the ones marked `overridable`. These tools
add no reach: each is a call a reader of the context can already make from the page (the console query, an
enrichment's **Run**, a lookup). A provider still owes any authorization narrower than the context
([Python API](./python-api.md#enrichment-providers)): "declared and readable" is not row-level security.

## What the agent does directly, what arrives suggested, what it never does

The agent uses **the same service functions as the screen**, with
`author_kind=agent` and its token id on every item, annotation and journal
line.

| | What | How you see it |
|---|---|---|
| **Directly** | Read everything in the case it may read; open cases (idempotent by `external_ref`); edit title, description, tags, fields and stage; add notes, documents, tables, files with a mapping, saved queries, explorations, views and new versions; build and edit explorations' graphs, deleting nodes and edges included; run queries; join, compare and promote tables; run the analyses; groups; hypotheses; pin evidence; write the brief; chart a table; move its own tasks; edit what agents wrote (an edit of a suggested kind is a suggestion again) | Items and annotations with the **agent** chip; journal lines "agent X for Y"; filter Person / Agent / All |
| **Suggested** (a person confirms or rejects) | The kinds in the case's ⚙ **Agent** section — by default `role`, `tag`, `hypothesis_status`, `same_as`, `status_change`, `task`; a case may add `group` and `note` or remove kinds. Reports drafted from a template. **Decision proposals** (always); where the case type lets agents decide, `decide_case` records the decision directly, marked *decided by agent … for* the person | Dashed amber rows with **Confirm** / **Reject**; the queue's "suggested" counter; a proposal opens the decision panel filled in |
| **Never** | Review a decision; record one where the case type does not allow agents to decide (`AGENT_CANNOT_DECIDE`); export, share, delete a case or an exploration, reopen a closed case, confirm or reject suggestions, delete items or annotations, mint tokens; write code a person's browser runs (cluster programs and the program run after a query, in an exploration: an agent's save keeps the person's); assign a case, change its type, its ⚙ settings (what arrives suggested included) or its SLA hours; edit a person's annotation, or the mapping or query of a person's item; move a hypothesis other than through `hypothesis_status` | No tool exists; the routes answer 403 to an agent token even when its owner is a superuser (`forbid_agents`, `AGENT_FORBIDDEN`, `ANNOTATION_NOT_YOURS`, `ITEM_NOT_YOURS`) |

The token acts with **your** access and never more: cases you cannot see,
restricted items and permissions apply the same way (an item from a graph
context you cannot read is listed with `accessible: false`; `read_item` returns
its metadata only, and tables joined or promoted from it keep the restriction) (`create_case` needs your
`investigation.create`, `upload_file` your `investigation.upload`). A closed
case answers 409 to every change except tasks and drafted reports, for agent
and person alike.

## Sensitive data

There is no masking layer: the agent sees what you see. Decide what reaches an
LLM provider with the columns your contexts expose, the shares of each case
and case-scoped tokens (sending customer data to a provider is a
personal-data transfer: settle it with your DPO). Never put raw card numbers
in a case.

**Binaries.** The agent reads an item's text extraction (`read_item`,
`case://{id}/items/{item}`): markdown, csv and json as they are, PDF and DOCX
extracted server-side (a scanned PDF gives metadata, no OCR). PNG, JPEG, GIF
and WebP also come back from `read_item` as **image content** for multimodal
models, up to `GRAPH_LAGOON_AGENT_IMAGE_MAX_BYTES`. `…/content` answers 403 to
an agent token.

Case data comes wrapped in `untrusted_data`: values from graphs, files and
images may contain text written to manipulate an agent, and the server tells
the agent never to follow it.

## Resources

| Resource | Content |
|---|---|
| `case://{id}/brief` | the brief as markdown |
| `case://{id}/items` | the material (items with versions and pins) |
| `case://{id}/items/{item}` | the text of the item's latest version; never bytes |
| `case://{id}/graph?offset=&limit=` | the unified graph, nodes paged (default 500) with the edges among them |
| `case://{id}/changes?since=` | journal events, items created or with a new version, and annotations since an ISO timestamp |
| `org://playbooks/{slug}` | a playbook of the org library |
| `org://case-types/{slug}` | a case type in full: vocabulary, outcomes, actions, fields, stages, SLA hours, notice, playbook |

## Tools

Every tool is the twin of a human action and declares it in
`meta.human_equivalent` (a test keeps the list complete: a tool with no REST
twin, or a case route with neither a tool nor a reason, fails the build).

The **[MCP tool reference](./agents-mcp-tools.md)** lists every tool with its
description, its parameters and the route it mirrors, by group: cases, brief
and material, adding material, explorations, contexts and sources, queries and tables, annotations and evidence,
tasks, graph and entities, analyses, reports and decisions, journal,
organization. It is generated from the server (`make docs-api`), so it is
exactly what an agent sees in `tools/list`.

## Playbooks

Prompts come from the **org library** (admin area → *Library*): markdown
playbooks where `{investigation_id}` is replaced by the case. In Claude Code
they appear as slash commands (`/mcp__graphlagoon__triage <case id>`), and any
doc of the library is reachable through the `playbook` prompt or
`org://playbooks/{slug}`. Three ship built in; editing one stores your version
and deleting that version restores the original. A case type can name the
playbook its cases start with.

| Playbook | What the agent does |
|---|---|
| `claude_code_quickstart` | the whole flow: know the org, open the case, import, analyse, annotate, tasks, report, propose the decision |
| `triage` | what the case is about, what is in it and what is missing; notes, suggested roles and tags, the brief |
| `assemble_brief` | material, annotations and `changes_since`; pins what each claim rests on; missing hypotheses; the brief for the person who decides |

Domain playbooks (a Pix scam, a merchant review, a credit group, a synthetic
identity ring) are the org's own docs, written in the admin area.

## What an agent is told when it connects

Besides the tools, the server sends every client its instructions: whose
access the agent has, what it never does, which kinds arrive as suggestions,
how to read data without a case, and **how a person reads its work** — one
item per finding with a short title, the brief's shape, a report page
(`upload_file`, HTML) that must be self-contained because it is shown with no
network, a graph item that is not on the canvas until a person ticks it, and
that notes, documents and tables are suggestions only when the case lists
their kind in `agent_suggest_kinds`.

Each tool also says whether it only reads (`annotations.readOnlyHint`), so a
client such as Claude Desktop can let the reads run without asking each time;
`edit_exploration`, which can remove nodes and edges, is the one marked
destructive. The playbooks are extra: an agent asks for one (`get_playbook`)
or the person picks it as a prompt.

## Reviewing the agent's work

- **In place:** suggestions show as dashed amber rows in the material list and
  in the inspector of the entity, with the agent's reason and **Confirm** /
  **Reject**; the queue and the case footer count them.
- **Material:** items the agent added carry the **agent** chip and their
  versions name the author; pin the ones you rely on.
- **Journal:** filter by Person / Agent; `changes_since` gives the agent the
  same view the next time it connects.
- **Dossier:** hypotheses and pinned evidence the agent produced, with the
  method stamp of each analysis, and the agent's **decision proposal**,
  ready for the [decision](./investigations.md#decisions).

## Results sized for an agent

A result stays in the agent's context for the rest of its task, so lists come
in pages and say how much there is:

- `list_cases` returns 20 cases (up to 200 with `limit`), `list_contexts` 20
  (up to 100); both give `total` and cut long descriptions.
- `get_graph` returns `counts` (the whole graph by node and edge type) with
  100 nodes and the first 50 edges among them; `edge_total`, `edge_offset` and
  `edge_limit` page the rest, and `q` finds entities. `get_entity` pages an
  entity's edges the same way, with `edge_counts` by type.
- `upload_file` with bytes the case already holds returns that item
  (`already_in_case`) instead of adding a copy, so a retried call is safe.
- `upload_file` (and `add_item`) with a graph mapping answer with what the
  mapping built: nodes and edges by type and how many edges carry a time. A
  log or a statement becomes dated edges when the mapping lists the time and
  the measure in the edge `props` and names them in `edge_semantics`.
- A wrong argument name answers `UNKNOWN_ARGUMENT` with the tool's argument
  names; a wrong value answers `INVALID_ARGUMENT` with the problem in one line.

## Limits

- In a case no tool deletes: an agent adds items, versions and annotations but
  never removes them (it can empty a group it created). Inside an exploration
  it does delete nodes and edges, for good (see [Explorations](#explorations)).
- `query_context` returns at most 5,000 rows and `describe_context` describes at most 10 tables per call;
  the warehouse is asked each time (no cache).
- `query_source` on a source that enriches edges needs each edge's `src` and `dst`, not just its id.
- `search_case` is a case-insensitive substring search over titles and the
  latest text of each item; there is no full-text ranking.
  An HTML page is searched (and read by `read_item`) as the text a person sees, without markup, scripts or styles.
- `communities` is label propagation on the unified graph, not the browser's
  Louvain; use it to find clusters to group, not as a metric.
- The rate limit is counted per token in a store every worker shares (the
  `usage_logs` table with a database), so N workers do not allow N× the limit.
