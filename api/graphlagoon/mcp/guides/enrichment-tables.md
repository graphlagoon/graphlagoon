# Enrichments

Enrichments are a context's `enrichment_tables`, written with
`apply_config(kind="context")` (author-scoped tokens only) as a JSON list
whose entries have the keys of the YAML below. The providers and table sources
registered on this server are under `sources` in `describe_context`: use
only those names. Before writing a query, read the tables' columns with
`describe_context(tables=[...])`; never guess column names.

Read the context first: `describe_context` gives its node and relationship
types, properties, query templates, sources and enrichments. Use only names it
lists. Check a document with `validate_config` before `apply_config`.

## What an entry is

Each entry is one **authorized table** (catalog.schema.table on Databricks). Being listed is what
lets a query read the table. An entry may also:

1. **Look nodes up by key** (for the investigation inspector): `key_column`, `match_node_types`,
   `columns` (the only columns that leave), optional `match_source`, `cardinality`, `promote`.
2. **Enrich with a query**: SQL that runs on the Databricks SQL warehouse right after every graph
   query (`run: auto`) or by hand (`run: manual`), and adds properties to the **edges** or the
   **nodes** on the canvas (`target`).

An entry with neither just authorizes its table so another entry's query can join it.

3. **Or, with no table at all, enrich with a provider**: code the deployment registered in Python
   (it may call an internal service or another database). The entry only names it (`provider.name`),
   picks the `target` and `run`, and may set its parameters. See "Providers" below.
4. **Or declare a table source** (`table_provider`): rows about one item from registered code,
   for right-click actions and AI agents. See "Table sources" below.

Give every entry that looks nodes up or runs a query a `description` (optional, up to 1000
characters): what it answers and when to ask it, in one or two sentences. AI agents find an entry by
searching this text for words, with no synonyms: use the words people would use in a question
("risk", "failed payments"), not only the column names. Do the same for a provider or a table source.

## Providers

In a provider entry: `params` sets parameter values (only declared names, inside their bounds);
`runtime_params` lists the parameters whoever runs it by hand (a person or an AI agent) may
change — leave it out unless I ask, so nobody changes a value I fixed. `node_props: true` /
`edge_props: true` send the node / edge properties to the provider (otherwise ids and types only):
set them only when the provider's description says it needs them. A provider entry has no
`table`, `query` or lookup fields.

## Table sources

A **table source** is a different kind of entry: it enriches nothing. It declares that this context
may use a registered *table provider* — code that returns **rows about one node or edge** (the
transactions of this account from the ledger service). Right-click actions and AI agents then use
it by the entry's `name`; a provider this list does not declare cannot be used in this context.

In a table source entry (`table_provider`): `params` sets this context's values;
`runtime_params` lists the parameters whoever asks may set (an action's binding, a person in
the table window, an AI agent). List there the ones that identify what is asked (an account id, a
window); leave out the ones that scope the data for this context (a tenant, a region), which then
stay fixed. It has no `table`, `query`, lookup or `provider` fields.

## How a query reads the graph

The SQL reads two virtual tables holding the graph on screen (a batch of up to 500 edges or nodes):

| Table | Columns |
|---|---|
| `graph_edges` | `edge_id`, `src`, `dst`, `relationship_type`, `props` MAP<STRING,STRING> |
| `graph_nodes` | `node_id`, `node_type`, `props` MAP<STRING,STRING> (empty unless `node_props: true`) |

`src` and `dst` are node ids. Read a property as `e.props['name']` (always a string: cast it).

- `target: edges` → return an `edge_id` column. `target: nodes` → return a `node_id` column.
- Every other returned column becomes a property with that column name. Give clear snake_case aliases.
- Return at most one row per id (aggregate with GROUP BY; only the first row per id is used).
- NULL values are ignored. A value the item already has wins unless `overwrite: true`.

## Rules the server enforces (a query that breaks one is refused)

- One read-only SELECT (WITH … SELECT is fine). No DML, DDL, or several statements.
- Every table it names must be an entry of this list (or the context's own table above).
- No CTE may be named `graph_edges` or `graph_nodes`; no entry's table may be either name.
- `name`: lowercase letters, digits and _ (starts with a letter), unique. `label` is what people see.
- Tables must come from the sources the administrator allows; saving needs the "Create graph contexts" permission.
- No query may read a table that is not in this list or the context's own tables, for anyone.

## YAML format

```yaml
enrichment_tables:
  - name: channels            # only authorizes the table, for the join below
    label: Payment channels
    table: main.fraud.channels
  - name: tx_risk
    label: Transaction risk
    description: Risk score and channel of each transaction. Use before filtering or sizing edges by risk.
    table: main.fraud.transactions
    query:
      target: edges           # edges | nodes
      run: auto               # auto (after every query) | manual (Your data → Context enrichments)
      overwrite: false
      node_props: false
      sql: |
        SELECT e.edge_id, t.risk_score, c.name AS channel
        FROM graph_edges e
        JOIN main.fraud.transactions t ON t.tx_id = e.props['tx_id']
        JOIN main.fraud.channels c ON c.id = t.channel_id
  - name: account_activity
    label: Account activity
    table: main.fraud.ledger
    query:
      target: nodes
      run: auto
      sql: |
        SELECT n.node_id, count(*) AS tx_90d, sum(l.amount) AS volume_90d
        FROM graph_nodes n
        JOIN main.fraud.ledger l ON l.account_id = n.node_id
        WHERE l.booked_at >= current_date() - INTERVAL 90 DAYS
        GROUP BY n.node_id
  - name: devices
    label: Login devices
    table: main.risk.devices
    key_column: account_id    # node lookup for the investigation inspector
    match_node_types: [Account]
    match_source: node_id     # or {kind: prop, name: <node property>}
    cardinality: many         # one: columns become node properties; many: a table in the inspector
    columns: [device_id, ip, seen_at]
```
