# Cluster programs

A cluster program is a context's `cluster_programs` entry, written with
`apply_config(kind="context")` (author-scoped tokens only). Each entry is the
object under "Answer format" plus a `program_id`: a stable unique string, kept
when you change the program. Whatever you write or change is saved held:
by default it never runs until a person reads it and turns it on.

Read the context first: `describe_context` gives its node and relationship
types, properties, query templates, sources and enrichments. Use only names it
lists. Check a document with `validate_config` before `apply_config`.

## How a cluster program runs

- Your code runs as the **body of a function** that receives a single `context`
  object. These variables are already destructured and in scope:
  `nodes`, `edges`, `selectedNodeIds`, `selectedEdgeIds`, `params`,
  `metric`, `metrics`. (Do not declare your own top-level `const` with any
  of these names.)
- Programs can declare **parameters** (text, number, boolean, or dropdown) in the
  `parameters` list of your answer (see "Answer format"). Their values arrive
  already typed in `params` and are read as `params.<id>` (e.g.
  `params.threshold`). Prefer a parameter over a hardcoded constant when a value
  is likely to be tweaked between runs.
- Your code MUST `return` an **array of cluster objects**. Returning anything
  else is an error.
- Do NOT wrap the code in a function, do NOT use `import`/`require`, and do NOT
  access the DOM or network. Only plain JavaScript and the `context` inputs.

## Input shape (`context`)

```js
// Only what is visible on the canvas: filters and "show only" leave nodes and edges out.
nodes: Array<{
  node_id: string,
  node_type: string,
  properties?: Record<string, unknown>,
}>
edges: Array<{
  edge_id: string,
  src: string,   // source node_id
  dst: string,   // destination node_id
  relationship_type: string,
  properties?: Record<string, unknown>,
}>
selectedNodeIds: string[]
selectedEdgeIds: string[]
params: Record<string, string | number | boolean>  // values of parameters declared in "parameters"
// Session-computed metrics (Metrics panel). ref = metric name or id; returns
// undefined when not computed / no value for the item. A name shared by a
// node and an edge metric resolves node-first.
metric: (ref: string, id: string) => number | string | boolean | null | undefined
metrics: Array<{ id: string, name: string, target: 'node' | 'edge', valueType: string }>
```

Example: `const pr = metric('PageRank', node.node_id) ?? 0`. Metrics only
exist while computed in the session — guard for `undefined`, and prefer
`node.properties` when an equivalent column exists.

A parameter can also be bound to the right-clicked node's metric with the node
binding `metric:<name>` (like `prop:<name>`); the run aborts with a message
when the metric has no value for that node.

## Output shape (return value) — array of clusters

Each cluster object supports these fields:

```js
{
  cluster_name: string,        // REQUIRED, human-readable label
  node_ids: string[],          // REQUIRED, ids of nodes in this cluster (must exist in `nodes`)
  cluster_class?: string,      // optional category tag (default 'default')
  figure?: 'circle' | 'box' | 'diamond' | 'hexagon' | 'star',  // default 'circle'
  state?: 'open' | 'closed',   // default 'closed' (closed = collapsed into one node)
  color?: string,              // optional hex color, e.g. '#42b883'
  description?: string,         // optional description
}
```

### Rules the tool enforces (your code must satisfy them)

- `cluster_name` is required; `node_ids` must be an array.
- Every id in `node_ids` must reference a node that exists in `nodes`.
- `figure` must be one of: circle, box, diamond, hexagon, star.
- `state` must be 'open' or 'closed'.
- The code runs synchronously in a sandboxed Web Worker (no DOM, `window`,
  network or storage) and must finish within 10 seconds or it is stopped.
- Return plain data only (strings, numbers, arrays, objects) — no functions.

## Answer format — ONE JSON object

```js
{
  "program_name": string,          // REQUIRED, short label shown in the tool
  "description": string,           // optional, one sentence
  "code": string,                  // REQUIRED, the JavaScript body (newlines as \n)
  "show_in_context_menu": boolean, // optional: also offer it on a node's right-click menu
  "wait_for_enrichment": boolean,  // optional: run only after the enrichment succeeded
  "parameters": [                  // optional, values arrive as params.<id>
    {
      "id": string,                // REQUIRED, a JavaScript identifier, e.g. "threshold"
      "type": "text" | "number" | "boolean" | "select",
      "label": string,             // optional, shown in the form
      "description": string,       // optional, help text under the input
      "default": string | number | boolean,  // optional, typed like "type"
      "options": string[],         // REQUIRED for "select": the allowed values
      "required": boolean,         // default true (ignored for boolean)
      "node_binding": "node_id" | "node_type" | "prop:<name>" | "metric:<name>"
                                   // optional: on a right-click run, take the value
                                   // from the clicked node
    }
  ]
}
```

A required parameter with no default and no node binding makes the right-click
run ask for its value first; give a default when a sensible one exists.

Set `wait_for_enrichment` to true when the code reads a property that enrichment
adds: the automatic run after a query then waits for those values.

## Worked example (group nodes by their type)

```js
// Group nodes by node_type, one cluster per type
const byType = new Map();
nodes.forEach(node => {
  if (!byType.has(node.node_type)) byType.set(node.node_type, []);
  byType.get(node.node_type).push(node.node_id);
});

const colors = ['#ef4444', '#f59e0b', '#10b981', '#3b82f6', '#8b5cf6', '#d946ef'];
const clusters = [];
let i = 0;
byType.forEach((nodeIds, nodeType) => {
  clusters.push({
    cluster_name: nodeType + ' Cluster',
    cluster_class: 'by-type',
    figure: 'circle',
    state: 'closed',
    node_ids: nodeIds,
    color: colors[i % colors.length],
    description: nodeIds.length + ' nodes of type ' + nodeType,
  });
  i++;
});

return clusters;
```
