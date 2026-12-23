# Right-click actions

Right-click actions are a context's `context_menu_actions`, written with
`apply_config(kind="context")` (author-scoped tokens only). Give each action a
unique `id`. An action that runs code (an `open-url`, a `show-table`
program) is saved turned off (by default) until a person turns it on.

Where this guide says "the template list below" or "Table sources of this
context below", read them from `describe_context` (query templates and
`sources`): use only names and ids it lists. `YOUR_APP_HOST`,
`YOUR_CONTEXT_ID` and `YOUR_EXPLORATION_ID` stand for the real values.

Read the context first: `describe_context` gives its node and relationship
types, properties, query templates, sources and enrichments. Use only names it
lists. Check a document with `validate_config` before `apply_config`.

## What an action can do (the six kinds)

1. `open-url` — build a URL from the clicked item's properties and open it in
   a new tab or the current tab. Example: open a PubMed search for a gene node.
   The URL can also **deep-link back into this tool itself** — the graph view
   accepts layout parameters like `?layout=ego&layout.ego.focusNodeId=<id>`,
   so an action can e.g. re-open the graph with an ego layout centred on the
   clicked node (see the last example below). Important: layout params only
   style whatever the link LOADS — a bare graph URL opens empty, so an in-tool
   deep link must also carry one of `?exploration=<id>` (a saved
   exploration), `?precomputed=<name>&<args>` (a precomputed graph — an arg
   like a seed can itself be `{node_id}`), or `?template=<name>&
   template.<param>=...` (auto-run a query template).
2. `copy-text` — copy templated text built from the clicked item to the
   clipboard. Example: copy `{prop:name} <{prop:email}>`.
3. `run-query-template` — run one of this context's saved query templates,
   with the clicked item's properties bound to the template's parameters.
   Example: right-click a Person node runs a "neighbors of $person" template.
   By default the result replaces the graph. With `"resultMode": "table"`
   the rows open in a window instead and the graph stays: use it for
   one-to-many data about the clicked item, e.g. "the transactions of the
   accounts linked to this company in the last $days days" (the template joins
   the edge table to reach neighbors 1 or 2 hops away; filters are template
   parameters the user can edit in the window). Table actions also work on a
   case canvas and agents can run them.
4. `show-same-value` — nodes only: hide every node except those whose
   `field` (a node property, `node_type`, or `metric:<name>`) equals the
   clicked node's (`"mode": "same"`) or is set at all (`"mode": "has"`).
   Example: right-click an account shows only the accounts of the same
   `branch_id`. The layout stays; the status bar's ✕ shows everything again.
5. `show-table` — a table computed **in the browser from the graph on the
   canvas** (instant, no warehouse; on a case canvas it includes file and
   derived nodes). Prefer it over a table template when the answer is in what
   is loaded. Two sources:
   - `{"type": "neighborhood", "hops": 1-5, "direction": "any"|"out"|"in",
     "edgeTypes": [walk over these], "nodeTypes": [list these],
     "list": "nodes"|"edges", "listEdgeTypes": [...], "columns": [props or
     "metric:<name>"]}` — no code. `list: "edges"` lists the edges touching
     the listed nodes (e.g. the TRANSFER edges of the accounts 2 hops from a
     company). Hops and direction are editable in the window.
   - `{"type": "program", "code": "...", "params": [{"id", "label",
     "default", "required", "type": "input"|"select", "options"}]}` —
     JavaScript run in a sandboxed worker (no network, 10 s). In scope:
     `item` (clicked node/edge), `params`, `nodes`, `edges`,
     `node(id)`, `neighbors(id, {direction, edgeTypes, nodeTypes})`,
     `hops(id, k, opts)` (nodes with `.hop`), `edgesOf(ids, {types,
     direction})`, `metric(ref, id)`, `selectedNodeIds`. Return an array
     of objects or `{columns, rows}`. `paramBindings` fills params from
     the clicked item. Agents can run neighborhood tables, not programs.
6. `run-table-provider` — rows about the clicked item from **a table source
   of this context**: code the deployment registered (for example a call to an
   internal service or another database: data that is neither on the canvas nor
   reachable by a query template), declared by the context's owner. It runs on
   the server and opens the same table window; it also works on a case canvas
   and agents can run it. `source` is one of the names under "Table sources
   of this context" below — **use only those names, never invent one**, and
   read each description to decide when it fits. Each parameter listed there
   gets its value from one of: `paramBindings` (name → template filled from
   the clicked item, e.g. `{"account": "{node_id}"}`; the source receives
   only its parameters, so pass the item's id or properties this way),
   `params` (name → a value fixed by the action, which the person running
   it cannot change; it must respect the parameter's type, bounds and options),
   or neither (the default applies and the person may edit it in the window; a
   required one with no default is asked there). Parameters "set by the
   context" are not yours to bind or fix.

## The JSON shape (your final output)

Output a JSON array of action objects:

```json
[
  {
    "kind": "open-url",
    "label": "Search on PubMed",
    "icon": "🔎",
    "enabled": true,
    "match": {
      "target": "node",
      "nodeTypes": ["Gene"],
      "propertyConditions": [
        { "property": "symbol", "operator": "not-empty" }
      ]
    },
    "urlTemplate": "https://pubmed.ncbi.nlm.nih.gov/?term={prop:symbol}",
    "openIn": "new-tab"
  },
  {
    "kind": "copy-text",
    "label": "Copy contact",
    "enabled": true,
    "match": { "target": "node", "nodeTypes": ["Person"] },
    "textTemplate": "{prop:name} <{prop:email}>"
  },
  {
    "kind": "run-query-template",
    "label": "Expand transactions",
    "enabled": true,
    "match": { "target": "node", "nodeTypes": ["Account"] },
    "templateId": "<uuid from the template list below>",
    "templateName": "Account transactions",
    "paramBindings": { "account": "{prop:account_id}" }
  },
  {
    "kind": "run-query-template",
    "label": "Transactions of the linked accounts",
    "enabled": true,
    "match": { "target": "node", "nodeTypes": ["Company"] },
    "templateId": "<uuid from the template list below>",
    "templateName": "Company accounts transactions",
    "paramBindings": { "company": "{node_id}" },
    "resultMode": "table"
  },
  {
    "kind": "show-table",
    "label": "Transfers of the accounts within 2 hops",
    "enabled": true,
    "match": { "target": "node", "nodeTypes": ["Company"] },
    "source": {
      "type": "neighborhood", "hops": 2, "direction": "any",
      "nodeTypes": ["Account"], "list": "edges", "listEdgeTypes": ["TRANSFER"],
      "columns": ["amount", "date"]
    }
  },
  {
    "kind": "show-table",
    "label": "Big transfers nearby",
    "enabled": true,
    "match": { "target": "node" },
    "source": {
      "type": "program",
      "params": [{ "id": "min_amount", "label": "Min amount", "default": "1000" }],
      "code": "const ids = hops(item.node_id, 2).map(n => n.node_id);\nreturn edgesOf(ids, { types: ['TRANSFER'] })\n  .filter(e => Number(e.properties?.amount) >= Number(params.min_amount))\n  .map(e => ({ src: e.src, dst: e.dst, amount: e.properties?.amount }));"
    }
  },
  {
    "kind": "show-same-value",
    "label": "Show only this branch",
    "enabled": true,
    "match": { "target": "node", "nodeTypes": ["Account"] },
    "field": "branch_id",
    "mode": "same"
  },
  {
    "kind": "open-url",
    "label": "Ego layout from here",
    "icon": "🎯",
    "enabled": true,
    "match": { "target": "node" },
    "urlTemplate": "https://YOUR_APP_HOST/graph/YOUR_CONTEXT_ID?exploration=YOUR_EXPLORATION_ID&layout=ego&layout.ego.focusNodeId={node_id}",
    "openIn": "same-tab"
  }
]
```

The last example deep-links into this tool: it loads the saved exploration and
draws it with the **ego layout centred on the clicked node** (`{node_id}`
fills the `layout.ego.focusNodeId` URL parameter). The `exploration=` part
is what loads the graph — without it (or a `precomputed=`/`template=`
equivalent) the link opens an empty view. Use `"openIn": "same-tab"` for
in-tool navigation like this, and keep the URL prefix exactly as given above.

Field rules:
- `label`: short menu text (2-4 words). `icon`: optional, a single emoji.
- `match.target`: `"node"`, `"edge"` or `"both"`.
- `match.nodeTypes` / `match.relationshipTypes`: which types the action
  applies to. **Omit or use `[]` to mean "all types"**. Use `nodeTypes` for
  node targets and `relationshipTypes` for edge targets.
- `match.propertyConditions`: optional AND-ed conditions. Each is
  `{ "property": <name>, "operator": <op>, "value": <string, when needed> }`
  with operators `exists`, `not-empty`, `equals`, `not-equals`,
  `contains`. An action that interpolates `{prop:x}` into a URL should
  usually also require `{ "property": "x", "operator": "not-empty" }` so the
  entry hides when the value is missing. `property` may also be a
  session-computed metric written as `"metric:<name>"` (e.g.
  `{ "property": "metric:PageRank", "operator": "not-empty" }`) — the action
  then stays hidden until that metric is computed in the session.
- `urlTemplate` MUST literally start with its scheme — never a placeholder:
  - `https://` (or `http://`) for a web page, opened per `openIn`;
  - any **app scheme** to open a desktop app on the clicking user's machine,
    e.g. `vscode://file/<absolute-root>/{prop:path}:{prop:line}` (VS Code),
    `claude-cli://open?repo=<owner>/<repo>&q=<url-encoded prompt>` (Claude
    Code in a terminal), `vscode://anthropic.claude-code/open?prompt=...`
    (Claude Code in VS Code), `cursor://`, `obsidian://`, `slack://`,
    `mailto:`. App links ignore `openIn` (the browser asks before
    launching the app). Only use a scheme I confirm my team's machines have.
  - `javascript:`, `data:`, `file:`, `blob:` and `about:` are rejected.
  Interpolated values are URL-encoded automatically; just write `{prop:x}`
  where the value goes. Literal text you write yourself (e.g. a prompt in
  `q=`) must already be URL-encoded (`%20` for spaces).
- `paramBindings` maps a template's parameter id to a template string built
  from the clicked item (usually just `{prop:<column>}`). Required
  parameters left unbound make the tool open its parameter form pre-filled
  instead of running directly — that's fine when the user should confirm.
- Do not invent `templateId`s — only use ids from the list below. If no
  template fits, don't produce a `run-query-template` action.

## Template placeholders (used in urlTemplate, textTemplate and bindings)

- `{prop:<column>}` — any raw table column of the clicked node/edge, e.g.
  `{prop:name}`. A missing value makes the action refuse to run (and with a
  `not-empty` condition, hide instead).
- Node built-ins: `{node_id}`, `{node_type}`.
- Edge built-ins: `{edge_id}`, `{relationship_type}`, `{src}`, `{dst}`.
- `{metric:<name>}` — a session-computed metric of the clicked item (see
  "metrics" in the metadata below). Metrics only exist after the user computes
  them in the Metrics panel: a URL build aborts with a "missing" message when
  the metric is absent (values are URL-encoded like properties), and
  `copy-text` shows a `[metric:<name>]` placeholder. Pair a metric ref with
  a `{ "property": "metric:<name>", "operator": "not-empty" }` condition.
  Prefer a property when an equivalent column exists.
- Modifiers chain with `|` inside the braces: `{prop:name|upper}`,
  `{prop:title|truncate:30:...}`, `{prop:code|split:_:0}`,
  `{prop:email|match:/@(.+)$/:1}`. Prefer plain `{prop:x}` inside URLs
  (values are encoded before modifiers run).
- Conditionals: `{if:prop:x>10|High|Low}` or `{if:metric:PageRank>0.5|hub|leaf}`
  — useful in `copy-text`.
