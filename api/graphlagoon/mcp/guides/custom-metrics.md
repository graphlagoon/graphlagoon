# Custom metrics

A custom metric is a context's `metric_definitions` entry, written with
`apply_config(kind="context")` (author-scoped tokens only). Each entry is the
object below plus an `id` (letters, digits, `_` and `-`; keep it when you
change the metric); `describe_config("context")` has the full schema. What
you write or change is saved held (by default) and never runs until a person
turns it on.
A numeric metric can size nodes in a look as `custom:<id>`.

Read the context first: `describe_context` gives its node and relationship
types, properties, query templates, sources and enrichments. Use only names it
lists. Check a document with `validate_config` before `apply_config`.

## How a custom metric runs

- Your code is the **body of `function(item, ctx)`**; it is called once per
  item and must `return` a value matching the metric's declared **value type**
  (`number`, `string` or `boolean`), or `null` when there is no value.
  Anything else (objects, NaN, Infinity, a number for a string metric…) is
  silently turned into `null`. Text is capped at 500 characters.
- It runs in a **sandboxed Web Worker**: no DOM, no network (`fetch`,
  `XMLHttpRequest`, `WebSocket`, `importScripts` are unavailable), no
  storage, no `import`/`require`. Plain JavaScript only (`Math`, `Date`,
  `JSON`, `RegExp`, `Intl`, `Map`/`Set` are fine).
- Each metric has **10 seconds** for the whole graph. Per-item cost should be
  small; if you need global work (a sort, a total), do it **once** through
  `ctx.cache` (see the percentile example).
- All inputs are **frozen** — do not mutate `item`, `ctx.nodes`, neighbour
  lists, etc. Throwing on an item just yields `null` for that item.
- Wrap anything that may fail (JSON.parse, Date.parse) so bad rows become
  `null` instead of errors.

## Input shape

```js
// item — a node:
{ id: string, type: string, properties: Record<string, unknown> }
// item — an edge:
{ id: string, relationship_type: string, src: string, dst: string, properties: Record<string, unknown> }

// ctx
ctx.degree                  // this node's degree (nodes only; undefined for edges)
ctx.degreeOf(id)            // number
ctx.neighbors(id)           // string[] — undirected, deduped
ctx.outNeighbors(id) / ctx.inNeighbors(id)
ctx.edgesOf(id)             // edge items touching id
ctx.hasEdge(src, dst)       // boolean, directed
ctx.isConnected(a, b)       // boolean, undirected
ctx.node(id)                // node item | undefined
ctx.metrics                 // { [metricName]: value } for THIS item (built-in + algorithm metrics)
ctx.metric(ref, id?)        // one value: ref = 'pagerank' (latest run), a metric name, or a metric id
ctx.community(id)           // community id | null (from the last community detection)
ctx.graph                   // { nodeCount, edgeCount, meanDegree, density }
ctx.nodes / ctx.edges       // the whole loaded population (read-only)
ctx.cache                   // plain object shared by every item of one run — memoise global work
```

Custom metrics cannot read other custom metrics.

## Worked examples

Text (value type `string`):

```js
// Domain of an e-mail column
const m = /@([^@\s]+)$/.exec(String(item.properties.email ?? ''));
return m ? m[1].toLowerCase() : null;
```

```js
// Two columns combined, whitespace collapsed
const f = String(item.properties.first_name ?? '').trim();
const l = String(item.properties.last_name ?? '').trim();
return (f + ' ' + l).replace(/\s+/g, ' ').trim().toUpperCase();
```

```js
// Bucket by the latest PageRank run
const p = ctx.metric('pagerank') ?? 0;
return p > 0.01 ? 'hub' : p > 0.001 ? 'mid' : 'leaf';
```

Number (value type `number`):

```js
// Mean degree of the neighbours
const ns = ctx.neighbors(item.id);
return ns.length ? ns.reduce((s, n) => s + ctx.degreeOf(n), 0) / ns.length : 0;
```

```js
// Percentile rank of a property — the sort runs once thanks to ctx.cache
if (!ctx.cache.sorted) {
  ctx.cache.sorted = ctx.nodes.map(n => Number(n.properties.revenue)).filter(Number.isFinite).sort((a, b) => a - b);
}
const v = Number(item.properties.revenue);
if (!Number.isFinite(v)) return null;
const s = ctx.cache.sorted;
let lo = 0, hi = s.length;
while (lo < hi) { const m = (lo + hi) >> 1; if (s[m] <= v) lo = m + 1; else hi = m; }
return lo / s.length;
```

Boolean (value type `boolean`), for an edge:

```js
// The edge is reciprocal
return ctx.hasEdge(item.dst, item.src);
```

## The entry

```json
{
  "name": "<short unique name>",
  "target": "node" | "edge",
  "value_type": "number" | "string" | "boolean",
  "description": "<one sentence>",
  "code": "<the JavaScript body, ending with a return>"
}
```
