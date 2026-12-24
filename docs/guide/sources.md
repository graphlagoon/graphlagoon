# Sources: APIs, Topics and Databases

::: tip TL;DR
A **source** is something a [context](./getting-started.md#_2-create-a-graph-context) can be asked beyond its
graph: an account's activity from an internal API, the last events of a Kafka topic, a risk score from another
database. A developer registers it on the server, a context's author adds it, and then people and
[AI agents](./agents-mcp.md#a-context-as-a-data-catalog) ask it.

- **Use it when** the answer lives outside the graph's tables and depends on one node or edge.
- **Not the tool for** a file one person has ([Bring your own data](./bring-your-own-data.md)), or a graph that
  lives entirely in a service ([REST connections](./rest-connections.md)).
- **Needs** the **Create graph contexts** permission and write access to the context to add or change one.
  Anyone who can read the context may ask it.
:::

## Who does what

| | Developer | Context author | Whoever reads the context |
|---|---|---|---|
| Does | Registers the source in Python | Adds it to a context, fixes or opens each parameter | Asks it |
| Why it is split | Addresses and credentials stay in the server's code, never in a form | A source is usable only in the contexts that add it | Nobody needs to know where the data comes from |

Nobody types a URL or a password in the app. That is on purpose: whoever could would be able to make the server
call any address.

## Add a source

Open a context (its name in **Contexts**), then **Sources → Add a source**.

![Adding a source: what is ready on the server, found by what it answers](/screenshots/sources-add.png)

1. **Say what you want to know.** The search looks at what each source answers, returns and reads from. Under
   *Or write one over a table* you can write a [query](./bring-your-own-data.md#writing-the-query) or a lookup by key
   yourself, or [ask an AI](./bring-your-own-data.md#import-yaml-or-ask-an-ai) to write it as YAML. If what you need is not there, **What to send them** writes the request for a developer.
2. **Set it up, and try it.** Write what it answers and when to ask, in the words people would use: agents search
   that text. For each parameter choose **Whoever asks** or **Nobody: always this value**. Fix whatever limits the
   data to this context (a region, a tenant).

![Setting a source up, with a real question asked beside it](/screenshots/sources-setup.png)

**Try it** asks a real question before anything is saved, with the same checks as saving. *Use one from this
graph* fills in a node, so you do not need to know an id. Under it is the call an agent would make.

## How a source is doing

![A context's sources: what each answers, where it reads and how it is doing](/screenshots/sources-list.png)

| You see | It means |
|---|---|
| **Answered 5 min ago** | Its last question was answered |
| **Data is late** | It answered, but its data is older than its developer promised |
| **Last question failed** | It may be the source or the question. Try it to see why |
| **Not asked yet** | Nobody has asked it in this context |
| **Not on this server** | It was added here, but the server no longer registers it. Its settings are kept |

The state comes from real questions only. Nothing polls a source, so *Answered 3 days ago* can also mean nobody
asked since. Only the kind of failure is kept, never its message, which was for whoever asked. A lookup or a query over a table
has no state: the warehouse answers it.

A superuser sees every registered source under **Admin → Sources**: who uses it, how it is doing, and names that
contexts still ask for but nobody registers any more.

![Admin, Sources: every registered source, the contexts that use one, and a name nobody registers any more](/screenshots/sources-admin.png)

## Agents and sources

Agents need no new setup: they use sources through four [MCP tools](./agents-mcp.md#which-tool-for-what).

| Tool | What it does with sources |
|---|---|
| `list_contexts(q)` | Finds a source by what it answers, across every context the person can read, and returns the call that asks it |
| `query_source` | Asks it. Returns rows, units, and whether the data is late |
| `describe_context` | Lists all the sources of one context, with parameters and state |
| `list_entity_actions` | On a case, offers the ones that answer about the entity in hand |

[From a question to an answer](./agents-mcp.md#from-a-question-to-an-answer) shows a whole exchange.

### Would an agent find it?

**What agents see** runs the search agents use over this context, and shows the exact answer they get.

![Searching a context as an agent would, and the answer it gets](/screenshots/sources-agents.png)

The search matches words, in any order, ignoring accents and capitals. It does not know synonyms: if people say
"risk" and your source returns `kyc_tier`, write "risk" in its description.

## Register an API

A table provider answers with rows about one item. The full contract is in
[Python API → Table providers](./python-api.md#table-providers).

```python
from graphlagoon import ColumnSpec, Origin, ParamSpec, TableProvider, TableProviderResult, create_mountable_app

async def monthly_activity(request):
    rows = await ledger.monthly(request.params["account"], request.params["months"], limit=request.row_limit)
    return TableProviderResult(columns=["month", "amount"], rows=[[r.month, r.amount] for r in rows])

app = create_mountable_app(table_providers=[TableProvider(
    name="monthly-activity",
    run=monthly_activity,
    label="Monthly activity",
    description="Transactions and amount per month of one account. Ask it to see if an account changed its pace.",
    params=[ParamSpec("account", required=True, description="Account id"),
            ParamSpec("months", type="int", default=6, min=1, max=24)],
    columns=("month", ColumnSpec("amount", type="float", description="Total moved", unit="BRL")),
    about="account",                           # the parameter that takes the node's id
    origin=Origin("api", "Ledger API"),        # shown to people and agents: a name, never a URL
)])
```

| Field | What it gives |
|---|---|
| `about` | The parameter that takes the item's id. With it, an agent on a case is offered the source for any entity, with no [right-click action](./context-menu-actions.md#table-provider) written for it, and may pass just the id |
| `origin` | Where it reads from: `api`, `topic`, `database` or `computed`, and a name. A label with a URL is refused when the app starts |
| `origin.max_age_minutes` | How old the data may be before it is shown as late |
| `TableProviderResult.data_until` | Until when the data goes, when it is not live. Shown with the rows, and given to agents |

All four are optional: a provider written before them works as it did.

## Bring in a Kafka topic {#a-kafka-topic}

Graph Lagoon has no Kafka consumer, and does not need one. A topic is a stream: it cannot be asked "what is there
about account 4471" without reading its messages. So **a job copies the topic to a table, and the source reads the
table**.

| You need | Do this |
|---|---|
| History, or totals per account | A job writes the topic to a table; a source reads the table |
| Only the last few events of one key | The same. Reading the topic from the source works only if it is partitioned by that key, and the answer is never a total: older events may exist |
| An event that should start work | A job of yours opens a case with the [REST API](./rest-api.md) or an agent token. That is not a source |

A starting point (not shipped, not tested here: adapt names, credentials and schedule). The job, with Spark
Structured Streaming on Databricks:

```python
(spark.readStream.format("kafka")
    .option("kafka.bootstrap.servers", BROKERS).option("subscribe", "card.declines.v1").load()
    .selectExpr("CAST(key AS STRING) AS party", "timestamp AS event_at",
                "from_json(CAST(value AS STRING), 'amount DOUBLE, reason STRING') AS v")
    .select("party", "event_at", "v.amount", "v.reason")
    .writeStream.option("checkpointLocation", CHECKPOINT)
    .trigger(processingTime="5 minutes").toTable("main.pay.card_declines"))
```

The source:

```python
async def card_declines(request):
    rows = await fetch(                                    # your async read of the table, values bound
        "SELECT event_at, amount, reason FROM main.pay.card_declines "
        "WHERE party = :party ORDER BY event_at DESC LIMIT :n",
        party=request.params["party"], n=request.row_limit)
    return TableProviderResult(columns=["at", "amount", "reason"], rows=rows,
                               data_until=await last_load("main.pay.card_declines"))

TableProvider(
    name="card-declines", run=card_declines, about="party",
    description="The last declined card payments of one party, with the reason. Ask it when a party has many failed payments.",
    params=[ParamSpec("party", required=True, description="Id of the party")],
    origin=Origin("topic", "topic card.declines.v1, through a table", max_age_minutes=60),
)
```

Use the time of the job's **last load** for `data_until`, not the last event of that party: a party with no recent
event is not late data. If the table is in the warehouse and the question is simple, you may not need code at all:
a [lookup or a query](./bring-your-own-data.md#enrich-from-databricks-tables) over it does the same.

## When something is wrong

| You see | Do |
|---|---|
| **Not found** in *What agents see* | Write in the description the words people would use |
| *It took too long to answer* | The provider passed its `timeout_seconds`. Ask for less (fewer days), or tell its developer |
| *needs a value* | A parameter set to **Nobody** has no value here. Give one, or let whoever asks set it |
| **Not on this server** | A developer removed or renamed it. **Admin → Sources** lists every context that still uses it |
| `TABLE_PROVIDER_NOT_ALLOWED`, `ENRICHMENT_PROVIDER_NOT_ALLOWED` | Its developer restricts it to other contexts |

## Limits

- The state is written at most once a minute per source and server process while it does not change, so *Answered* can
  be a minute old.
- `data_until` exists for sources that answer with a table. One that adds values to nodes does not say it.
- The search compares words. It does not understand synonyms or other languages.
