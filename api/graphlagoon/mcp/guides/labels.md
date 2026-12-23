# Label templates

Label templates decide the text drawn on each node and edge and the hover
tooltips. They live in a look's `textFormat`:

- **An exploration**: the `look` argument of `create_exploration` /
  `edit_exploration` (only the keys you give change; a key given as null goes
  back to its default).
- **A context's default look** (applied when the context opens with no
  exploration, and on a case canvas whose item has no look):
  `default_behaviors.look` in `apply_config(kind="context")` — author-scoped
  tokens only, on a context the person owns and nobody else sees.

`textFormat` is `{"defaults": {"nodeTemplate", "edgeTemplate",
"nodeTooltipTemplate", "edgeTooltipTemplate"}, "rules": [...]}`. In a look, give
each rule an `id` and `"scope": "context"` (see the `look` guide for the
whole shape).

Read the context first: `describe_context` gives its node and relationship
types, properties, query templates, sources and enrichments. Use only names it
lists. Check a document with `validate_config` before `apply_config`.

## Where a template goes

There are three places a template can live:

1. **Default templates** — one for nodes, one for edges. Used for anything not
   covered by a rule. Out of the box they are `{node_id|truncate:10:...}` for
   nodes and `{relationship_type}` for edges.
2. **Tooltip templates** — one for nodes, one for edges, used for the text that
   appears when hovering. A tooltip resolves in this order: a matching rule
   whose `surface` includes tooltips, then this template, then (when both are
   empty) whatever the label shows. Tooltips are drawn as HTML rather than with
   the canvas font, so unlike labels they may use accents, emoji and arrows,
   and they can be several lines long.
3. **Rules** — a rule overrides the default template of its `surface` for
   specific types. Give a rule `surface: 'tooltip'` for a per-type tooltip
   (`{if:...}` is still there for per-VALUE conditions). A rule has:

   - `name` — human-readable, e.g. "Person labels". Together with `target` it
     identifies the rule: importing a rule whose name and target match one
     that already exists **replaces** that one.
   - `target` — `"node"` or `"edge"`.
   - `types` — which node/edge types it applies to (an EMPTY list = all types
     of that target). One rule may list several types that share a template.
   - `template` — the template string.
   - `priority` — a number, 0-100; higher wins.
   - `surface` — optional: `"label"` (default), `"tooltip"` or `"both"`.
   - `enabled` — optional, default `true`.

Rule selection: among enabled rules with the same `target` whose `types` list is
empty or contains the item's type, the highest `priority` wins; on a tie, a rule
with explicit `types` beats one with an empty `types` list. If no rule matches,
the default template is used.

## Template syntax

### Placeholders

Nodes:
- `{node_id}` — node identifier (the context's configured ID column)
- `{node_type}` — node type / label

Edges:
- `{edge_id}` — edge identifier
- `{relationship_type}` — edge relationship type
- `{src}` — source node id
- `{dst}` — destination node id

Any raw table column, on nodes or edges:
- `{prop:<column>}` — e.g. `{prop:name}`, `{prop:email}`

Important: `prop:` reads the **raw table column first**. So if the table has its
own column literally named `node_id` while the configured ID column is something
else (e.g. `id_hash`), then `{node_id}` shows the configured id and
`{prop:node_id}` shows the literal column. When a `prop:` column does not exist,
it falls back to the built-in of the same name; if nothing resolves, the label
shows `[<column>]` as a visible placeholder (so a typo in a column name is easy to
spot). Missing values never raise an error.

Session-computed metrics (from the tool's Metrics panel — see "This graph's
metrics" below):
- `{metric:<name>}` — e.g. `{metric:PageRank}`. Resolved from metrics computed
  in the current session, never from a table column. An uncomputed metric
  renders `[metric:<name>]` (suppress with `|default:`). Modifiers chain as
  usual: `{metric:PageRank|number}`. Metrics only exist while computed in the
  session — prefer a property when an equivalent column exists.

Anything outside `{...}` is literal text: `[{node_type}] {prop:name}` works.

Line break:
- `{br}` — splits the label into multiple lines, e.g. `{prop:name}{br}{prop:score|number}`
  renders the name with the score on a second line under it. Use at most 2-3
  lines; every line still counts toward the label's screen footprint, so
  multi-line labels get hidden more often by the overlap filter.

### Modifiers (pipe syntax)

Append `|modifier` inside the braces. Arguments are colon-separated.
Modifiers **chain left-to-right**: `{prop:url|split:/:2|upper}` first splits,
then uppercases the kept part.

**Text:**
- `{prop:name|upper}` — Convert to uppercase
- `{prop:name|lower}` — Convert to lowercase
- `{prop:name|capitalize}` — Capitalize first letter
- `{prop:name|truncate:20:...}` — Truncate with ellipsis

**Numbers:**
- `{prop:count|number}` — Format as number
- `{prop:amount|currency:USD}` — Format as currency
- `{prop:rate|percent}` — Format as percentage

**Extraction:**
- `{node_id|split:_:0}` — Split by delimiter and keep one part (negative index counts from the end)
- `{prop:code|slice:0:5}` — Substring by position (JS slice semantics, negatives from the end)
- `{prop:name|trim}` — Remove surrounding whitespace
- `{prop:nickname|default:anonymous}` — Fallback text when the value is empty (also suppresses the [prop] placeholder)

**Regex (advanced):**
- `{prop:email|match:/@(.+)$/:1}` — Extract via regex capture group (no match → empty, chain |default: after it)
- `{node_id|replace:/_ROOT/:}` — Regex replace, all occurrences (empty replacement removes the match)

Notes on arguments:
- A backslash escapes the next character in an argument: `split:\::1` splits
  on a literal colon, `\|` is a literal pipe.
- `split` and `slice` accept **negative indexes** (count from the end):
  `{prop:path|split:/:-1}` keeps the last path segment.
- `default` replaces empty results, including a `match` that found nothing
  and a `prop:` column that is missing (it suppresses the `[column]`
  placeholder): `{prop:nickname|default:anonymous}`.

Regex rules (for `match`, `replace` and the `matches` condition):
- Patterns are slash-delimited: `match:/@(.+)$/:1` (the `:1` is the capture
  group; omit for the whole match). Write `\/` for a literal slash.
- The only allowed flag is `i` (case-insensitive):
  `matches:/^br/i`.
- Patterns are capped at 200 characters.
- Quantifier braces like `{2}` work as long as they are balanced; escape a
  lone literal brace as `\{` or `\}`.
- `replace` replaces **all** occurrences; an empty replacement deletes the
  match: `{node_id|replace:/_SUFFIX$/:}`.
- An invalid pattern renders the value unchanged (and the panel flags it).

### Dates

`{date:prop:<column>|<format>}` — the format defaults to `YYYY-MM-DD`.
Pattern tokens: `YYYY`, `YY`, `MM`, `M`, `DD`, `D`, `HH`, `H`, `mm`, `m`, `ss`, `s`.

- `{date:prop:created|DD/MM/YYYY}` → 25/01/2024
- `{date:prop:created|DD/MM HH:mm}` → 25/01 14:30
- `{date:prop:updated|MM/YYYY}` → 01/2024

Values may be ISO strings or unix timestamps (seconds or milliseconds).

### Conditionals

`{if:<condition>|<trueValue>|<falseValue>}` — the false branch may be omitted
(renders empty). Conditions read a property with the `prop:` prefix, or a
session-computed metric with the `metric:` prefix
(`{if:metric:PageRank>0.5|hub|leaf}` — an uncomputed metric always takes the
false branch).

Comparison operators are written **inline, with no spaces or separators**, right
after the property name: `==`, `!=`, `>`, `<`, `>=`, `<=`, `contains`,
`startsWith`, `endsWith`.

- `{if:prop:active==true|Active|Inactive}`
- `{if:prop:score>80|High|Low}`
- `{if:prop:role==admin|Admin|User}`
- `{if:prop:namecontainsjohn|Match|No match}` — parsed as property `name`,
  operator `contains`, value `john`. The string operators also accept a pipe
  form: `{if:prop:name|contains:john|Match|No match}` is equivalent.

Date and regex operators use the pipe form:
- `{if:prop:created|daysAgo:<7|Recent|Old}` (also `>`, `<=`, `>=`)
- `{if:prop:created|dateAfter:2024-01-01|New|Legacy}`
- `{if:prop:created|dateBefore:2023-12-31|Archive|Current}`
- `{if:prop:created|dateBetween:2024-01-01:2024-12-31|In range|Out}`
- `{if:prop:code|matches:/^BR/|Brasil|Outro}` — regex test (same regex rules
  as above; add `i` after the closing slash for case-insensitive)

Branch values may themselves contain placeholders:
`{if:prop:verified==true|{prop:name}|anonymous}`.

### Constraints

- Braces must be balanced; every `{` needs its `}`.
- Unknown modifiers are ignored (the raw value is rendered).
- Labels are drawn in a **3D canvas** — keep them SHORT. Roughly 20-30 characters
  reads well; use `truncate` for anything that can be long (names, descriptions,
  URLs). Prefer `{br}` over stacking many fields into one long line, and keep it
  to 2-3 lines.
- The label font covers ASCII and Latin-1 (accented letters such as "José",
  "Conceição", and º ª · ×), plus – — …, curly quotes and € (no arrows: write -> ).
  Other characters — emoji, other scripts — are drawn as `?`. Use a word like
  `NEW` instead of an emoji badge.
