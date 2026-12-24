# Getting Started

::: tip TL;DR
Graph Lagoon explores the graph already living in your warehouse —
Cypher transpiled to SQL over Delta tables (or Neptune / REST sources),
rendered as an interactive 2D/3D graph. Zero ETL, no dedicated graph
database.

- **Use it when** you're investigating entity relationships — fraud
  rings, supply chains, org structures — with bounded-depth neighborhoods
  (1–4 hops) over data you already have in tables.
- **Not the tool for** deep or unbounded traversals and
  millisecond-latency graph serving (that's a dedicated graph database —
  though it can front Neptune); visualizing an entire warehouse at once
  (you explore query-sized subgraphs, and partial views are flagged
  `⚠ truncated`); or writing data — exploration is strictly read-only.
:::

## Installation

### As a pip package

```bash
pip install graphlagoon
```

### From source (development)

```bash
git clone https://github.com/graphlagoon/graphlagoon.git
cd graphlagoon
make install
```

## Quick Start

### Standalone

```bash
graphlagoon serve
# Open http://localhost:8000/graphlagoon/
```

### Embedded in FastAPI

```python
from fastapi import FastAPI
from graphlagoon import create_mountable_app

app = FastAPI()
app.mount("/graphlagoon", create_mountable_app(mount_prefix="/graphlagoon"))
```

> If you enable database persistence, the parent app must also delegate the
> mounted app's lifespan so migrations run on startup — see
> [Databricks Integration → Minimal Setup](/guide/integration#minimal-setup).

### Development mode

```bash
make dev
# Frontend: http://localhost:3000
# API:      http://localhost:8000
# Warehouse: http://localhost:8001
```

Use `make dev-stop` to stop all services.

### Sample data

`make dev` and `make dev-db` finish by seeding the running stack with
generated users, graphs, contexts, explorations and shares (30 / 5 / 60 / 200
by default), then the investigation seed, so there is something to click on
immediately. The seed prints which e-mails to log in as; `dev@graphlagoon.local`
is a local superuser and sees every case. The investigation seed writes the dev
org's case types (fraud ring, credit review, merchant review, chargeback
dispute, a Brazilian Pix scam example and more), their report templates and a
saved file mapping, then ~20 demo cases (file graphs, a flow trace, evidence,
tasks, decisions in every state, a case seen in another) and a few hundred
small chargeback disputes for the paged queue.

The local workflows start the API with the values of `api/.env.example`:
`dev@graphlagoon.local` as superuser, sharing allowed with `example.com`, and
agents on (`GRAPH_LAGOON_AGENTS_ENABLED=true`), so an agent token writes the
agent's suggestions in the seeded cases. When `api/.env` exists, it is the
configuration instead; `DEV_API_ENV=` (empty) starts the API with neither.

Last comes the **showcase**: a few hand-made items whose titles start with
**Demo ·** and say what each one is there to show, owned by
`dev@graphlagoon.local`. They all share one small graph (people, companies and
accounts with `city`, `branch` and `risk_tier`):

| Open | To try |
|---|---|
| Context **Demo · Default look & behaviors** (open it with no exploration) | The context's [default look](./style-presets.md#a-context-s-default-look) (colors, icons, names) and default behaviors (2D, search hides); **Edit** it for the *Default Look* section; **Look → Presets** has three presets, ★ makes one the default |
| Its exploration **Demo · Own style: risk palette** | An exploration's own style wins over the context default |
| **Demo · Show only Lisbon** | A saved [show only](./exploring-the-graph.md#show-only) by value; ✕ in the status bar shows everything |
| **Demo · Groups by city, Berlin shown alone** | The [Clusters panel](./clusters.md): groups as layers, click / Shift+click / eye, the legend over the canvas |
| **Demo · Import me into the context** | Edit the context → *Default Look → Import from…* this exploration, then *Import behaviors* |
| Context **Demo · Cluster programs & right-click actions** and its **Programs playground** | Context programs in *Group by* and *Programs…*; right-click → *Demo · Show only this branch / city / type*, a program bound to the clicked node, and one that asks for a missing value |
| Context **Demo · Stock look** | The same graph with nothing set, to compare |
| Case **Demo · Case canvas: context default look & Clusters** | A graph with no style of its own wears its context's default look on the case canvas; the **Clusters** button and the right-click actions of that context |

`make dev-seed-showcase` adds them to a running stack (a rerun that finds them
does nothing).

`SEED_DATA=0 make dev` starts empty. On a running stack, `make dev-seed`
reseeds users, contexts and explorations and `make dev-seed-investigations`
adds the cases (`SEED_ARGS=--reset` replaces them). With the in-memory API,
restarting it loses everything, so seed again after a restart.

Reseeding is also the repair. Contexts live in PostgreSQL (a Docker volume)
while their tables live in the Spark warehouse (a local directory), so the two
can be wiped independently — and a context whose table is gone fails every
query with `TABLE_OR_VIEW_NOT_FOUND`. `make dev-seed` rebuilds any seeded table
that went missing and leaves everything else alone. When the two have drifted
too far to reconcile, `make dev-reset` throws the environment away and seeds it
again from scratch.

## Your First Graph

### 1. Sign in

In development mode there is no password — you identify yourself with an
email address, which becomes the owner of everything you create (contexts,
explorations, presets). In production deployments the surrounding platform
provides the identity instead — see
[Databricks Integration → Authentication](/guide/integration).

![Login](/screenshots/getting-started-login.png)

### 2. Create a graph context

A **context** tells Graph Lagoon where your graph lives: which table holds
the edges, which holds the nodes, and which columns identify them. It is a
pointer, not a copy — no data is imported or transformed.

On the **Contexts** page, click **New context**. Choose the table with one row per relationship (**Edges**) and the
one with one row per entity (**Nodes**), and look at what comes out:

![Creating a context: the tables, how their columns were read, and five real edges](/screenshots/getting-started-new-context.png)

- **How the columns were read.** Each column is guessed from its name and from the data: the two ends of an edge
  should be found among the nodes. The page says how often they are, and offers a better column when it knows one.
  It reads the first 300 rows of each table, not all of it.
- **Is this your graph?** A few real edges. If one reads backwards, **Swap the direction**.
- **Name**, and **what this data is**. People see the description in the list, and AI agents use it to decide
  whether this data answers their question.

Everything else is set later, on the context's own page.

Both tables are picked in one panel, fed from your warehouse: browse
catalog → schema on the left and mark a row **Edges** or **Nodes**, or search
across every catalog when you already know the name. The panel shows the pair
you have chosen, with their shared `catalog.schema` written once, and warns if
the two end up in different schemas. Any table in the configured catalogs and schemas can take either role — a
table called `transacoes` is a perfectly good edge table, and names matching
`edge`/`node` are only highlighted as a suggestion. A table outside the
configured scope can be named directly with **Table not listed?**, as
`catalog.schema.table`. A part that is not just letters, digits and underscores
goes in backticks, as in Databricks SQL: `` `my-catalog`.graphs.edges ``.
Backticks are also fine on plain names (`` `main`.graphs.edges ``), and a
query may name the table with or without them.

Every other column becomes a property, available for filtering, labels and the detail panel.

![Contexts](/screenshots/index-contexts.png)

### Other table shapes and datasources

A messy warehouse is still a graph: an edge-only **triple store** (no node
table) and tables **without type columns** are both first-class — see
[Triple Stores & Typeless Tables](./triple-stores.md). And tables are not
the only backend: a context can also query [Amazon Neptune](./neptune.md)
(native openCypher) or any [REST connection](./rest-connections.md) your
deployment registers — **Where is the graph?** at the top of the page shows
whatever is enabled.

### The context's page

Click a context's name to open it.

![A context's page: what it is, what can be asked of it, and what needs attention](/screenshots/getting-started-context.png)

| Tab | What is there |
|---|---|
| **Overview** | What the data is, what can be asked, and what needs attention: a source that fails, a missing description |
| **Sources** | [APIs, topics, databases](./sources.md) and queries that answer beyond the graph, and the tables SQL may read |
| **What agents see** | The search an AI agent runs, and what it gets |
| **Settings** | How the tables are read, what [cases](./investigations.md) need, how the graph opens |

#### Settings

![Settings: how the tables are read, what cases use, and how the graph opens](/screenshots/getting-started-context-settings.png)

| Part | What you set |
|---|---|
| **How the tables are read** | The columns that hold each edge's two ends, the types and the ids. **Check schema** compares the columns kept here with the tables now |
| **For cases** | How to recognise the same person or thing in other contexts ([identity keys](./investigations.md#identity-keys)), and which edge properties are the amount and the time, to follow the money |
| **How it opens** | The [look](./style-presets.md) and the behaviors the graph starts with |

**Edit** opens that part only, and saves only what you changed:

![Editing the For cases part: an identity key, and the amount and time of an edge](/screenshots/getting-started-context-edit-cases.png)

Everyone who can read the context sees this page. Changing it needs write access. The tables themselves cannot be changed:
create another context for other tables.

### 3. Open it and explore

Click **Open** on the context card. Load data by running a query
(OpenCypher or SQL from the **Query** panel) or by expanding outward from
nodes you already see — right-click a node for its actions.

![Graph Visualization](/screenshots/index-graph.png)

The toolbar groups what you can do with a loaded graph:

| Panel | What it does |
|---|---|
| Filters | Show/hide nodes and edges by type or property values |
| Query | Run OpenCypher or SQL; results render as graph or table |
| Templates | Saved, parameterized queries — see [Query Templates](/guide/query-templates) |
| Style | Colors, sizes, icons; save the look as a preset — see [Style Presets](/guide/style-presets) |
| Labels | What text each node/edge shows, with a template language |
| Metrics | Degree and other per-node metrics, mappable to size/color |
| Clusters | Community detection and user-defined cluster programs |
| Behaviors | Per-context defaults, like auto-loading data on open; a context can also have a [default look](/guide/style-presets#a-context-s-default-look) |

### 4. Save what you found

An **exploration** captures the current state of your analysis so you
can come back to it or share it as a link (`?exploration=<id>`). Use
**Save** in the toolbar; find saved ones under **Explorations** or with
**Load**.

## Where next

- Connecting Databricks and configuring the warehouse:
  [Databricks Integration](/guide/integration)
- Deploying for your team: [Deploy as a Databricks App](/guide/databricks-apps)
- Graph sources beyond SQL tables:
  [Amazon Neptune](/guide/neptune),
  [REST Connections](/guide/rest-connections),
  [Precomputed Graphs](/guide/precomputed-graphs)
- Edge-only or typeless tables:
  [Triple Stores & Typeless Tables](/guide/triple-stores)
- Every environment variable: [Configuration](/guide/configuration)

## Prerequisites (for development)

- Node.js 18+
- Python 3.11+
- [uv](https://docs.astral.sh/uv/)
- Docker (optional, for PostgreSQL)
