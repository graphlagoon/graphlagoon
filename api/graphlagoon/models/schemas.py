import re
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from graphlagoon.utils.sharing import GROUP_SHARE_PREFIX, group_share_value, parse_group_share
from typing import Annotated, Optional, Any, Literal, TypeAlias, Union
from uuid import UUID
from datetime import datetime


# NetworkX graph models
GraphModel = Literal[
    "erdos_renyi",
    "barabasi_albert",
    "watts_strogatz",
    "complete",
    "cycle",
    "star",
    "random_tree",
]

# Which backend a graph context is queried through.
#
# "sql_warehouse" is a graph stored as an edge table + a node table, queried by
# transpiling Cypher to Spark SQL. "neptune" is Amazon Neptune's openCypher
# endpoint — a native graph database, so it defines no tables at all. "rest" is
# a dev-registered named connection to an external graph-serving API: the only
# type with multiple instances, selected by datasource_name.
# "file" is a graph generated on the server from a case file (investigations
# F2.5); only POST /api/investigations/{id}/files/{fid}/context creates one.
DatasourceType = Literal["sql_warehouse", "neptune", "rest", "file"]

# Contexts created before datasources were pluggable are all warehouse contexts,
# so this default is what keeps every existing context working untouched.
DEFAULT_DATASOURCE_TYPE: DatasourceType = "sql_warehouse"

# Data types for extra columns
ColumnDataType = Literal["string", "int", "float", "boolean", "date", "timestamp"]

# Generator types for random data
GeneratorType = Literal[
    "uuid",
    "sequence",
    "random_int",
    "random_float",
    "random_choice",
    "random_string",
    "random_date",
    "random_bool",
    "faker_name",
    "faker_email",
    "faker_address",
    "faker_company",
    "constant",
    "random_json_object",
    "random_json_array",
]


class ExtraColumnDefinition(BaseModel):
    """Definition for an extra column to generate."""

    name: str
    data_type: ColumnDataType = "string"
    generator: GeneratorType = "random_string"
    choices: list[str] = Field(default_factory=list)
    min_value: float = 0
    max_value: float = 100
    string_length: int = 10
    constant_value: Optional[Any] = None
    nullable: bool = False
    null_probability: float = 0.1
    # JSON generator options
    json_max_depth: int = 2
    json_max_keys: int = 5
    json_array_min_items: int = 3
    json_array_max_items: int = 6


class ColumnConfig(BaseModel):
    """Configuration for column names in generated tables."""

    node_id_col: str = "node_id"
    node_type_col: str = "node_type"
    edge_id_col: str = "edge_id"
    src_col: str = "src"
    dst_col: str = "dst"
    relationship_type_col: str = "relationship_type"


# Graph data models (from sql-warehouse)
class Node(BaseModel):
    node_id: str
    node_type: str
    properties: Optional[dict] = None


class Edge(BaseModel):
    edge_id: str
    src: str
    dst: str
    relationship_type: str
    properties: Optional[dict] = None


class QueryMetadata(BaseModel):
    """Timing metadata for query execution stages (all values in milliseconds)."""

    edge_query_ms: Optional[float] = None
    edge_processing_ms: Optional[float] = None
    node_query_ms: Optional[float] = None
    node_processing_ms: Optional[float] = None
    transpilation_ms: Optional[float] = None
    total_ms: Optional[float] = None
    # Chunk-download breakdown (EXTERNAL_LINKS path only; None for INLINE).
    # chunk_download_ms is a subset of edge_query_ms + node_query_ms — it isolates
    # how much of the query time was spent downloading result chunks from storage.
    chunk_download_ms: Optional[float] = None
    chunk_count: Optional[int] = None
    # Result sizes, for correlating timings with graph scale.
    node_count: Optional[int] = None
    edge_count: Optional[int] = None


class GraphResponse(BaseModel):
    nodes: list[Node]
    edges: list[Edge]
    truncated: bool = False
    total_count: Optional[int] = None
    metadata: Optional[QueryMetadata] = None
    properties_deferred: bool = Field(
        default=False,
        description=(
            "True when nodes were returned without their properties "
            "(nodes_mode='types'). Tells the client to schedule background "
            "enrichment via /nodes/batch; false keeps the historical contract."
        ),
    )


# ---------------------------------------------------------------------------
# Precomputed graphs — named, per-context graphs resolved by a provider
# ---------------------------------------------------------------------------


class PrecomputedGraphData(BaseModel):
    """The graph a precomputed entry replays.

    Deliberately the *API* node/edge shape rather than the snapshot shape, so a
    precomputed graph feeds the frontend store without a field-by-field remap.
    It is GraphResponse minus `metadata`, which is query timing and meaningless
    once replayed.

    No node positions: a precomputed graph is data, and layout runs fresh on
    load. Positions with their surrounding visual state are what explorations
    and their snapshots are for.
    """

    nodes: list[Node]
    edges: list[Edge]
    truncated: bool = False
    total_count: Optional[int] = None
    properties_deferred: bool = Field(
        default=False,
        description=(
            "Always false for a precomputed graph — writes are refused while "
            "node properties are still being enriched, so an entry is never "
            "half-filled."
        ),
    )


class PrecomputedGraphSource(BaseModel):
    """Where a precomputed graph came from.

    Both fields are optional, and a `source` omitted entirely is valid: a graph
    assembled by a batch job from Delta tables, or built by hand, never had a
    query to record. `kind="manual"` is how such an entry says so, which is not
    the same as a query-derived entry whose query was lost.

    `datasource_type`/`datasource_name` used to live here and were removed: an
    entry is already scoped to a context, the context knows its own datasource,
    and nothing ever read the copies back. Worse, repointing a context at another
    datasource would have left them silently lying.
    """

    kind: Literal["cypher", "sql", "subgraph", "manual"] = "manual"
    query: Optional[str] = None


class PrecomputedGraphWriteRequest(BaseModel):
    """Body of PUT /api/graph-contexts/{id}/precomputed-graphs/{name}."""

    graph: PrecomputedGraphData
    source: PrecomputedGraphSource = Field(default_factory=PrecomputedGraphSource)


class PrecomputedGraphPayload(BaseModel):
    """The envelope that is stored, or that a provider returns.

    `provider` and `params` record *who* produced this graph and *with what*,
    which is the difference between the old cache — where a name was the whole
    identity — and a resolved resource that may have been computed on demand
    from URL arguments.
    """

    payload_version: int = 1
    name: str
    context_id: str
    provider: str = ""
    params: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    created_by: str
    node_count: int = 0
    edge_count: int = 0
    properties_complete: bool = True
    source: PrecomputedGraphSource = Field(default_factory=PrecomputedGraphSource)
    graph: PrecomputedGraphData


class PrecomputedGraphEntry(BaseModel):
    """What a write reports back about the entry it just stored.

    There is no listing endpoint to return these in bulk — entries are addressed
    by name, and enumerating them is the one operation that does not survive
    scale. Richer metadata lives inside the payload itself.
    """

    name: str
    size_bytes: int
    modified_at: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Style presets — named style + label + layout settings, applied by URL
# ---------------------------------------------------------------------------


class StylePresetSettings(BaseModel):
    """The presentation subset of an exploration's state.

    Every field here already exists in `ExplorationState` and is produced and
    consumed by the same frontend code, so a preset and an exploration can never
    describe the same thing two different ways.

    Deliberately excluded: nodes, edges, filters, viewport, the query and its
    transpile options, clusters, communities and similarity — a preset never
    carries which data is loaded, otherwise applying one would silently hide
    nodes and the graph would look like it came back incomplete. Also excluded:
    context-menu actions, which persist per-context on
    graph_contexts.context_menu_actions, never per-preset.

    The server does not interpret any of it. Shapes are owned by the frontend
    (`buildStylePreset`/`applyStylePreset` in stores/graph.ts) and validated
    there; typing them here would mean two definitions drifting apart.
    """

    model_config = ConfigDict(extra="allow")

    # Style
    aesthetics: Optional[dict[str, Any]] = None
    nodeTypeColors: Optional[dict[str, str]] = None
    edgeTypeColors: Optional[dict[str, str]] = None
    nodeTypeIcons: Optional[dict[str, str]] = None
    edgeTypeIcons: Optional[dict[str, str]] = None
    nodePropertyIconConfigs: Optional[dict[str, Any]] = None
    # Labels
    textFormat: Optional[dict[str, Any]] = None
    # Layout
    layout_algorithm: Optional[str] = None
    layout_mode_config: Optional[dict[str, Any]] = None
    force3d_settings: Optional[dict[str, Any]] = None
    # Metric-driven visual mapping (node size / edge width by metric)
    visual_mapping: Optional[dict[str, Any]] = None
    # Display — {nodeProperties: [...] | null, edgeProperties: [...] | null};
    # null = show all properties
    property_visibility: Optional[dict[str, Any]] = None
    # Behaviors — full snapshot; absent = pre-feature preset (frontend leaves
    # current behaviors untouched on apply)
    behaviors: Optional[dict[str, Any]] = None


class GraphLook(StylePresetSettings):
    """A graph item's look in a case (``ItemState.look``, frozen content ``style``): the
    style-preset block plus the node the canvas opens on (an id local to the item)."""

    focus_node_id: Optional[str] = Field(default=None, max_length=2000)


class StylePresetWriteRequest(BaseModel):
    """Body of PUT /api/graph-contexts/{id}/style-presets/{name}."""

    settings: StylePresetSettings
    description: Optional[str] = Field(default=None, max_length=280)


class StylePreset(BaseModel):
    """What gets written to the volume, and what a read returns."""

    preset_version: int = 1
    name: str
    context_id: str
    created_at: datetime
    created_by: str
    updated_at: Optional[datetime] = None
    description: Optional[str] = None
    settings: StylePresetSettings


class StylePresetEntry(BaseModel):
    """One row of the preset listing.

    Only what a directory listing reports — no `created_by`, because ownership
    lives inside each file and reading every one of them to build a list would
    be a request per preset. Delete checks ownership server-side instead.
    """

    name: str
    size_bytes: int
    modified_at: Optional[datetime] = None


class StylePresetListResponse(BaseModel):
    presets: list[StylePresetEntry]


class DatasetsResponse(BaseModel):
    """Tables the warehouse offers for building a graph context.

    `tables` is every table in the configured catalog/schema pairs. Which of
    them is the edge table and which is the node table is the user's call, made
    in the picker — the two lists below only carry the name-based guess
    (`*edge*` / `*node*`) so existing callers keep working; nothing should
    *restrict* a choice to them.
    """

    edge_tables: list[str]
    node_tables: list[str]
    tables: list[str] = []


# Structural column configuration for edge and node tables
class EdgeStructure(BaseModel):
    """Structural column mapping for edge table."""

    edge_id_col: str = "edge_id"
    src_col: str = "src"
    dst_col: str = "dst"
    relationship_type_col: str = "relationship_type"


class NodeStructure(BaseModel):
    """Structural column mapping for node table."""

    node_id_col: str = "node_id"
    node_type_col: str = "node_type"


class PropertyColumn(BaseModel):
    """Definition of a property column (non-structural metadata)."""

    name: str  # column name in the table
    data_type: str  # string, int, float, boolean, date, timestamp
    display_name: Optional[str] = None  # friendly name for UI
    description: Optional[str] = None  # optional description


# Backwards compatibility aliases
EdgeColumnConfig = EdgeStructure
NodeColumnConfig = NodeStructure


# Custom (writer-authored) metrics
MetricTarget = Literal["node", "edge"]
MetricValueType = Literal["number", "string", "boolean"]

METRIC_DEFINITION_MAX_CODE = 20_000
METRIC_DEFINITION_MAX_NAME = 80
METRIC_DEFINITION_MAX_DESCRIPTION = 500


class MetricDefinition(BaseModel):
    """A writer-authored JavaScript metric evaluated per node/edge.

    The code runs only in the frontend, inside a sandboxed Web Worker with a
    hard timeout. The server never executes it — it stores the definition and
    validates its shape. Definitions are returned only to users with write
    access on the context (see routers.graph_contexts.context_to_response), so
    read-only users never receive, let alone run, another user's code.
    """

    id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")
    name: str = Field(min_length=1, max_length=METRIC_DEFINITION_MAX_NAME)
    target: MetricTarget
    value_type: MetricValueType = "number"
    # Body of `function(item, ctx) { ... }`.
    code: str = Field(min_length=1, max_length=METRIC_DEFINITION_MAX_CODE)
    description: Optional[str] = Field(
        default=None, max_length=METRIC_DEFINITION_MAX_DESCRIPTION
    )
    # Evaluate automatically whenever the graph loads (in every writer's
    # browser). Off by default: nothing runs without someone asking. Subject
    # to the server-wide custom_metrics_auto_run_enabled flag.
    auto_run: StrictBool = False
    # Written or changed by an AI agent: never runs until a person turns it on.
    pending_review: StrictBool = False
    # Show the metric as a Data Table column (context-level, like the
    # definition itself). Algorithm metrics keep their session-only toggle.
    show_in_table: StrictBool = False

    @model_validator(mode="after")
    def _strip_name(self) -> "MetricDefinition":
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("name must not be blank")
        return self


def _validate_unique_metric_definitions(
    definitions: list[MetricDefinition],
) -> list[MetricDefinition]:
    """Ids must be unique (they key the metric); names must be unique
    case-insensitively (label templates resolve metrics by name)."""
    seen_ids: set[str] = set()
    seen_names: set[str] = set()
    for d in definitions:
        if d.id in seen_ids:
            raise ValueError(f"duplicate metric definition id: {d.id}")
        key = d.name.casefold()
        if key in seen_names:
            raise ValueError(f"duplicate metric definition name: {d.name}")
        seen_ids.add(d.id)
        seen_names.add(key)
    return definitions


# Identity keys (investigations, 03 §2.1): how a node of this context maps to a
# real-world entity, so explorations of different contexts unify on it.
class PropRef(BaseModel):
    kind: Literal["prop"] = "prop"
    name: str = Field(min_length=1, max_length=200)


IdentityNormalize = Literal[
    "digits", "account", "phone", "email", "device_id", "ip", "card", "terminal_id", "address", "regex", "lower", "none",
]


class IdentityKey(BaseModel):
    node_type: str = Field(min_length=1, max_length=200)
    entity: str = Field(min_length=1, max_length=100)
    source: Union[Literal["node_id"], PropRef] = "node_id"
    normalize: IdentityNormalize = "none"
    # regex only: group 1 (else the whole match), lowercased
    pattern: Optional[str] = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _strip(self) -> "IdentityKey":
        from graphlagoon.utils.safe_regex import unsafe_reason

        self.node_type = self.node_type.strip()
        self.entity = self.entity.strip()
        if not self.node_type or not self.entity:
            raise ValueError("node_type and entity must not be blank")
        if self.normalize == "regex" and self.pattern and (why := unsafe_reason(self.pattern)):
            raise ValueError(f"pattern: {why}")
        return self


def _validate_identity_keys(keys: list[IdentityKey]) -> list[IdentityKey]:
    """One key per node type: a node resolves to a single entity key."""
    seen: set[str] = set()
    for k in keys:
        if k.node_type in seen:
            raise ValueError(f"duplicate identity key for node type: {k.node_type}")
        seen.add(k.node_type)
    return keys


# Enrichment tables (investigations F2.1, 03 §2.1): side tables looked up by a
# node's key and shown in the inspector; only ``columns`` ever leave the warehouse.
class PromoteSpec(BaseModel):
    node_type: str = Field(min_length=1, max_length=100)
    id_column: str = Field(min_length=1, max_length=200)
    edge_type: str = Field(min_length=1, max_length=100)


# Enrichment queries: an author's SQL over the loaded graph (virtual tables
# ``graph_edges`` / ``graph_nodes``) and the context's authorized tables; it returns
# ``edge_id`` (target edges) or ``node_id`` (target nodes) plus the columns that become
# properties of those edges or nodes.
ENRICHMENT_VIRTUAL_TABLES = ("graph_edges", "graph_nodes")


class EnrichmentQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sql: str = Field(min_length=1, max_length=20_000)
    target: Literal["edges", "nodes"] = "edges"
    run: Literal["auto", "manual"] = "manual"
    overwrite: bool = False
    node_props: bool = False

    @model_validator(mode="after")
    def _read_only(self) -> "EnrichmentQuery":
        import sqlglot
        from sqlglot import exp

        from graphlagoon.services.sql_validation import validate_sql_query

        ok, message = validate_sql_query(self.sql)
        if not ok:
            raise ValueError(f"query: {message}")
        statement = sqlglot.parse_one(self.sql, dialect="spark")
        shadowed = {
            (c.alias_or_name or "").lower() for c in statement.find_all(exp.CTE)
        } & set(ENRICHMENT_VIRTUAL_TABLES)
        if shadowed:
            raise ValueError(
                f"query: {', '.join(sorted(shadowed))} is reserved for the loaded graph"
            )
        return self


class EnrichmentProviderRef(BaseModel):
    """An enrichment computed by a provider the deployer registered in Python
    (``services/enrichment_providers.py``); same run settings as a query."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,49}$")
    target: Literal["edges", "nodes"] = "edges"
    run: Literal["auto", "manual"] = "manual"
    overwrite: bool = False
    node_props: bool = False
    # Edge properties reach the provider only when asked for, like node ones.
    edge_props: bool = False
    # Values for the parameters the provider declares; checked against its
    # declaration on save and on run, not here (see ``provider`` below).
    params: dict[str, Union[bool, int, float, str]] = Field(default_factory=dict, max_length=32)
    # The parameters whoever runs it may change. Empty: none.
    runtime_params: list[str] = Field(default_factory=list, max_length=32)


class TableProviderRef(BaseModel):
    """A table source of the context: a table provider the deployer registered in
    Python (``services/table_providers.py``), declared here under the entry's
    ``name``. Right-click actions and agents use it by that name, never by the
    provider's own."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,49}$")
    # The context's values for the parameters the provider declares.
    params: dict[str, Union[bool, int, float, str]] = Field(default_factory=dict, max_length=32)
    # The parameters whoever uses the source may set (an action's binding or fixed
    # value, a person in the table window, an agent). Empty: none.
    runtime_params: list[str] = Field(default_factory=list, max_length=32)


class EnrichmentTable(BaseModel):
    """One entry of what a context may read beyond its graph: an authorized table,
    optionally with a node-key lookup (``key_column`` set) and/or an enrichment
    ``query``; or, with no table, an enrichment by a registered ``provider``; or a
    table source (``table_provider``): rows about one item from registered code."""

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,40}$")
    label: str = Field(min_length=1, max_length=100)
    # What it adds and when to use it: shown to people, and what an agent reads
    # (``describe_context``) to decide whether to run it.
    description: Optional[str] = Field(default=None, max_length=1000)
    table: Optional[str] = Field(default=None, min_length=1, max_length=400)
    key_column: Optional[str] = Field(default=None, min_length=1, max_length=200)
    match_node_types: list[str] = Field(default_factory=list, max_length=50)
    match_source: Union[Literal["node_id"], PropRef] = "node_id"
    cardinality: Literal["one", "many"] = "one"
    columns: list[str] = Field(default_factory=list, max_length=50)
    promote: Optional[PromoteSpec] = None
    query: Optional[EnrichmentQuery] = None
    # Whether the provider is registered is checked on save and on run, not here:
    # responses validate this model too, and one removed later must not break reads.
    provider: Optional[EnrichmentProviderRef] = None
    table_provider: Optional[TableProviderRef] = None

    @property
    def has_lookup(self) -> bool:
        return self.key_column is not None

    @model_validator(mode="after")
    def _identifiers(self) -> "EnrichmentTable":
        from graphlagoon.services.sql_identifiers import (
            qualified_from_dotted,
            validate_identifier_part,
        )

        if self.provider is not None and self.table_provider is not None:
            raise ValueError("an entry is an enrichment provider or a table source, not both")
        if self.provider is not None or self.table_provider is not None:
            if self.table or self.query or self.key_column or self.match_node_types \
                    or self.columns or self.promote:
                raise ValueError("a provider entry has no table, query or lookup")
            return self
        if not self.table:
            raise ValueError("an enrichment entry needs a table or a provider")
        qualified_from_dotted(self.table)
        if self.table.split(".")[-1].strip("`").lower() in ENRICHMENT_VIRTUAL_TABLES:
            raise ValueError(f"{self.table} uses a reserved name")
        if self.key_column is None:
            if self.match_node_types or self.columns or self.promote:
                raise ValueError(
                    "node types, columns and promote need a key column (the lookup)"
                )
            return self
        if not self.match_node_types or not self.columns:
            raise ValueError("a lookup needs node types and at least one column")
        for column in [self.key_column, *self.columns]:
            validate_identifier_part(column)
        if self.promote and self.promote.id_column not in self.columns:
            raise ValueError("promote.id_column must be one of the columns")
        return self


def _validate_enrichment_tables(tables: list[EnrichmentTable]) -> None:
    names = [t.name for t in tables]
    if len(names) != len(set(names)):
        raise ValueError("enrichment table names must be unique in a context")


# Edge semantics (investigations F3.1, 03 §2.1): which edge properties carry the
# amount and the time, so traces, sums and widths read them the same way.
class EdgeSemantics(BaseModel):
    amount_prop: Optional[str] = Field(default=None, max_length=200)
    amount_unit: Literal["units", "cents"] = "units"
    time_prop: Optional[str] = Field(default=None, max_length=200)
    currency: Optional[str] = Field(default=None, pattern=r"^[A-Z]{3}$")
    # Generic relations (05 §4b): a weight stands in for the amount, a timestamp for the time.
    weight_prop: Optional[str] = Field(default=None, max_length=200)
    timestamp_prop: Optional[str] = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _blank_is_none(self) -> "EdgeSemantics":
        self.amount_prop = (self.amount_prop or "").strip() or None
        self.time_prop = (self.time_prop or "").strip() or None
        self.weight_prop = (self.weight_prop or "").strip() or None
        self.timestamp_prop = (self.timestamp_prop or "").strip() or None
        return self


class EnrichmentLookupRequest(BaseModel):
    keys: list[str] = Field(min_length=1)


class MenuActionTarget(BaseModel):
    """The clicked node or edge. ``id`` is the datasource's id (on a case canvas,
    the source node id, not the unified one); ``properties`` feed bindings the
    caller did not resolve itself."""

    type: Literal["node", "edge"] = "node"
    id: str = Field(min_length=1, max_length=1000)
    node_type: Optional[str] = Field(default=None, max_length=200)
    relationship_type: Optional[str] = Field(default=None, max_length=200)
    src: Optional[str] = Field(default=None, max_length=1000)
    dst: Optional[str] = Field(default=None, max_length=1000)
    properties: Optional[dict[str, Any]] = None


class MenuActionTableRequest(BaseModel):
    target: MenuActionTarget
    parameters: dict[str, Optional[str]] = Field(default_factory=dict)
    row_limit: int = Field(default=1000, ge=1, le=100000)


class TableSourceRequest(BaseModel):
    """A table source asked directly: the open parameters and, optionally, the item it is about."""

    target: Optional[MenuActionTarget] = None
    parameters: dict[str, Optional[str]] = Field(default_factory=dict)
    row_limit: int = Field(default=1000, ge=1, le=100000)


class SourceTryRequest(BaseModel):
    """One question to a source: the name of one the context has, or one as it would be
    saved, before it is."""

    source: Union[Annotated[str, Field(min_length=1, max_length=50)], EnrichmentTable]
    # The node (or, with ``src`` and ``dst``, the edge) to ask about.
    target: Optional[MenuActionTarget] = None
    parameters: dict[str, Optional[str]] = Field(default_factory=dict)
    # Which half of an entry that is both a lookup and a query (the lookup by default).
    how: Optional[Literal["table", "lookup", "run"]] = None


class SourceTryResponse(BaseModel):
    """``needs_parameters`` (``problems`` per parameter), ``succeeded`` or ``failed``."""

    status: Literal["needs_parameters", "succeeded", "failed"]
    problems: dict[str, str] = Field(default_factory=dict)
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Optional[str]]] = Field(default_factory=list)
    truncated: bool = False
    error: Optional[dict[str, str]] = None
    duration_ms: Optional[float] = None
    data_until: Optional[str] = None


class GraphPreviewRequest(BaseModel):
    """The tables of a context being created; a column left out is guessed, "" is none."""

    edge_table: str = Field(min_length=1, max_length=400)
    node_table: Optional[str] = Field(default=None, max_length=400)
    src_col: Optional[str] = None
    dst_col: Optional[str] = None
    edge_id_col: Optional[str] = None
    relationship_type_col: Optional[str] = None
    node_id_col: Optional[str] = None
    node_type_col: Optional[str] = None


class MenuActionParameter(BaseModel):
    id: str
    label: str
    type: Literal["input", "select"] = "input"
    options: Optional[list[str]] = None
    required: bool = True
    description: Optional[str] = None
    binding: Optional[str] = None
    value: str = ""
    source: Literal["given", "binding", "default"] = "default"
    # A provider action's fixed value: shown, not changeable by whoever runs it.
    locked: bool = False


class MenuActionTableResponse(BaseModel):
    """``status``: ``needs_parameters`` (nothing ran; ``problems`` per parameter),
    ``running`` (poll ``GET .../query/table/{statement_id}``), ``succeeded`` or
    ``failed`` (``error``: the warehouse's code and message). A
    ``run-table-provider`` action has no template: ``template_id`` is null,
    ``template_name`` its provider's label, ``query_type`` "provider", and it is
    never ``running``."""

    action_id: str
    label: Optional[str] = None
    template_id: Optional[str] = None
    template_name: str
    query_type: str
    parameters: list[MenuActionParameter]
    problems: dict[str, str] = Field(default_factory=dict)
    status: Literal["needs_parameters", "running", "succeeded", "failed"]
    statement_id: Optional[str] = None
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Optional[str]]] = Field(default_factory=list)
    row_count: int = 0
    row_limit: int
    truncated: bool = False
    error: Optional[dict[str, str]] = None
    duration_ms: Optional[float] = None
    # A provider that says until when its data goes (ISO time); null when live or unknown.
    data_until: Optional[str] = None


class EnrichmentRunEdge(BaseModel):
    edge_id: str
    src: str
    dst: str
    relationship_type: str = ""
    properties: Optional[dict[str, Any]] = None


class EnrichmentRunNode(BaseModel):
    node_id: str
    node_type: str = ""
    properties: Optional[dict[str, Any]] = None


class EnrichmentRunRequest(BaseModel):
    """The batch: the edges or nodes to enrich (the query's target), plus the rest of the
    loaded graph around them that the query may read."""

    edges: list[EnrichmentRunEdge] = Field(default_factory=list)
    nodes: list[EnrichmentRunNode] = Field(default_factory=list)
    # A provider entry only: values for the parameters its author lets a run change.
    params: Optional[dict[str, Union[bool, int, float, str, None]]] = Field(
        default=None, max_length=32
    )


class EnrichmentRunResponse(BaseModel):
    name: str
    label: Optional[str] = None
    target: Literal["edges", "nodes"] = "edges"
    columns: list[str]
    rows: dict[str, dict[str, Any]]
    truncated: bool = False
    query_ms: Optional[float] = None
    # A provider entry: the parameter values it ran with.
    params: Optional[dict[str, Any]] = None


# Graph Context models
def _validate_distinct_tables(
    edge_table_name: Optional[str], node_table_name: Optional[str]
) -> None:
    """One table cannot play both roles.

    A row of the edge table is a relationship; a row of the node table is an
    entity. A single table holding triples is the *nodeless* case
    (`node_table_name` omitted, nodes derived from the edge endpoints), not the
    same table named twice.

    Only `GraphContextCreate` needs this: `GraphContextUpdate` carries no table
    names at all — they are fixed once a context exists.
    """
    if edge_table_name and node_table_name and edge_table_name == node_table_name:
        raise ValueError(
            f"edge_table_name and node_table_name are both '{edge_table_name}'. "
            "One table cannot be both; omit node_table_name to derive nodes from "
            "the edge endpoints."
        )


def _validate_default_look(default_behaviors: Optional[dict]) -> None:
    """``default_behaviors['look']`` is a style-preset settings block (or null)."""
    if not default_behaviors or default_behaviors.get("look") is None:
        return
    look = default_behaviors["look"]
    if not isinstance(look, dict):
        raise ValueError("default_behaviors.look must be an object")
    StylePresetSettings.model_validate(look)


# What a context's opaque action and program lists must never hold, whoever
# writes them (the frontend's checks: utils/safeUrl.ts, types/contextMenuActions.ts).
BROWSER_URL_SCHEMES = frozenset({"javascript", "vbscript", "data", "blob", "file", "filesystem", "about", "view-source"})
MAX_PROGRAM_CODE_LENGTH = 20_000


def check_menu_actions(actions: Optional[list[dict]]) -> Optional[list[dict]]:
    import re

    for i, action in enumerate(actions or []):
        if not isinstance(action.get("kind"), str):
            raise ValueError(f"action {i}: 'kind' is required")
        source = action.get("source")
        code = source.get("code") if isinstance(source, dict) else None
        if isinstance(code, str) and len(code) > MAX_PROGRAM_CODE_LENGTH:
            raise ValueError(f"action {i}: program code is longer than {MAX_PROGRAM_CODE_LENGTH} characters")
        if action["kind"] != "open-url":
            continue
        template = str(action.get("urlTemplate") or "").strip()
        match = re.match(r"^([a-z][a-z0-9+.-]*):", template, re.I)
        if match is None:
            raise ValueError(f"action {i}: urlTemplate must start with a scheme (https:// or an app scheme)")
        scheme = match.group(1).lower()
        if scheme in BROWSER_URL_SCHEMES:
            raise ValueError(f"action {i}: {scheme}: URLs are not allowed")
        if scheme in ("http", "https") and not re.match(r"^https?://", template, re.I):
            raise ValueError(f"action {i}: urlTemplate must start with {scheme}://")
    return actions


def check_cluster_programs(programs: Optional[list[dict]]) -> Optional[list[dict]]:
    for i, program in enumerate(programs or []):
        if not isinstance(program.get("program_id"), str) or not program["program_id"]:
            raise ValueError(f"program {i}: 'program_id' is required")
        code = program.get("code", "")
        if not isinstance(code, str) or len(code) > MAX_PROGRAM_CODE_LENGTH:
            raise ValueError(f"program {i}: 'code' must be text of at most {MAX_PROGRAM_CODE_LENGTH} characters")
    return programs


class GraphContextCreate(BaseModel):
    title: str
    description: Optional[str] = None
    tags: list[str] = Field(default_factory=list)
    datasource_type: DatasourceType = DEFAULT_DATASOURCE_TYPE
    # Which named connection a "rest" context uses. Meaningless (and forced to
    # None) for the single-instance types.
    datasource_name: Optional[str] = None
    edge_table_name: Optional[str] = None
    node_table_name: Optional[str] = None
    edge_structure: EdgeStructure = Field(default_factory=EdgeStructure)
    node_structure: NodeStructure = Field(default_factory=NodeStructure)
    edge_properties: list[PropertyColumn] = Field(default_factory=list)
    node_properties: list[PropertyColumn] = Field(default_factory=list)
    node_types: list[str] = Field(default_factory=list)
    relationship_types: list[str] = Field(default_factory=list)
    default_behaviors: dict = Field(
        default_factory=dict,
        description="Default graph behavior settings applied when this context is "
        "opened (e.g. {'viewMode': '3d'}). Passed through opaquely; the frontend "
        "validates keys against its own schema. A saved exploration overrides these. "
        "The reserved key 'look' holds the context's default look (a style-preset "
        "settings block: colors, icons, labels, layout), applied when the context "
        "opens with no exploration and on a case canvas whose item has no look.",
    )
    cluster_programs: list[dict] = Field(
        default_factory=list,
        description="Context-level cluster programs shared by all explorations of "
        "this context. Passed through opaquely; the frontend owns the shape.",
    )
    context_menu_actions: list[dict] = Field(
        default_factory=list,
        description="Context-level configurable context-menu actions (open-url, "
        "copy-text, run-query-template, show-same-value, show-table, run-table-provider). Passed through opaquely; "
        "the frontend owns the shape. A run-query-template action with resultMode 'table' also "
        "runs on the server: POST /api/graph-contexts/{id}/menu-actions/{action_id}/table. A "
        "show-table action computes its rows in the browser from the loaded graph (a neighbors "
        "walk or a sandboxed JavaScript program); agents run its neighbors walk on a case graph "
        "through the MCP tool run_entity_action. A run-table-provider action runs a table source the "
        "context declares in enrichment_tables (source, paramBindings, params) through the same route.",
    )
    metric_definitions: list[MetricDefinition] = Field(
        default_factory=list,
        description="Writer-authored custom metrics (per-node/edge JavaScript "
        "evaluated in the frontend's sandboxed worker). Only returned to users "
        "with write access.",
    )
    identity_keys: list[IdentityKey] = Field(default_factory=list, max_length=50)
    enrichment_tables: list[EnrichmentTable] = Field(default_factory=list, max_length=20)
    edge_semantics: EdgeSemantics = Field(default_factory=EdgeSemantics)

    @model_validator(mode="after")
    def _validate_metric_definitions(self) -> "GraphContextCreate":
        _validate_default_look(self.default_behaviors)
        _validate_unique_metric_definitions(self.metric_definitions)
        _validate_identity_keys(self.identity_keys)
        _validate_enrichment_tables(self.enrichment_tables)
        return self

    @model_validator(mode="after")
    def _validate_tables(self) -> "GraphContextCreate":
        _validate_distinct_tables(self.edge_table_name, self.node_table_name)
        return self

    @model_validator(mode="after")
    def _validate_datasource_fields(self) -> "GraphContextCreate":
        """Enforce the shape each datasource type actually needs.

        A warehouse context is meaningless without its edge table. The node
        table is optional: a triple-store-only warehouse has no node table, and
        the backend derives a virtual one (node_id + constant 'Node' type) from
        the edge endpoints. A Neptune context is the opposite: tables and column
        properties describe nothing, so they are normalized away rather than
        rejected — a client that sends leftovers from the warehouse form still
        gets a valid context instead of a validation error it cannot act on.
        """
        if self.datasource_type == "file":
            raise ValueError(
                "file contexts are generated from a case file "
                "(POST /api/investigations/{id}/files/{file_id}/context)"
            )
        if self.datasource_type == "sql_warehouse":
            if not self.edge_table_name:
                raise ValueError(
                    "edge_table_name is required for sql_warehouse contexts"
                )
            if not self.node_table_name:
                # Nodeless (triple-store-only) context: one canonical shape.
                # Derived nodes have no properties and a single constant type,
                # so stored node metadata must say exactly that.
                self.node_table_name = None
                self.node_properties = []
                self.node_types = ["Node"]
            # Typeless columns: an empty type column name means "this table
            # has no such column" — every node/edge then carries the constant
            # type, and the stored type lists must say exactly that. The
            # column name itself stays "" (semantic; never defaulted away).
            # Overlaps idempotently with the nodeless rule above.
            if not self.node_structure.node_type_col:
                self.node_types = ["Node"]
            if not self.edge_structure.relationship_type_col:
                self.relationship_types = ["RELATED_TO"]
        else:
            self.edge_table_name = None
            self.node_table_name = None
            self.edge_properties = []
            self.node_properties = []

        if self.datasource_type == "rest":
            # Whether the name is REGISTERED is the router's job (it needs the
            # registry); that it exists at all is shape validation.
            if not self.datasource_name or not self.datasource_name.strip():
                raise ValueError(
                    "datasource_name is required for rest contexts — it names "
                    "the registered REST connection to query"
                )
        else:
            self.datasource_name = None
        return self

    _menu_actions_safe = field_validator("context_menu_actions")(check_menu_actions)
    _cluster_programs_safe = field_validator("cluster_programs")(check_cluster_programs)

class GraphContextUpdate(BaseModel):
    # datasource_type is deliberately absent: changing a context's backend
    # would silently invalidate every exploration, template and cluster program
    # saved against it. Create a new context instead.
    title: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[list[str]] = None
    edge_structure: Optional[EdgeStructure] = None
    node_structure: Optional[NodeStructure] = None
    edge_properties: Optional[list[PropertyColumn]] = None
    node_properties: Optional[list[PropertyColumn]] = None
    node_types: Optional[list[str]] = None
    relationship_types: Optional[list[str]] = None
    default_behaviors: Optional[dict] = None
    cluster_programs: Optional[list[dict]] = None
    context_menu_actions: Optional[list[dict]] = None
    metric_definitions: Optional[list[MetricDefinition]] = None
    identity_keys: Optional[list[IdentityKey]] = Field(default=None, max_length=50)
    enrichment_tables: Optional[list[EnrichmentTable]] = Field(default=None, max_length=20)
    edge_semantics: Optional[EdgeSemantics] = None

    @model_validator(mode="after")
    def _validate_metric_definitions(self) -> "GraphContextUpdate":
        _validate_default_look(self.default_behaviors)
        if self.metric_definitions is not None:
            _validate_unique_metric_definitions(self.metric_definitions)
        if self.identity_keys is not None:
            _validate_identity_keys(self.identity_keys)
        if self.enrichment_tables is not None:
            _validate_enrichment_tables(self.enrichment_tables)
        return self

    _menu_actions_safe = field_validator("context_menu_actions")(check_menu_actions)
    _cluster_programs_safe = field_validator("cluster_programs")(check_cluster_programs)

class GraphContextResponse(BaseModel):
    id: UUID
    title: str
    description: Optional[str] = None
    tags: list[str] = Field(default_factory=list)
    datasource_type: DatasourceType = DEFAULT_DATASOURCE_TYPE
    # Which named connection a "rest" context uses; null for the other types.
    datasource_name: Optional[str] = None
    # Null for native graph databases, which define no tables.
    edge_table_name: Optional[str] = None
    node_table_name: Optional[str] = None
    edge_structure: EdgeStructure = Field(default_factory=EdgeStructure)
    node_structure: NodeStructure = Field(default_factory=NodeStructure)
    edge_properties: list[PropertyColumn] = Field(default_factory=list)
    node_properties: list[PropertyColumn] = Field(default_factory=list)
    node_types: list[str] = Field(default_factory=list)
    relationship_types: list[str] = Field(default_factory=list)
    default_behaviors: dict = Field(default_factory=dict)
    cluster_programs: list[dict] = Field(default_factory=list)
    context_menu_actions: list[dict] = Field(default_factory=list)
    # Empty for read-only users — see routers.graph_contexts.context_to_response.
    metric_definitions: list[MetricDefinition] = Field(default_factory=list)
    identity_keys: list[IdentityKey] = Field(default_factory=list)
    enrichment_tables: list[EnrichmentTable] = Field(default_factory=list)
    edge_semantics: EdgeSemantics = Field(default_factory=EdgeSemantics)
    owner_email: str
    shared_with: list[str] = Field(default_factory=list)
    has_write_access: bool = False
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# Exploration models
class NodeState(BaseModel):
    node_id: str


class EdgeState(BaseModel):
    edge_id: str


class FilterState(BaseModel):
    node_types: list[str] = Field(default_factory=list)
    edge_types: list[str] = Field(default_factory=list)
    search_query: Optional[str] = None


class ViewportPoint(BaseModel):
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0


class ViewportState(BaseModel):
    """The camera of a saved exploration: where it stood, what it looked at, the
    orthographic zoom and the view mode it was captured in. ``center_x`` /
    ``center_y`` are the legacy fields older explorations carry; nothing reads them."""

    zoom: float = 1.0
    center_x: float = 0.0
    center_y: float = 0.0
    position: Optional[ViewportPoint] = None
    target: Optional[ViewportPoint] = None
    mode: Optional[Literal["3d", "2d-proj"]] = None


# Text format models for label formatting
class TextFormatRule(BaseModel):
    id: str
    name: str
    target: Literal["node", "edge"]
    types: list[str] = Field(default_factory=list)
    template: str
    priority: int = 0
    enabled: bool = True
    scope: Literal["exploration", "context", "global"] = "exploration"
    # Which text the template drives. Rules predate tooltips, so the default
    # keeps every previously saved rule meaning exactly what it meant.
    surface: Literal["label", "tooltip", "both"] = "label"


class TextFormatDefaults(BaseModel):
    # extra="allow" for the same reason TextFormatState has it: the explorations
    # router round-trips state through ExplorationState(**data).model_dump(), so
    # a typed model without it silently drops any field the backend has not been
    # taught about yet.
    model_config = ConfigDict(extra="allow")

    nodeTemplate: str = "{node_id}"
    edgeTemplate: str = "{relationship_type}"
    # Hover tooltip bodies. "" means the tooltip shows the label — the tooltip
    # the app had before these templates existed.
    nodeTooltipTemplate: str = ""
    edgeTooltipTemplate: str = ""


class TextFormatState(BaseModel):
    # extra="allow" so future frontend-only fields survive the model_dump()
    # round-trip in the explorations router instead of being silently dropped
    model_config = ConfigDict(extra="allow")

    rules: list[TextFormatRule] = Field(default_factory=list)
    defaults: TextFormatDefaults = Field(default_factory=TextFormatDefaults)
    # Template mini-language version the templates were written for
    # (None = v1, pre-chaining)
    syntaxVersion: Optional[int] = None


VlpRenderingMode: TypeAlias = Literal["cte", "procedural"]
MaterializationStrategy: TypeAlias = Literal["temp_tables", "numbered_views"]


class ProceduralBFSOptions(BaseModel):
    """Fine-grained toggles for gsql2rsql's procedural BFS renderer.

    Field names and defaults mirror ``gsql2rsql.ProceduralBFSOptimizations``.
    Flags only take effect when ``vlp_rendering_mode == "procedural"``. Note
    ``undirected_doubled_adjacency`` and ``undirected_union_all`` are mutually
    exclusive — enabling both raises ``ValueError`` in the transpiler.
    """

    visited_not_exists: bool = True  # default; both strategies
    loop_control_into: bool = True  # default; numbered_views only
    undirected_doubled_adjacency: bool = True  # default; both strategies
    deferred_edge_payload: bool = True  # default; temp_tables only
    barrier_precompute: bool = True  # default; temp_tables only
    # temp_tables only; only effective when barrier_precompute is also ON.
    # App default is ON (diverges from gsql2rsql's own False default).
    barrier_on_adjacency: bool = True
    # temp_tables only; only effective when BOTH undirected_doubled_adjacency
    # and barrier_precompute are ON. App default is ON (diverges from
    # gsql2rsql's own False default).
    prune_barrier_adjacency: bool = True
    undirected_union_all: bool = False  # default; both strategies


class SnapshotNode(BaseModel):
    id: str
    type: str
    properties: dict = Field(default_factory=dict)
    x: Optional[float] = None
    y: Optional[float] = None


class SnapshotEdge(BaseModel):
    id: str
    source: str
    target: str
    type: str
    properties: dict = Field(default_factory=dict)


class GraphSnapshot(BaseModel):
    """Full graph state snapshot (nodes + edges with positions and properties)."""

    nodes: list[SnapshotNode]
    edges: list[SnapshotEdge]
    snapshot_version: int = 1
    # Which property keys enrichment wrote (the values are in ``properties``):
    # ``{"nodes"|"edges": {id: {enrichment label: [keys]}}}``. The UI marks and refreshes them.
    enriched: Optional[dict[Literal["nodes", "edges"], dict[str, dict[str, list[str]]]]] = None


class OverlayEnrichment(BaseModel):
    """An enrichment file in an exploration's layer: its spec and parsed rows (first per key)."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=64)
    filename: str = Field(default="", max_length=255)
    spec: "FileEnrichmentSpec"
    rows: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    row_count: int = Field(default=0, ge=0)


class OverlayImport(BaseModel):
    """Nodes and edges that came in together (a mapped file, pasted JSON), removable as one."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=64)
    filename: str = Field(default="", max_length=255)
    title: str = Field(default="", max_length=255)
    kind: Literal["mapping", "json"] = "mapping"
    node_ids: list[str] = Field(default_factory=list)
    edge_ids: list[str] = Field(default_factory=list)
    report: Optional[dict] = None


class GraphOverlay(BaseModel):
    """The user's layer of an exploration (BYOD-2): nodes, edges and enrichment files on top
    of the context's answer. Saved beside the snapshot, never inside it."""

    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    nodes: list[SnapshotNode] = Field(default_factory=list)
    edges: list[SnapshotEdge] = Field(default_factory=list)
    enrichments: list[OverlayEnrichment] = Field(default_factory=list)
    imports: list[OverlayImport] = Field(default_factory=list)

    def is_empty(self) -> bool:
        return not (self.nodes or self.edges or self.enrichments)


class ExplorationState(BaseModel):
    # extra="allow" so frontend-only fields survive the model_dump()
    # round-trip in the explorations router instead of being silently
    # dropped — cte_fallback_enabled/cte_fallback_silent were being lost
    # exactly that way before this was added.
    model_config = ConfigDict(extra="allow")

    nodes: list[NodeState] = Field(default_factory=list)
    edges: list[EdgeState] = Field(default_factory=list)
    has_snapshot: bool = False
    # The user's layer (BYOD-2) is saved beside the snapshot; set by the server only.
    has_overlay: bool = False
    # Server-owned: + 1 on every write (a stale ``expected_revision`` is a 409),
    # and who wrote last ({by, author_kind, at, tool?, summary?}). The live
    # refresh of an open exploration polls both.
    revision: int = 0
    last_change: Optional[dict] = None
    filters: FilterState = Field(default_factory=FilterState)
    viewport: ViewportState = Field(default_factory=ViewportState)
    layout_algorithm: str = "force-atlas-2"
    layout_mode_config: Optional[dict] = (
        None  # Per-layout-mode params (ego/hive/hierarchical)
    )
    graph_query: Optional[str] = None
    cte_prefilter: Optional[str] = None  # CTE pre-filter for edge table
    vlp_rendering_mode: Optional[VlpRenderingMode] = None
    materialization_strategy: Optional[MaterializationStrategy] = None
    procedural_optimizations: Optional[ProceduralBFSOptions] = None
    textFormat: Optional[TextFormatState] = None
    clusters: Optional[dict] = None  # ClusterState JSON from frontend
    nodeTypeIcons: Optional[dict[str, str]] = None
    nodePropertyIconConfigs: Optional[dict] = (
        None  # node type → PropertyIconConfig from frontend
    )
    nodeTypeColors: Optional[dict[str, str]] = None
    edgeTypeColors: Optional[dict[str, str]] = None
    edgeTypeIcons: Optional[dict[str, str]] = None
    behaviors: Optional[dict] = None
    aesthetics: Optional[dict] = None
    force3d_settings: Optional[dict] = None  # d3-force-3d simulation params
    visual_mapping: Optional[dict] = None  # metric-driven size/width mapping
    property_visibility: Optional[dict] = None  # property display allowlist
    cte_fallback_enabled: Optional[bool] = None
    cte_fallback_silent: Optional[bool] = None
    community: Optional[dict] = None
    similarity: Optional[dict] = None
    # The node the canvas opens on (its id in this exploration); a case item's look carries it too.
    focus_node_id: Optional[str] = Field(default=None, max_length=2000)


class ExplorationCreate(BaseModel):
    title: str
    state: ExplorationState
    snapshot: Optional[GraphSnapshot] = None


class ExplorationUpdate(BaseModel):
    title: Optional[str] = None
    state: Optional[ExplorationState] = None
    snapshot: Optional[GraphSnapshot] = None
    # The ``state.revision`` the writer last read: a stale one is a 409
    # EXPLORATION_CHANGED instead of overwriting what an agent (or another
    # tab) saved in between. Omitted: last write wins, as before.
    expected_revision: Optional[int] = None


class ExplorationRemoveRequest(BaseModel):
    """Nodes (with their edges) and edges to delete from a saved exploration."""

    model_config = ConfigDict(extra="forbid")

    node_ids: list[str] = Field(default_factory=list, max_length=10_000)
    edge_ids: list[str] = Field(default_factory=list, max_length=10_000)
    expected_revision: Optional[int] = None

    @model_validator(mode="after")
    def _something_to_remove(self) -> "ExplorationRemoveRequest":
        if not self.node_ids and not self.edge_ids:
            raise ValueError("give node_ids and/or edge_ids")
        return self


class ExplorationRemoveResponse(BaseModel):
    removed_nodes: int
    removed_edges: int
    revision: int


class ExplorationResponse(BaseModel):
    id: UUID
    graph_context_id: UUID
    title: str
    owner_email: str
    shared_with: list[str] = Field(default_factory=list)
    has_write_access: bool = False
    state: ExplorationState
    created_at: datetime
    updated_at: datetime
    # Nodes in the saved state; None when only a snapshot file holds them.
    node_count: Optional[int] = None

    class Config:
        from_attributes = True


# Query Template models
class TemplateParameter(BaseModel):
    """A parameter for a query template."""

    id: str
    type: Literal["input", "select"] = "input"
    label: str
    description: Optional[str] = None
    placeholder: Optional[str] = None
    default: Optional[str] = None
    options: Optional[list[str]] = None  # only used when type == "select"
    required: bool = True


class TemplateOptions(BaseModel):
    """Execution options embedded in a query template."""

    procedural_bfs: bool = True
    cte_prefilter: Optional[str] = None
    large_results_mode: bool = True
    # Whether a ?template= link may auto-execute this template. Default True so
    # templates saved before the field existed stay linkable; the default is
    # filled at rehydration (TemplateOptions(**raw_options)), never migrated.
    allow_url_execution: bool = True
    # What the canvas does once the graph loads, in the `?layout=` link grammar
    # plus `focus` (select + camera), e.g. {"layout": "ego", "focus": "$account"}.
    # Values may carry `$param` placeholders; the frontend substitutes and
    # validates each field at run time. Lives in the same JSON column: no migration.
    after_run: dict[str, str] = Field(default_factory=dict)

    @field_validator("after_run")
    @classmethod
    def _after_run_keys(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > 20:
            raise ValueError("after_run accepts at most 20 entries")
        for key, item in value.items():
            if key not in ("layout", "focus") and not _AFTER_RUN_LAYOUT_KEY.fullmatch(key):
                raise ValueError(
                    f"after_run key {key!r} is not 'layout', 'focus' or 'layout.<mode>.<field>'"
                )
            if len(item) > 500:
                raise ValueError(f"after_run value for {key!r} is longer than 500 characters")
        return value


_AFTER_RUN_LAYOUT_KEY = re.compile(r"layout\.[A-Za-z]+\.[A-Za-z]+")


class QueryTemplateCreate(BaseModel):
    name: str
    description: Optional[str] = None
    query_type: Literal["cypher", "sql"]
    query: str
    parameters: list[TemplateParameter] = Field(default_factory=list)
    options: TemplateOptions = Field(default_factory=TemplateOptions)
    visibility: Literal["shared", "private"] = "shared"


class QueryTemplateUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    query_type: Optional[Literal["cypher", "sql"]] = None
    query: Optional[str] = None
    parameters: Optional[list[TemplateParameter]] = None
    options: Optional[TemplateOptions] = None
    visibility: Optional[Literal["shared", "private"]] = None


class QueryTemplateResponse(BaseModel):
    id: UUID
    graph_context_id: UUID
    owner_email: str
    name: str
    description: Optional[str] = None
    query_type: str
    query: str
    parameters: list[TemplateParameter] = Field(default_factory=list)
    options: TemplateOptions = Field(default_factory=TemplateOptions)
    visibility: Literal["shared", "private"] = "shared"
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# Share models
class ShareRequest(BaseModel):
    """``email`` is a share target: an e-mail, ``*`` (public), ``*@domain`` or
    ``group:<uuid>`` (an admin-managed group; members gain the share's
    permission, write included)."""

    email: str
    permission: str = "read"

    @model_validator(mode="after")
    def _public_share_is_read_only(self) -> "ShareRequest":
        # Public shares ("*") are always read-only; coerce instead of
        # rejecting so re-sharing an existing public share can't flip it
        # to write.
        if self.email == "*":
            self.permission = "read"
        # One canonical spelling per group (lowercase, hyphenated uuid) so the
        # stored row matches the membership sentinels, upsert and unshare.
        candidate = self.email.strip()
        if candidate.lower().startswith(GROUP_SHARE_PREFIX):
            group_id = parse_group_share(candidate.lower())
            self.email = group_share_value(group_id) if group_id else candidate.lower()
        return self


# Query models
class SubgraphRequest(BaseModel):
    edge_limit: int = 1000
    node_types: list[str] = Field(default_factory=list)
    edge_types: list[str] = Field(default_factory=list)
    nodes_mode: Literal["full", "types"] = Field(
        default="full",
        description=(
            "'full' returns nodes with all configured properties (default, "
            "unchanged behaviour). 'types' returns only node_id and node_type "
            "— everything needed to render — leaving properties null so the "
            "client can paint the graph immediately and fetch properties in "
            "the background via /nodes/batch."
        ),
    )


class NodeBatchRequest(BaseModel):
    """Fetch properties for a known set of node ids (progressive load)."""

    node_ids: list[str] = Field(
        ...,
        min_length=1,
        max_length=5000,
        description="Node ids to fetch. Capped so one batch stays a bounded "
        "query; the client chunks larger sets.",
    )
    columns: Optional[list[str]] = Field(
        default=None,
        description=(
            "Optional subset of property columns to fetch. Every name is "
            "validated against the context's configured node_properties, so "
            "this can only ever NARROW the projection — never widen it or "
            "reach columns the context does not expose. Unknown names are "
            "ignored. Omit to fetch everything the context exposes; that is "
            "expensive on wide tables (a 100-column table costs ~36 MB for "
            "19k nodes), which is what this field exists to avoid."
        ),
    )


class NodeBatchResponse(BaseModel):
    nodes: list[Node]
    metadata: Optional[QueryMetadata] = None


class ExpandRequest(BaseModel):
    node_id: str
    depth: int = Field(
        default=2,
        ge=1,
        le=2,
        description="Expansion depth (max 2)",
    )
    edge_types: list[str] = Field(default_factory=list)
    edge_limit: int = Field(
        default=100,
        ge=4,
        le=1000,
        description="Max edges to return",
    )
    directed: bool = Field(
        default=False,
        description="Use directed edges (-> vs -)",
    )


class NeighborSummaryRequest(BaseModel):
    node_id: str


class NeighborSummaryBucket(BaseModel):
    relationship_type: str
    direction: Literal["in", "out"] = Field(
        description="'out' when the node is the edge's source (self-loops count as out)"
    )
    edges: int


class NeighborSummaryResponse(BaseModel):
    """How many edges touch a node, per relationship type and direction.

    ``supported=False`` means the context's datasource cannot count before
    loading; the client then expands as before and warns if the result was cut.
    """

    supported: bool = True
    total_edges: int = 0
    buckets: list[NeighborSummaryBucket] = Field(default_factory=list)


MAX_DEGREE_IDS = 5000


class NodeDegreesRequest(BaseModel):
    node_ids: list[str] = Field(max_length=MAX_DEGREE_IDS)


class NodeDegreesResponse(BaseModel):
    """Edges each node has in the source (self-loops once). Ids absent from the
    source are absent here. ``supported=False``: the datasource cannot count."""

    supported: bool = True
    degrees: dict[str, int] = Field(default_factory=dict)


class GraphQueryRequest(BaseModel):
    """Request to execute a graph query (SQL).

    Note: The query should include its own LIMIT clause if needed.
    The backend respects whatever LIMIT is specified in the query.
    """

    query: str
    cte_prefilter: Optional[str] = None
    use_external_links: bool = True


class RandomGraphRequest(BaseModel):
    """Request to generate a random graph using NetworkX."""

    # Table naming: catalog.schema.table format
    catalog: str = "dev_catalog"
    schema_name: str = "graphs"
    table_name: str = "test_graph"

    # Graph model selection
    model: GraphModel = "barabasi_albert"

    # Model-specific parameters
    num_nodes: int = 1000
    avg_degree: float = 6.0
    rewiring_prob: float = 0.3  # For watts_strogatz only
    ensure_connected: bool = True
    self_edges_ratio: float = 0.0  # Ratio of self-edges to add (0.0-1.0)
    multi_edges_max_count: int = (
        0  # Max extra edges between same node pair (0 = disabled)
    )
    multi_edges_ratio: float = 0.3  # Fraction of existing edges to duplicate (0.0-1.0)
    bidirectional_edges_ratio: float = (
        0.0  # Fraction of edges to create reverse (B->A) (0.0-1.0)
    )

    # Node and edge types
    node_types: list[str] = Field(
        default_factory=lambda: ["Person", "Company", "Product"]
    )
    edge_types: list[str] = Field(
        default_factory=lambda: ["KNOWS", "WORKS_AT", "BOUGHT"]
    )

    # Column configuration
    columns: ColumnConfig = Field(default_factory=ColumnConfig)

    # Extra columns for nodes and edges
    extra_node_columns: list[ExtraColumnDefinition] = Field(default_factory=list)
    extra_edge_columns: list[ExtraColumnDefinition] = Field(default_factory=list)


class RandomGraphResponse(BaseModel):
    edge_table: str
    node_table: str
    num_nodes: int
    num_edges: int
    model: str
    status: str = "created"


# Error models
class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    error: ErrorDetail


# Catalog schemas
class CatalogInfo(BaseModel):
    """Information about a catalog."""

    name: str


class DatabaseInfo(BaseModel):
    """Information about a database/schema."""

    name: str
    catalog: str
    description: Optional[str] = None
    location: Optional[str] = None


class TableInfo(BaseModel):
    """Information about a table."""

    name: str
    database: str
    catalog: str
    table_type: str
    is_temporary: bool = False


class ColumnInfo(BaseModel):
    """Information about a table column."""

    name: str
    data_type: str
    nullable: bool = True
    comment: Optional[str] = None


class TableSchema(BaseModel):
    """Full schema of a table."""

    table_name: str
    database: str
    catalog: str
    columns: list[ColumnInfo]


class CatalogListResponse(BaseModel):
    """Response for listing catalogs."""

    catalogs: list[CatalogInfo]


class DatabaseListResponse(BaseModel):
    """Response for listing databases."""

    databases: list[DatabaseInfo]


class TableListResponse(BaseModel):
    """Response for listing tables."""

    tables: list[TableInfo]


class TablePreviewResponse(BaseModel):
    """Response for table preview."""

    columns: list[str]
    rows: list[list[Optional[str]]]
    row_count: int


class SchemaDiscoveryRequest(BaseModel):
    """Request to discover the types a datasource exposes.

    A SQL warehouse needs the two tables and their structural columns to run
    ``SELECT DISTINCT``; a native graph database reads its own label catalog and
    ignores all three, which is why they are optional.
    """

    datasource_type: DatasourceType = DEFAULT_DATASOURCE_TYPE
    # Which named connection a "rest" discovery targets — this endpoint is the
    # one context-free dispatch, so the instance selector travels in the body.
    datasource_name: Optional[str] = None
    edge_table: Optional[str] = None
    node_table: Optional[str] = None
    columns: ColumnConfig = Field(default_factory=ColumnConfig)

    @model_validator(mode="after")
    def _require_tables_for_sql(self) -> "SchemaDiscoveryRequest":
        # node_table is optional: a triple-store-only context has none, and
        # discovery then returns node_types=[] while still reading
        # relationship types from the edge table.
        if self.datasource_type == "sql_warehouse" and not self.edge_table:
            raise ValueError("edge_table is required for sql_warehouse discovery")
        if self.datasource_type == "rest" and not self.datasource_name:
            raise ValueError("datasource_name is required for rest discovery")
        return self


class SchemaDiscoveryResponse(BaseModel):
    """Response with distinct node and relationship types from tables."""

    node_types: list[str]
    relationship_types: list[str]


# Schema drift models — see graphlagoon.services.schema_drift for the diff logic.
class SchemaDriftFinding(BaseModel):
    """One detected difference between a context's stored snapshot and the live table."""

    code: str
    severity: Literal["error", "warning", "info"]
    side: Literal["node", "edge"]
    kind: Literal["table", "structure", "property", "type"]
    name: str
    message: str
    role: Optional[str] = None
    stored: Optional[dict] = None
    live: Optional[dict] = None
    auto_fixable: bool = False


class SchemaDriftTable(BaseModel):
    """Live state of one side's table, as seen by the drift check.

    ``table_name`` is ``None`` on the node side of a nodeless (triple-store-only)
    context — the virtual node table is derived from edges and cannot drift.
    """

    table_name: Optional[str] = None
    reachable: bool
    columns: list[ColumnInfo] = Field(default_factory=list)


class SchemaDriftProposal(BaseModel):
    """The resync payload — echo this back through PUT to apply it.

    ``node_types``/``relationship_types`` are ``None`` unless the check was run
    with ``check_types=true``; ``None`` already means "leave unchanged" on
    ``GraphContextUpdate``, so this can be forwarded verbatim.
    """

    node_properties: list[PropertyColumn] = Field(default_factory=list)
    edge_properties: list[PropertyColumn] = Field(default_factory=list)
    node_types: Optional[list[str]] = None
    relationship_types: Optional[list[str]] = None


class SchemaDriftResponse(BaseModel):
    """Full drift report for a context. A read-only diff — never an HTTP failure
    on its own; an unreachable table surfaces as a `TABLE_NOT_FOUND` finding."""

    context_id: UUID
    checked_at: datetime
    status: Literal["ok", "error", "warning", "info"]
    types_checked: bool
    counts: dict[str, int]
    node_table: SchemaDriftTable
    edge_table: SchemaDriftTable
    findings: list[SchemaDriftFinding]
    proposed: SchemaDriftProposal


class CypherQueryRequest(BaseModel):
    """Request to execute an OpenCypher query.

    Note: The query should include its own LIMIT clause if needed.
    The backend respects whatever LIMIT is specified in the Cypher query.
    """

    query: str
    cte_prefilter: Optional[str] = None
    vlp_rendering_mode: VlpRenderingMode = "procedural"
    materialization_strategy: MaterializationStrategy = "numbered_views"
    procedural_optimizations: Optional[ProceduralBFSOptions] = None
    use_external_links: bool = True


class CypherQueryResponse(BaseModel):
    """Response from an OpenCypher query execution."""

    nodes: list[Node]
    edges: list[Edge]
    truncated: bool = False
    total_count: Optional[int] = None
    # The SQL generated from the OpenCypher. Null for backends that speak
    # Cypher natively and therefore transpile nothing.
    transpiled_sql: Optional[str] = None
    metadata: Optional[QueryMetadata] = None


class CypherTranspileRequest(BaseModel):
    """Request to transpile an OpenCypher query (without execution)."""

    query: str
    cte_prefilter: Optional[str] = None
    vlp_rendering_mode: VlpRenderingMode = "procedural"
    materialization_strategy: MaterializationStrategy = "numbered_views"
    procedural_optimizations: Optional[ProceduralBFSOptions] = None


class CypherTranspileResponse(BaseModel):
    """Response from OpenCypher transpilation (without execution)."""

    transpiled_sql: str


class TableQueryRequest(BaseModel):
    """Request to run a generic query and return raw tabular rows.

    Unlike CypherQueryRequest, the query is NOT required to return edges
    (RETURN r). Any projection is allowed; the result is returned as
    columns + rows for display in a table.
    """

    query: str
    mode: Literal["cypher", "sql"] = "cypher"
    cte_prefilter: Optional[str] = None
    row_limit: int = Field(default=1000, ge=1, le=100000)
    # Transpile options (cypher mode only). Default to legacy "cte" so plain
    # SQL / simple cypher table queries are unaffected.
    vlp_rendering_mode: VlpRenderingMode = "procedural"
    materialization_strategy: MaterializationStrategy = "numbered_views"
    procedural_optimizations: Optional[ProceduralBFSOptions] = None


class TableQueryResponse(BaseModel):
    """Response from a generic tabular query.

    ``status`` distinguishes the two outcomes of the cancellable submit flow:
    - ``"succeeded"``: query finished within the submit wait window; ``columns``
      and ``rows`` hold the result (the historical fast-path shape).
    - ``"running"``: query is still executing; ``columns``/``rows`` are empty and
      ``statement_id`` identifies it for polling (``GET .../query/table/{id}``)
      and cancellation (``POST .../query/table/{id}/cancel``).
    """

    status: Literal["succeeded", "running"] = "succeeded"
    statement_id: Optional[str] = None
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Optional[str]]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    # Result-set shape from the warehouse manifest (known once SUCCEEDED). For
    # the INLINE table path this is a single chunk; surfaced so the client can
    # log/report how the result was chunked.
    total_chunk_count: Optional[int] = None
    total_row_count: Optional[int] = None
    transpiled_sql: Optional[str] = None  # populated in cypher mode
    metadata: Optional[QueryMetadata] = None


class TableQueryStatusResponse(BaseModel):
    """Poll response for an in-flight table query.

    Mirrors :class:`TableQueryResponse` but for the ``GET`` status endpoint:
    ``status="running"`` while executing, ``status="succeeded"`` with data once
    complete. A FAILED/timed-out statement surfaces as an HTTP 400 instead; a
    CANCELED one as ``status="canceled"``.
    """

    status: Literal["running", "succeeded", "canceled"]
    statement_id: str
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Optional[str]]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    # Result-set shape from the warehouse manifest (known once SUCCEEDED).
    total_chunk_count: Optional[int] = None
    total_row_count: Optional[int] = None


class GraphJobProgress(BaseModel):
    """Chunk-download progress for an in-flight graph query job."""

    phase: str  # "edges" | "nodes"
    chunks_done: int
    chunks_total: int


class GraphJobSubmitResponse(BaseModel):
    """Response to submitting a cancellable graph/cypher query job."""

    status: Literal["running", "succeeded"] = "running"
    job_id: str
    transpiled_sql: Optional[str] = None  # populated for cypher jobs


class GraphJobStatusResponse(BaseModel):
    """Poll response for an in-flight graph query job.

    ``running`` carries chunk-download ``progress``; ``succeeded`` carries the
    ``result`` graph (and ``transpiled_sql`` for cypher). A failed job surfaces
    as HTTP 400; a cancelled one as ``status="canceled"``.
    """

    status: Literal["running", "succeeded", "canceled"]
    job_id: str
    progress: Optional[GraphJobProgress] = None
    result: Optional[GraphResponse] = None
    transpiled_sql: Optional[str] = None
    partial: Optional[GraphResponse] = Field(
        default=None,
        description=(
            "A renderable intermediate result — edges plus nodes carrying only "
            "their structural columns — published while the job is still "
            "fetching properties. Lets the client draw the graph before the "
            "job completes."
        ),
    )
    partial_seq: int = Field(
        default=0,
        description=(
            "Increments on each published partial. The client polls far more "
            "often than partials are produced, so it applies a partial only "
            "when this advances."
        ),
    )


# --- Databricks SQL Statements API compatible models ---


class StatementParameter(BaseModel):
    """A parameter for a SQL statement (Databricks spec)."""

    name: str
    value: Optional[str] = None
    type: Optional[str] = None


class StatementExecutionRequest(BaseModel):
    """Request body for executing a SQL statement (Databricks spec)."""

    statement: str
    warehouse_id: str
    catalog: Optional[str] = None
    schema: Optional[str] = None
    disposition: Literal["INLINE", "EXTERNAL_LINKS"] = "INLINE"
    format: Literal["JSON_ARRAY", "ARROW_STREAM", "CSV"] = "JSON_ARRAY"
    wait_timeout: str = "10s"
    on_wait_timeout: Literal["CONTINUE", "CANCEL"] = "CONTINUE"
    row_limit: Optional[int] = None
    byte_limit: Optional[int] = None
    parameters: list[StatementParameter] = Field(default_factory=list)


class StatementColumnInfo(BaseModel):
    """Schema column information (Databricks spec)."""

    name: str
    position: int
    type_name: str
    type_text: str
    type_precision: Optional[int] = None
    type_scale: Optional[int] = None


class StatementResultSchema(BaseModel):
    """Schema of the result set (Databricks spec)."""

    column_count: int
    columns: list[StatementColumnInfo]


class StatementResultChunk(BaseModel):
    """Metadata for a result chunk (Databricks spec)."""

    chunk_index: int
    row_offset: int
    row_count: int
    byte_count: Optional[int] = None


class StatementResultManifest(BaseModel):
    """Manifest describing the result set (Databricks spec)."""

    format: str = "JSON_ARRAY"
    schema: StatementResultSchema
    total_row_count: int
    total_byte_count: Optional[int] = None
    total_chunk_count: int = 1
    truncated: bool = False
    chunks: Optional[list[StatementResultChunk]] = None


class StatementResultData(BaseModel):
    """Result data from statement execution (Databricks spec).

    For INLINE disposition: data_array contains the rows directly.
    For EXTERNAL_LINKS disposition: external_links contains presigned URLs
    to download the data chunks.
    """

    chunk_index: int = 0
    row_offset: int = 0
    row_count: int = 0
    byte_count: Optional[int] = None
    data_array: Optional[list[list[Optional[str]]]] = None
    external_links: Optional[list["ExternalLinkInfo"]] = None
    next_chunk_index: Optional[int] = None
    next_chunk_internal_link: Optional[str] = None


class StatementError(BaseModel):
    """Error details for failed statements (Databricks spec)."""

    error_code: Optional[str] = None
    message: Optional[str] = None


class StatementStatus(BaseModel):
    """Status of statement execution (Databricks spec)."""

    state: Literal["PENDING", "RUNNING", "SUCCEEDED", "FAILED", "CANCELED", "CLOSED"]
    error: Optional[StatementError] = None


class ExternalLinkInfo(BaseModel):
    """External link info from Databricks EXTERNAL_LINKS disposition."""

    chunk_index: int
    row_offset: int
    row_count: int
    byte_count: Optional[int] = None
    external_link: str
    expiration: str
    next_chunk_index: Optional[int] = None
    next_chunk_internal_link: Optional[str] = None


# Resolve forward reference from StatementResultData.external_links
StatementResultData.model_rebuild()


class StatementResponse(BaseModel):
    """Response from statement execution (Databricks spec)."""

    statement_id: str
    status: StatementStatus
    manifest: Optional[StatementResultManifest] = None
    result: Optional[StatementResultData] = None
    # Client-side telemetry (not part of the Databricks spec). Populated by
    # execute_statement_external to expose how long chunk downloading took and
    # how many chunks were fetched, so callers can attribute query time.
    client_download_ms: Optional[float] = None
    client_chunk_count: Optional[int] = None


# ---------------------------------------------------------------------------
# Admin area (superuser only — see routers/admin.py)
# ---------------------------------------------------------------------------


class AdminHealth(BaseModel):
    status: str
    latency_ms: Optional[float] = None
    detail: Optional[str] = None


class AdminCounts(BaseModel):
    users: int
    contexts: int
    explorations: int
    query_templates: int
    audit_entries: int
    groups: int
    investigations: int = 0


class AdminStorage(BaseModel):
    """Where each blob-style artefact lives (the most common misconfiguration)."""

    exploration_snapshots: str
    precomputed_graphs: str
    style_presets: str


class AdminAuth(BaseModel):
    """How people are identified, and what this very request carried: the
    names of the proxy's forwarded headers (never their values), so an
    operator can confirm the platform forwards the access token before
    switching to ``auth_mode=databricks``."""

    mode: str
    forwarded_headers: dict[str, bool]
    verification: dict[str, Any]


class AdminOverview(BaseModel):
    version: str
    dev_mode: bool
    databricks_mode: bool
    auth: Optional[AdminAuth] = None
    persistence_backend: str
    alembic_version: Optional[str] = None
    counts: AdminCounts
    superusers: list[str]
    storage: AdminStorage
    public_config: dict[str, Any]
    health: dict[str, AdminHealth]


class AdminConfigEntry(BaseModel):
    key: str
    env_var: str
    value: Any
    kind: Literal["public", "secret"]


class AdminUser(BaseModel):
    email: str
    display_name: Optional[str] = None
    created_at: Optional[datetime] = None
    last_seen_at: Optional[datetime] = None
    is_superuser: bool
    contexts_owned: int
    explorations_owned: int


class AdminUserPage(BaseModel):
    items: list[AdminUser]
    total: int
    page: int
    page_size: int


class TransferOwnershipRequest(BaseModel):
    new_owner_email: str = Field(..., min_length=3, max_length=255)


class TransferOwnershipResponse(BaseModel):
    id: UUID
    previous_owner_email: str
    owner_email: str


class AuditEntry(BaseModel):
    id: str
    user_email: str
    action: str
    resource_type: Optional[str] = None
    resource_id: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: Optional[str] = None


class AuditPage(BaseModel):
    items: list[AuditEntry]
    total: int
    page: int
    page_size: int
    actions: list[str]


class ClearEnvironmentRequest(BaseModel):
    confirm: str = Field(..., description='Must be exactly "CLEAR ALL"')


class ClearEnvironmentResponse(BaseModel):
    status: str
    cleared: list[str]
    warehouse: Optional[Any] = None


# --- Groups & permissions (superuser-managed authorization) ---


class GroupMemberIn(BaseModel):
    kind: Literal["email", "databricks_group", "idp_claim"]
    value: str


class GroupMemberOut(GroupMemberIn):
    id: str


class AdminGroupIn(BaseModel):
    name: str
    description: Optional[str] = None
    members: list[GroupMemberIn] = Field(default_factory=list)


class AdminGroupOut(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    members: list[GroupMemberOut] = Field(default_factory=list)
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class ResolverStatus(BaseModel):
    """Provenance of Databricks group membership lookups (admin banner)."""

    mode: Literal["databricks", "stub"]
    ttl_seconds: int
    cached_users: int
    errors: list[dict[str, Any]] = Field(default_factory=list)


class AdminGroupsResponse(BaseModel):
    items: list[AdminGroupOut]
    resolver: ResolverStatus


class ShareableGroup(BaseModel):
    """A group as a share target (``GET /api/groups``): the label only, never
    its members."""

    id: str
    name: str
    description: Optional[str] = None


class ShareableGroupsResponse(BaseModel):
    items: list[ShareableGroup]


class PermissionRuleIn(BaseModel):
    group_id: str
    effect: Literal["allow", "deny"]


class PermissionRuleOut(PermissionRuleIn):
    group_name: str


class AdminPermissionOut(BaseModel):
    id: str
    label: str
    description: str
    mode: Literal["everyone", "restricted"]
    rules: list[PermissionRuleOut] = Field(default_factory=list)
    # The mode with no rule written, and whether a superuser holds it anyway.
    default_mode: Literal["everyone", "restricted"] = "everyone"
    superuser_holds: bool = True


class AdminPermissionsResponse(BaseModel):
    items: list[AdminPermissionOut]
    resolver: ResolverStatus


class AdminPermissionUpdate(BaseModel):
    """Full replacement of one permission's mode and rules."""

    mode: Literal["everyone", "restricted"]
    rules: list[PermissionRuleIn] = Field(default_factory=list)


class GroupCacheRefreshRequest(BaseModel):
    email: Optional[str] = None  # None ⇒ drop every cached entry


class PermissionInspection(BaseModel):
    """Why a user can or cannot do each catalog action — the admin
    inspector's payload, produced by services.permissions.inspect_user."""

    email: str
    is_superuser: bool
    resolved_databricks_groups: list[str]
    resolution: dict[str, Any]
    # Claims from the identity layer (ExternalIdentity) and where they came
    # from: "request" | "persisted" | "expired" | "none".
    idp_claims: list[str] = []
    idp_claims_source: str = "none"
    idp_claims_seen_at: Optional[str] = None
    group_memberships: list[dict[str, Any]]
    permissions: list[dict[str, Any]]


# ---------------------------------------------------------------------------
# Investigations (docs/dev/plans/investigation/03-arquitetura.md §3.1)
# ---------------------------------------------------------------------------

CaseStatus = Literal["open", "analysis", "closed"]
WriteStatus = Literal["suggested", "confirmed", "rejected"]
AuthorKind = Literal["human", "agent"]


CASE_TYPE_SLUG = r"^[a-z][a-z0-9_]{0,49}$"
_ID = r"^[a-z][a-z0-9_]{0,59}$"


class CaseTypeOutcome(BaseModel):
    """A result the decision can record (06 §1)."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=_ID)
    label: str = Field(min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=500)
    closes_case: bool = True
    # Four eyes: the decision waits for another person to approve it.
    requires_review: bool = False


class CaseTypeAction(BaseModel):
    """What a decision may set in motion; each chosen action becomes a task."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=_ID)
    label: str = Field(min_length=1, max_length=120)
    due_hours: Optional[int] = Field(default=None, ge=1, le=24 * 366)


class CaseTypeField(BaseModel):
    """A structured field of the case, filterable in the queue."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=_ID)
    label: str = Field(min_length=1, max_length=120)
    type: Literal["text", "number", "money", "date", "datetime", "enum"] = "text"
    options: list[str] = Field(default_factory=list, max_length=100)
    required: bool = False
    # When a required field is asked for: a case opens from an alert before all
    # of it is known, so the default is "decision" (no decision or proposal
    # without it); "open" refuses to create the case without it.
    required_at: Literal["open", "decision"] = "decision"
    in_queue: bool = False
    # A date someone outside sets (a card network, a regulator, a contract): when the
    # case has it, the case is due then, whatever the SLA hours say.
    is_deadline: bool = False

    @model_validator(mode="after")
    def _enum_needs_options(self):
        if self.type == "enum" and not self.options:
            raise ValueError(f"enum field '{self.id}' needs options")
        if self.is_deadline and self.type not in ("date", "datetime"):
            raise ValueError(f"field '{self.id}' is a deadline, so it must be a date or a date and time")
        return self


class CaseTypeVocabularies(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roles: list[str] = Field(default_factory=list, max_length=200)
    tags: list[str] = Field(default_factory=list, max_length=200)
    link_attributes: list[str] = Field(default_factory=list, max_length=100)


class CaseTypeSla(BaseModel):
    """Hours of each phase, counted from the alert (else the occurrence, else the creation)."""

    model_config = ConfigDict(extra="forbid")
    open: Optional[int] = Field(default=None, ge=1, le=24 * 3660)
    analysis: Optional[int] = Field(default=None, ge=1, le=24 * 3660)


class CaseTypeStarterQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=255)
    language: Literal["sql", "cypher"] = "sql"
    query: str = Field(min_length=1, max_length=20_000)
    description: Optional[str] = Field(default=None, max_length=1000)
    parameters: list[TemplateParameter] = Field(default_factory=list, max_length=20)


class CaseTypeTraceDefaults(BaseModel):
    """What "Follow the money" starts with on a case of this type (06 §3c)."""

    model_config = ConfigDict(extra="forbid")
    max_hops: Optional[int] = Field(default=None, ge=1, le=20)
    max_dwell_hours: Optional[float] = Field(default=None, ge=0)
    min_amount: Optional[float] = Field(default=None, ge=0)
    allocation: Optional[Literal["fifo", "lifo", "proportional", "libr", "total"]] = None
    stop_types: Optional[list[str]] = Field(default=None, max_length=50)
    # Whether cases of this type offer the analysis: None shows it when the
    # case graph has edges with an amount (a log or an org chart has none).
    enabled: Optional[bool] = None


class CaseTypeAnalysisDefaults(BaseModel):
    model_config = ConfigDict(extra="forbid")
    trace: CaseTypeTraceDefaults = Field(default_factory=CaseTypeTraceDefaults)


class CaseTypeContext(BaseModel):
    """Where the data of this kind of case lives: a graph context and why."""

    model_config = ConfigDict(extra="forbid")
    id: UUID
    note: Optional[str] = Field(default=None, max_length=300)


class CaseTypeSpec(BaseModel):
    """An admin-defined kind of case (06 §1): its vocabulary, its decisions and
    actions, its fields, deadlines and what the agent reads first. Data, not code."""

    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=2000)
    vocabularies: CaseTypeVocabularies = Field(default_factory=CaseTypeVocabularies)
    # An entity may hold several confirmed roles (a company is borrower and guarantor).
    roles_multi: bool = False
    outcomes: list[CaseTypeOutcome] = Field(default_factory=list, max_length=50)
    actions: list[CaseTypeAction] = Field(default_factory=list, max_length=50)
    stages: list[str] = Field(default_factory=list, max_length=30)
    fields: list[CaseTypeField] = Field(default_factory=list, max_length=40)
    sla_hours: CaseTypeSla = Field(default_factory=CaseTypeSla)
    retention_years: Optional[int] = Field(default=None, ge=0, le=100)
    # Shown where the case is shared and decided (a confidentiality or tipping-off notice).
    notice: Optional[str] = Field(default=None, max_length=2000)
    agent_suggest_kinds: Optional[list[str]] = None
    # An agent may record a decision on these cases (not only propose one): it is
    # recorded as the agent's, for the person it acts for; four eyes still apply.
    agents_decide: bool = False
    playbook: Optional[str] = Field(default=None, max_length=100)
    # Copied into every new case as query items; the analysis bar lists them as detectors.
    starter_queries: list[CaseTypeStarterQuery] = Field(default_factory=list, max_length=20)
    # Slugs of org library docs of kind "template" the case offers first.
    report_templates: list[str] = Field(default_factory=list, max_length=20)
    # The graph contexts an analyst or an agent starts from on a case of this type.
    contexts: list[CaseTypeContext] = Field(default_factory=list, max_length=20)
    # What counts as the same entity across the case's material (a user, a host, a
    # merchant, a card): copied into every new case's settings, so two files that
    # name the same user give one node.
    identity_keys: list[IdentityKey] = Field(default_factory=list, max_length=30)
    analysis_defaults: CaseTypeAnalysisDefaults = Field(default_factory=CaseTypeAnalysisDefaults)

    @model_validator(mode="after")
    def _unique_ids_and_a_way_to_close(self):
        for name in ("outcomes", "actions", "fields"):
            ids = [x.id for x in getattr(self, name)]
            if len(ids) != len(set(ids)):
                raise ValueError(f"{name} ids must be unique")
        if self.outcomes and not any(o.closes_case for o in self.outcomes):
            raise ValueError("at least one outcome must close the case")
        if sum(f.is_deadline for f in self.fields) > 1:
            raise ValueError("only one field can be the deadline")
        return self


class CaseTypeResponse(CaseTypeSpec):
    slug: str
    builtin: bool = False
    updated_at: Optional[datetime] = None


class CaseSettings(BaseModel):
    """The typed part of a case's ``settings`` (the drawer of 05 §1, 06 §1):
    what the server runs is validated (identity keys' regexes included); other
    keys pass as they are."""

    model_config = ConfigDict(extra="allow")

    identity_keys: Optional[list[IdentityKey]] = Field(default=None, max_length=50)
    edge_semantics: Optional[dict[str, EdgeSemantics]] = Field(default=None, max_length=200)
    agent_suggest_kinds: Optional[list[str]] = Field(default=None, max_length=50)
    vocabularies: Optional[dict[str, Any]] = None

    @model_validator(mode="after")
    def _unique_keys(self) -> "CaseSettings":
        if self.identity_keys:
            _validate_identity_keys(self.identity_keys)
        return self


def _case_settings(value: dict[str, Any]) -> dict[str, Any]:
    """``settings`` checked by ``CaseSettings``, kept as the dict the case stores
    (only the keys sent; an identity key whole, as the browser reads it)."""
    settings = CaseSettings.model_validate(value)
    out = settings.model_dump(mode="json", exclude_unset=True)
    if settings.identity_keys is not None:
        out["identity_keys"] = [k.model_dump(mode="json") for k in settings.identity_keys]
    if settings.edge_semantics is not None:
        # The keys sent, normalized: a key left out falls back to the context's.
        sent = value["edge_semantics"]
        out["edge_semantics"] = {
            t: {k: v for k, v in sem.model_dump(mode="json").items() if k in (sent.get(t) or {})}
            for t, sem in settings.edge_semantics.items()
        }
    return out


class InvestigationCreate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "title": "Chargeback CB-4471-0912",
        "case_type": "chargeback_dispute",
        "fields": {"reason_code": "10.4", "amount": 1240.5, "network": "Visa"},
        "external_ref": "CB-4471-0912",
        "alert_at": "2026-10-19T09:30:00",
        "description": "Opened by the disputes queue; the same external_ref again returns this case.",
    }]})

    title: str = Field(min_length=1, max_length=255)
    description: Optional[str] = None
    case_type: str = Field(default="general", pattern=CASE_TYPE_SLUG)
    fields: dict[str, Any] = Field(default_factory=dict)
    # The id of the alert or ticket that opened the case: the same one again
    # returns the case the caller already reads (an agent may retry safely).
    external_ref: Optional[str] = Field(default=None, min_length=1, max_length=255)
    assignee_email: Optional[str] = Field(default=None, max_length=255)
    occurred_at: Optional[datetime] = None
    alert_at: Optional[datetime] = None
    # {open: hours, analysis: hours}; overrides the case type's
    sla_hours: Optional[dict[str, int]] = None
    tags: list[str] = Field(default_factory=list, max_length=50)
    settings: dict[str, Any] = Field(default_factory=dict)

    @field_validator("settings")
    @classmethod
    def _settings(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _case_settings(value)


class InvestigationUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=255)
    description: Optional[str] = None
    case_type: Optional[str] = Field(default=None, pattern=CASE_TYPE_SLUG)
    # Merged into the case's fields; a null value removes one.
    fields: Optional[dict[str, Any]] = None
    # "closed" is reached only through a decision that closes the case (06 §1)
    # and left only through reopen; PATCH moves between open and analysis.
    status: Optional[Literal["open", "analysis"]] = None
    # One of the case type's stages (free labels, no rules), or null.
    stage: Optional[str] = Field(default=None, max_length=100)
    assignee_email: Optional[str] = Field(default=None, max_length=255)
    occurred_at: Optional[datetime] = None
    alert_at: Optional[datetime] = None
    sla_hours: Optional[dict[str, int]] = None
    tags: Optional[list[str]] = Field(default=None, max_length=50)
    settings: Optional[dict[str, Any]] = None
    state: Optional[dict[str, Any]] = None

    @field_validator("settings")
    @classmethod
    def _settings(cls, value: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
        return None if value is None else _case_settings(value)


class InvestigationShareRequest(BaseModel):
    email: str
    role: Literal["reader", "editor"] = "reader"


class InvestigationShareOut(BaseModel):
    email: str
    role: str


class InvestigationResponse(BaseModel):
    id: UUID
    title: str
    description: Optional[str] = None
    case_type: str = "general"
    fields: dict[str, Any] = Field(default_factory=dict)
    external_ref: Optional[str] = None
    status: str
    owner_email: str
    assignee_email: Optional[str] = None
    occurred_at: Optional[datetime] = None
    alert_at: Optional[datetime] = None
    sla_hours: Optional[dict[str, int]] = None
    # {phase, due_at, hours_left, days_left, total_hours, urgent, overdue}; None
    # without an SLA or once closed
    deadline: Optional[dict[str, Any]] = None
    stage: Optional[str] = None
    # Every decision, oldest first (06 §1): append-only, each with its own hash.
    decisions: list[dict[str, Any]] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    settings: dict[str, Any] = Field(default_factory=dict)
    state: dict[str, Any] = Field(default_factory=dict)
    decision: Optional[dict[str, Any]] = None
    frozen_hash: Optional[str] = None
    frozen_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    shared_with: list[InvestigationShareOut] = Field(default_factory=list)
    has_write_access: bool = False
    can_manage: bool = False
    # Required fields of the type not filled yet ([{id, label}]): no decision without them.
    missing_fields: list[dict[str, str]] = Field(default_factory=list)
    # Only on the list (the queue); None on single-case responses.
    item_count: Optional[int] = None
    suggested_count: Optional[int] = None


class InvestigationPage(BaseModel):
    """A page of the queue: ``total`` matches the filters, ``counts`` are over
    every case the caller reads (the counter cards)."""

    items: list[InvestigationResponse]
    total: int
    limit: int
    offset: int
    counts: dict[str, int] = Field(default_factory=dict)


class InvestigationEventCreate(BaseModel):
    kind: str = Field(min_length=1, max_length=50)
    payload: dict[str, Any] = Field(default_factory=dict)


class InvestigationEventResponse(BaseModel):
    id: UUID
    at: datetime
    actor_email: str
    actor_kind: AuthorKind = "human"
    agent_token_id: Optional[UUID] = None
    agent_name: Optional[str] = None
    kind: str
    payload: dict[str, Any] = Field(default_factory=dict)


class DecisionEvidence(BaseModel):
    item_id: UUID
    version: int = Field(ge=1)


class DecisionTask(BaseModel):
    """A follow-up the decision sets in motion: one of the type's ``actions``
    (its label is the title) or a free one with a ``title``."""

    action: Optional[str] = Field(default=None, max_length=60)
    title: Optional[str] = Field(default=None, max_length=255)
    assignee: Optional[str] = Field(default=None, max_length=255)
    assignee_kind: Literal["human", "agent"] = "human"
    agent_name: Optional[str] = Field(default=None, max_length=100)
    due_at: Optional[datetime] = None

    @model_validator(mode="after")
    def _action_or_title(self):
        if not self.action and not (self.title or "").strip():
            raise ValueError("a task names a catalog action or has a title")
        return self


class InvestigationDecisionCreate(BaseModel):
    """06 §1: one of the case type's outcomes (or a free one when the type has
    none), on the whole case or on some entities, with its rationale, the pinned
    evidence it rests on and the follow-up tasks it sets in motion."""

    model_config = ConfigDict(json_schema_extra={"examples": [
        {
            "outcome": "offboard",
            "targets": ["Merchant:M0009876"],
            "tasks": [{"action": "hold_settlements"}, {"title": "Report to the card network", "assignee_kind": "agent", "agent_name": "claude"}],
            "rationale": "Bust-out pattern: volume x8 in two weeks, then chargebacks (E1, E2).",
            "reviewer_email": "risk.lead@example.com",
        },
        {"outcome_label": "Close as a false positive", "closes_case": True, "rationale": "Same customer, two devices (E1)."},
    ]})

    outcome: Optional[str] = Field(default=None, max_length=60)
    # A type without outcomes (General): the decision names itself and says whether it closes the case.
    outcome_label: Optional[str] = Field(default=None, max_length=255)
    closes_case: Optional[bool] = None
    targets: list[str] = Field(default_factory=list, max_length=500)
    tasks: list[DecisionTask] = Field(default_factory=list, max_length=50)
    rationale: str = Field(min_length=1, max_length=10000)
    # The pinned versions it rests on; every pinned version when omitted.
    evidence: Optional[list[DecisionEvidence]] = Field(default=None, max_length=500)
    # The four-eyes reviewer; anyone else with write access when omitted.
    reviewer_email: Optional[str] = Field(default=None, max_length=255)
    # The agent's draft (a decision_proposal annotation) this decision takes up.
    proposal_id: Optional[UUID] = None


class DecisionReview(BaseModel):
    approve: bool
    note: Optional[str] = Field(default=None, max_length=2000)


# Case items (05 §1)
ItemKind = Literal["graph", "table", "query", "document", "note"]


class CaseQuerySpec(BaseModel):
    """A saved query of the case: text with ``:name`` parameters declared like a
    query template's, run against ``context_id`` for a table or a graph."""

    text: str = Field(min_length=1, max_length=100_000)
    language: Literal["sql", "cypher"] = "sql"
    parameters: list[TemplateParameter] = Field(default_factory=list, max_length=50)
    output: Literal["table", "graph"] = "table"


class CaseViewFilters(BaseModel):
    """The canvas filter chips of a saved view: item ids, roles, tags, group
    annotation ids, node types and a time window [start, end] in epoch ms."""

    model_config = ConfigDict(extra="forbid")
    sources: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    groups: list[str] = Field(default_factory=list)
    types: list[str] = Field(default_factory=list)
    window: Optional[list[float]] = Field(default=None, min_length=2, max_length=2)


class CaseViewIsolation(BaseModel):
    """"Show only" on a saved view, as a rule (never node ids) so it re-applies
    to the graph as it is when the view is opened: communities or clusters by
    id, or the nodes whose ``field`` (a property, ``node_type`` or
    ``metric:<ref>``) equals ``value`` (``mode='same'``) or is set (``'has'``)."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["community", "cluster", "value"]
    label: str = Field(max_length=200)
    ids: Optional[list[Union[int, str]]] = Field(default=None, max_length=10_000)
    field: Optional[str] = Field(default=None, max_length=200)
    value: Optional[str] = Field(default=None, max_length=2000)
    mode: Optional[Literal["same", "has"]] = None


class CaseViewContent(BaseModel):
    """``graph/view`` content (06 P8, A5): how the canvas looks, never data."""

    model_config = ConfigDict(extra="forbid")
    filters: CaseViewFilters = Field(default_factory=CaseViewFilters)
    layout: str = Field(default="force", max_length=40)
    groups_closed: list[str] = Field(default_factory=list)
    canvas_items: Optional[Union[Literal["all"], list[str]]] = Field(
        default=None, description="The graphs on the canvas when the view was saved: item ids, or 'all'."
    )
    isolation: Optional[CaseViewIsolation] = Field(
        default=None, description="'Show only': a community, cluster or same-value rule; null shows every node."
    )


class GraphContentNode(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: Union[str, int]
    type: Optional[str] = None
    properties: dict[str, Any] = Field(default_factory=dict)


class GraphContentEdge(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: Optional[Union[str, int]] = None
    source: Union[str, int]
    target: Union[str, int]
    type: Optional[str] = None
    properties: dict[str, Any] = Field(default_factory=dict)


class GraphSketchContent(BaseModel):
    """``graph/sketch`` content (BYOD-2): nodes and edges drawn by hand in a case. Ids
    are the case's unified ids (``unified: true``). A node already on the canvas is
    present as a stub (its id and type, no properties) so an edge can reach it; it
    then counts this item among its sources."""

    model_config = ConfigDict(extra="forbid")
    unified: Literal[True] = True
    nodes: list[GraphContentNode] = Field(default_factory=list, max_length=5000)
    edges: list[GraphContentEdge] = Field(default_factory=list, max_length=20000)
    # How the case shows it (a style-preset block plus ``focus_node_id``), frozen with the content.
    style: Optional[GraphLook] = None

    @model_validator(mode="after")
    def _typed_and_joined(self):
        untyped = next((n for n in self.nodes if not (n.type or "").strip()), None)
        if untyped is not None:
            raise ValueError(f"node {untyped.id} needs a type")
        ids = {str(n.id) for n in self.nodes}
        for e in self.edges:
            if e.id is None or not (e.type or "").strip():
                raise ValueError(f"edge {e.id or e.source} needs an id and a type")
            if str(e.source) not in ids or str(e.target) not in ids:
                raise ValueError(f"edge {e.id} joins a node that is not in the sketch")
        return self


class GraphSelectionContent(BaseModel):
    """``graph/selection`` content (06 P8, A5): nodes and the edges among them;
    ``unified: true`` when the ids are the case's unified ids."""

    model_config = ConfigDict(extra="allow")
    nodes: list[GraphContentNode] = Field(min_length=1)
    edges: list[GraphContentEdge] = Field(default_factory=list)
    unified: bool = False
    # How the case shows it (a style-preset block plus ``focus_node_id``), frozen with the content.
    style: Optional[GraphLook] = None

    @model_validator(mode="after")
    def _edges_join_nodes(self):
        ids = {str(n.id) for n in self.nodes}
        loose = [e for e in self.edges if str(e.source) not in ids or str(e.target) not in ids]
        if loose:
            raise ValueError(f"edge {loose[0].id or loose[0].source} joins a node that is not in the selection")
        return self


class TableChartSpec(BaseModel):
    """A table seen as a chart (06 §2b AQ2): ``x`` and ``series`` name its columns."""

    model_config = ConfigDict(extra="forbid")
    type: Literal["line", "bar"] = "line"
    x: str = Field(min_length=1, max_length=200)
    series: list[str] = Field(min_length=1, max_length=8)


class ItemState(BaseModel):
    """How an item is shown (view only, never a version)."""

    model_config = ConfigDict(extra="forbid")
    chart: Optional[TableChartSpec] = None
    # A graph item's look (06 §2b): the style-preset block plus ``focus_node_id``; it wins over
    # the exploration's state or the frozen content's ``style``.
    look: Optional[GraphLook] = None


class SourceRef(BaseModel):
    """A version of another item of the case; the current one when ``version`` is omitted."""

    item_id: UUID
    version: Optional[int] = Field(default=None, ge=0)


class OutdatedSource(BaseModel):
    item_id: UUID
    title: str
    #: What the item was made from, and what the source is at now.
    version: int
    current_version: int


class ItemCreate(BaseModel):
    kind: ItemKind
    subkind: str = Field(min_length=1, max_length=30)
    title: Optional[str] = Field(default=None, max_length=255)
    description: Optional[str] = Field(default=None, max_length=10_000)
    tags: list[str] = Field(default_factory=list, max_length=50)
    provenance: dict[str, Any] = Field(default_factory=dict)
    exploration_id: Optional[UUID] = None
    context_id: Optional[UUID] = None
    query: Optional[CaseQuerySpec] = None
    mapping: Optional[dict[str, Any]] = None
    anchor: Optional[dict[str, Any]] = None
    state: Optional[ItemState] = None
    # Version 1: text (markdown, notes, csv) or JSON (snapshots, results)
    content: Optional[str] = Field(default=None, max_length=4_000_000)
    content_json: Optional[Any] = None
    # What version 1 was made from
    based_on: list[SourceRef] = Field(default_factory=list, max_length=200)


class ItemUpdate(BaseModel):
    title: Optional[str] = Field(default=None, max_length=255)
    description: Optional[str] = Field(default=None, max_length=10_000)
    tags: Optional[list[str]] = Field(default=None, max_length=50)
    mapping: Optional[dict[str, Any]] = None
    query: Optional[CaseQuerySpec] = None
    anchor: Optional[dict[str, Any]] = None
    state: Optional[ItemState] = None
    position: Optional[int] = Field(default=None, ge=0)


class ItemVersionCreate(BaseModel):
    content: Optional[str] = Field(default=None, max_length=4_000_000)
    content_json: Optional[Any] = None
    based_on: list[SourceRef] = Field(default_factory=list, max_length=200)
    # The version the writer read: 409 ITEM_CHANGED when it is no longer the current one
    expected_version: Optional[int] = Field(default=None, ge=0)


class ItemVersionResponse(BaseModel):
    id: UUID
    item_id: UUID
    version: int
    sha256: str
    size_bytes: int
    content_type: str
    has_text: bool = False
    run: Optional[dict[str, Any]] = None
    created_by: str
    author_kind: AuthorKind = "human"
    agent_token_id: Optional[UUID] = None
    agent_name: Optional[str] = None
    based_on: list[SourceRef] = Field(default_factory=list)
    # A person said the version still holds against these newer sources
    checked_sources: list[dict[str, Any]] = Field(default_factory=list)
    created_at: Optional[datetime] = None
    pinned_at: Optional[datetime] = None
    pinned_by: Optional[str] = None
    pin_label: Optional[str] = None


class ItemResponse(BaseModel):
    id: UUID
    kind: str
    subkind: str
    title: str
    description: Optional[str] = None
    tags: list[str] = Field(default_factory=list)
    status: WriteStatus = "confirmed"
    author_kind: AuthorKind = "human"
    author_email: str
    agent_token_id: Optional[UUID] = None
    agent_name: Optional[str] = None
    provenance: dict[str, Any] = Field(default_factory=dict)
    exploration_id: Optional[UUID] = None
    context_id: Optional[UUID] = None
    query: Optional[dict[str, Any]] = None
    mapping: Optional[dict[str, Any]] = None
    anchor: Optional[dict[str, Any]] = None
    state: Optional[dict[str, Any]] = None
    current_version: int = 0
    position: int = 0
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    deleted_at: Optional[datetime] = None
    # False when the item's graph context is not readable by the caller
    accessible: bool = True
    latest: Optional[ItemVersionResponse] = None
    # Sources of the latest version that have a newer version now
    outdated_sources: list[OutdatedSource] = Field(default_factory=list)
    pinned: list[ItemVersionResponse] = Field(default_factory=list)


class ItemSearchHit(ItemResponse):
    match: Literal["title", "text"]
    snippet: Optional[str] = None


class ItemPinRequest(BaseModel):
    version: Optional[int] = Field(default=None, ge=1)
    label: Optional[str] = Field(default=None, max_length=255)


class ItemRunRequest(BaseModel):
    parameters: dict[str, Any] = Field(default_factory=dict)
    row_limit: int = Field(default=1000, ge=1, le=100000)


class TableJoinRequest(BaseModel):
    """Join two or more table items by ``key_column`` (the first shared column when omitted)."""

    item_ids: list[UUID] = Field(min_length=2, max_length=20)
    key_column: Optional[str] = Field(default=None, max_length=200)
    title: Optional[str] = Field(default=None, max_length=255)


class TableSide(BaseModel):
    item_id: UUID
    version: Optional[int] = Field(default=None, ge=1)


class TableCompareRequest(BaseModel):
    """Two tables, or two runs of one query (same ``item_id``, two ``version``s)."""

    left: TableSide
    right: TableSide
    key_column: Optional[str] = Field(default=None, max_length=200)


class TablePromoteRequest(BaseModel):
    """``as = enrichment`` (key_column, match_node_types, match_source, key_digits) or
    ``as = graph`` (source_column, target_column, source_type, target_type, edge_type,
    normalize, amount_prop, time_prop); options missing fall back to the first columns."""

    item_ids: list[UUID] = Field(min_length=1, max_length=50)
    as_: Literal["graph", "enrichment"] = Field(alias="as")
    options: dict[str, Any] = Field(default_factory=dict)
    model_config = ConfigDict(populate_by_name=True)


class ItemTextResponse(BaseModel):
    text: Optional[str] = None
    version: ItemVersionResponse


class BriefUpdate(BaseModel):
    text: str = Field(max_length=1_000_000)
    expected_version: Optional[int] = Field(default=None, ge=0)
    based_on: list[SourceRef] = Field(default_factory=list, max_length=200)


class BriefResponse(BaseModel):
    item: Optional[ItemResponse] = None
    text: str = ""


# Annotations (05 §1)
AnnotationKind = Literal[
    "role", "tag", "group", "same_as", "hypothesis", "hypothesis_status", "status_change", "task",
    "decision_proposal",
]


class AnnotationCreate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [
        {"kind": "role", "targets": ["Account:4471-0"], "value": {"role": "mule"}, "reason": "forwards within minutes"},
        {"kind": "task", "targets": [], "value": {"title": "Pull 90 days of statements", "assignee_kind": "agent", "agent_name": "claude", "due_at": "2026-10-21T18:00:00"}},
    ]})

    kind: AnnotationKind
    targets: list[str] = Field(default_factory=list, max_length=5000)
    value: dict[str, Any] = Field(default_factory=dict)
    reason: Optional[str] = Field(default=None, max_length=2000)


class AnnotationUpdate(BaseModel):
    targets: Optional[list[str]] = Field(default=None, max_length=5000)
    value: Optional[dict[str, Any]] = None
    reason: Optional[str] = Field(default=None, max_length=2000)


class AnnotationResponse(BaseModel):
    id: UUID
    kind: str
    targets: list[Any] = Field(default_factory=list)
    value: dict[str, Any] = Field(default_factory=dict)
    reason: Optional[str] = None
    status: WriteStatus = "confirmed"
    author_kind: AuthorKind = "human"
    author_email: str
    agent_token_id: Optional[UUID] = None
    agent_name: Optional[str] = None
    confirmed_by: Optional[str] = None
    confirmed_at: Optional[datetime] = None
    created_at: Optional[datetime] = None


class TaskClaim(BaseModel):
    """``POST …/annotations/{id}/claim``: how long the agent holds the task; 0 lets it go."""

    minutes: int = Field(default=30, ge=0, le=240)


class AnnotationStatusBulk(BaseModel):
    """``POST …/annotations/status``: confirm or reject several suggestions at once."""

    ids: list[UUID] = Field(min_length=1, max_length=500)
    status: Literal["confirmed", "rejected"]


class AnnotationStatusBulkResponse(BaseModel):
    applied: list[AnnotationResponse]
    #: Ids no longer suggested (someone decided them meanwhile): left as they are.
    skipped: list[UUID] = Field(default_factory=list)


class ReportCreate(BaseModel):
    """``POST …/reports``: render an org library template into a markdown document."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"template": "offboarding-memo"}]})

    template: str = Field(min_length=1, max_length=100)
    title: Optional[str] = Field(default=None, max_length=255)


class EntityCaseDecision(BaseModel):
    id: str
    outcome_label: str
    decided_at: str
    review: Optional[str] = None
    closes_case: bool = False


class EntityCase(BaseModel):
    """A case where an entity is present or of interest (06 P7)."""

    investigation_id: UUID
    title: str
    status: str
    case_type: str
    case_type_label: str
    updated_at: Optional[datetime] = None
    present: bool
    label: Optional[str] = None
    node_type: Optional[str] = None
    roles: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    groups: list[str] = Field(default_factory=list)
    tasks: list[str] = Field(default_factory=list)
    decisions: list[EntityCaseDecision] = Field(default_factory=list)


class TaskResponse(AnnotationResponse):
    """A task with its case (``GET /api/investigations/tasks``)."""

    investigation_id: UUID
    case_title: str
    case_status: str
    overdue: bool = False


class MessageAuthor(BaseModel):
    author_kind: AuthorKind = "human"
    author_email: str
    agent_name: Optional[str] = None


class Position(MessageAuthor):
    """The latest stance of one author on something (on a version, for an item)."""

    stance: Literal["agree", "disagree"]
    text: str
    item_version: Optional[int] = None
    at: datetime
    thread_id: str


class CaseMessage(MessageAuthor):
    id: str
    #: The message it answers; null for the first.
    parent: Optional[str] = None
    text: str
    at: datetime
    #: `suggested`: an agent relayed what its person said; that person confirms it.
    status: WriteStatus = "confirmed"
    stance: Optional[Literal["agree", "disagree"]] = None
    item_version: Optional[int] = None
    to_kind: Optional[AuthorKind] = None
    to: Optional[str] = None
    relayed: bool = False


class WaitingFor(BaseModel):
    kind: AuthorKind
    #: An e-mail, an agent's name, or null for any agent.
    who: Optional[str] = None
    #: The person that agent acts for, when it is known.
    for_: Optional[str] = Field(default=None, alias="for")
    model_config = ConfigDict(populate_by_name=True)
    since: datetime
    answered: bool = False
    #: When the agent it waits for was shown it.
    read_at: Optional[datetime] = None


class CaseThread(BaseModel):
    id: str
    title: Optional[str] = None
    #: An item, an annotation or an entity of the case; null for the case itself.
    target: Optional[str] = None
    state: Literal["open", "resolved"] = "open"
    resolved_by: Optional[MessageAuthor] = None
    resolved_at: Optional[datetime] = None
    waiting_for: Optional[WaitingFor] = None
    messages: list[CaseMessage]
    last_at: datetime


class MessageCreate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [
        {"title": "Refund of 12 Mar", "text": "Can the bank confirm the refund?", "target": "3f0c7a52-8f0e-4a55-9a53-0d6f1f2b7c11", "to": "ana@example.com"},
        {"text": "The refund of 12 Mar is missing", "target": "3f0c7a52-8f0e-4a55-9a53-0d6f1f2b7c11", "stance": "disagree", "item_version": 1},
    ]})

    text: str = Field(min_length=1, max_length=4000)
    #: What a new thread is about, in a few words; people read the list by it.
    title: Optional[str] = Field(default=None, max_length=120)
    target: Optional[str] = Field(default=None, max_length=512)
    reply_to: Optional[UUID] = None
    #: An e-mail, an agent's name, `agents` (any agent) or `person` (the one an agent acts for).
    to: Optional[str] = Field(default=None, max_length=255)
    stance: Optional[Literal["agree", "disagree"]] = None
    #: The version of the item the stance is about, as you read it (409 when it moved on); an agent must give it.
    item_version: Optional[int] = Field(default=None, ge=1)
    #: An agent answering with what the person it acts for told it outside the app.
    relayed: bool = False
    resolve: bool = False


class SourcesCheck(BaseModel):
    """The versions of the sources the person looked at: 409 when one moved on meanwhile."""

    sources: list[SourceRef] = Field(default_factory=list, max_length=200)


class MessageHit(MessageAuthor):
    """A message found by its text or its thread's title."""

    investigation_id: UUID
    case_title: str
    thread_id: str
    message_id: str
    title: str
    state: Literal["open", "resolved"] = "open"
    target: Optional[str] = None
    at: datetime
    status: WriteStatus = "confirmed"
    snippet: str


class MessageSearchResponse(BaseModel):
    hits: list[MessageHit]
    #: There are more after these: ask with a higher ``offset``.
    more: bool = False


class ThreadState(BaseModel):
    state: Literal["open", "resolved"]


class InboxNeed(BaseModel):
    type: Literal[
        "disagreement", "question", "relayed", "answer", "task", "decision_proposal", "outdated", "suggestions"
    ]
    id: str
    text: Optional[str] = None
    at: Optional[datetime] = None
    due_at: Optional[str] = None
    overdue: bool = False
    claimed_by: Optional[dict[str, Any]] = None
    sources: list[OutdatedSource] = Field(default_factory=list)
    thread_id: Optional[str] = None
    target: Optional[str] = None
    item_id: Optional[str] = None
    #: Who said it, and the question an answer answers.
    from_: Optional[str] = Field(default=None, alias="from")
    about: Optional[str] = None
    positions: list[Position] = Field(default_factory=list)
    #: The annotation agents disagree about.
    annotation: Optional[dict[str, Any]] = None

    model_config = ConfigDict(populate_by_name=True)


class InboxEntry(InboxNeed):
    investigation_id: UUID
    case_title: str


class CaseAgent(BaseModel):
    name: Optional[str] = None
    for_: str = Field(alias="for")
    versions: int = 0
    last_at: datetime
    #: The task it holds now: `{task_id, title, until}`.
    working: Optional[dict[str, Any]] = None

    model_config = ConfigDict(populate_by_name=True)


class ItemChange(MessageAuthor):
    item_id: str
    title: str
    from_version: Optional[int] = None
    to_version: int
    at: datetime


class CollaborationResponse(BaseModel):
    """``GET /api/investigations/{id}/collaboration``."""

    needs_you: list[InboxNeed]
    agents: list[CaseAgent]
    changes: list[ItemChange]


class InboxResponse(BaseModel):
    """``GET /api/investigations/inbox``."""

    for_you: list[InboxEntry]
    #: Only for an agent: what waits for the person it acts for.
    for_your_person: list[InboxEntry]


class FileEnrichmentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    delimiter: str = Field(default=",", min_length=1, max_length=1)
    header: bool = True
    columns: list[str] = Field(default_factory=list, max_length=200)
    encoding: Optional[str] = Field(default=None, max_length=20)


class EnrichmentEdgeKey(BaseModel):
    """How an enrichment file's rows find edges: by the edge id (``key_column``)
    or by its two endpoints (node ids, normalized like the key) and, optionally,
    its relationship type. Endpoint rows match either direction."""

    model_config = ConfigDict(extra="forbid")
    by: Literal["edge_id", "endpoints"] = "edge_id"
    source_column: Optional[str] = Field(default=None, min_length=1, max_length=200)
    target_column: Optional[str] = Field(default=None, min_length=1, max_length=200)
    type_column: Optional[str] = Field(default=None, min_length=1, max_length=200)

    @model_validator(mode="after")
    def _endpoints_named(self) -> "EnrichmentEdgeKey":
        if self.by == "endpoints" and not (self.source_column and self.target_column):
            raise ValueError("edge_key by endpoints needs source_column and target_column")
        return self


class FileEnrichmentSpec(BaseModel):
    """How a file's rows add properties to the nodes (or edges) of a graph: in a
    case, a ``table`` item with ``mapping.as = enrichment``; in an exploration, an
    entry of its overlay. Rows are keyed by ``key_column`` (normalized with
    ``normalize``, then cut to the first ``key_digits`` digits when set); a node of
    ``match_node_types`` (empty or ``*`` = every type) matches by its id or a
    property. A value already on the node wins unless ``overwrite``; the losing
    value is recorded as a conflict. Edges match by ``edge_key``."""

    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    kind: Literal["enrichment"] = "enrichment"
    name: str = Field(min_length=1, max_length=100)
    input: FileEnrichmentInput = Field(default_factory=FileEnrichmentInput)
    target: Literal["nodes", "edges"] = "nodes"
    key_column: Optional[str] = Field(default=None, min_length=1, max_length=200)
    columns: list[str] = Field(min_length=1, max_length=50)
    match_node_types: list[str] = Field(default_factory=lambda: ["*"], max_length=20)
    match_source: Union[Literal["node_id"], PropRef] = "node_id"
    match_edge_types: list[str] = Field(default_factory=lambda: ["*"], max_length=20)
    edge_key: Optional[EnrichmentEdgeKey] = None
    normalize: IdentityNormalize = "none"
    key_digits: Optional[int] = Field(default=None, ge=1, le=20)
    overwrite: bool = False

    @model_validator(mode="after")
    def _columns_known(self) -> "FileEnrichmentSpec":
        by_endpoints = self.target == "edges" and self.edge_key is not None and self.edge_key.by == "endpoints"
        if not by_endpoints and not self.key_column:
            raise ValueError("key_column is required")
        if self.normalize == "regex":
            raise ValueError("normalize 'regex' needs a pattern; use an identity key instead")
        keys = (
            [self.edge_key.source_column, self.edge_key.target_column, self.edge_key.type_column]
            if by_endpoints
            else [self.key_column]
        )
        if not self.input.header:
            known = set(self.input.columns)
            missing = [c for c in [*keys, *self.columns] if c and c not in known]
            if missing:
                raise ValueError(f"column '{missing[0]}' is not in input.columns")
        return self


# The exploration layer (defined with the exploration schemas) embeds this spec.
OverlayEnrichment.model_rebuild()
GraphOverlay.model_rebuild()


# ---------------------------------------------------------------------------
# Server analyses on the case graph (F3.8, services/trace.py and paths.py)
# ---------------------------------------------------------------------------

TimeValue: TypeAlias = Union[int, float, str]  # epoch s/ms, ISO or dd/mm/yyyy hh:mm


class TraceRequest(BaseModel):
    """Seed = ``seed_edge_ids`` or the outgoing (forward) / incoming (backward)
    edges of ``seed_node``. Defaults are the T5 ones (README Q4)."""

    seed_edge_ids: list[str] = Field(default_factory=list, max_length=1000)
    seed_node: Optional[str] = None
    direction: Literal["forward", "backward"] = "forward"
    # Default: fifo forward, lifo backward.
    allocation: Optional[Literal["fifo", "lifo", "proportional", "libr", "total"]] = None
    max_hops: int = Field(3, ge=1, le=20)
    max_dwell_hours: Optional[float] = Field(24, ge=0)  # null or 0 = no limit
    min_amount: float = Field(0, ge=0)
    # [start, end]; default seed → +Δ (backward −Δ → seed).
    window: Optional[list[TimeValue]] = Field(None, min_length=2, max_length=2)
    stop_types: Optional[list[str]] = None  # node types where the flow stops; default: the types where value only ends
    stop_nodes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self):
        if bool(self.seed_edge_ids) == (self.seed_node is not None):
            raise ValueError("Give exactly one of seed_edge_ids or seed_node")
        if self.direction == "backward" and self.allocation in ("fifo", "libr"):
            raise ValueError("Backward traces use lifo, proportional or total")
        return self


class PathsRequest(BaseModel):
    source: str
    target: str
    mode: Literal["shortest", "weighted", "k-shortest", "earliest"] = "shortest"
    directed: bool = True  # earliest always follows direction and time
    weight: Literal["hops", "inverse-amount"] = "hops"
    k: int = Field(3, ge=1, le=10)
    t0: Optional[TimeValue] = None  # earliest: departure at the source
    max_dwell_hours: Optional[float] = Field(None, ge=0)  # earliest: Δ at intermediate nodes


class EntityResolutionRequest(BaseModel):
    """Blocking attributes and name properties of ``/analysis/er``; the
    defaults of ``services/entity_resolution.py`` when omitted."""

    block_on: Optional[list[str]] = Field(default=None, max_length=20)
    name_keys: Optional[list[str]] = Field(default=None, max_length=20)


# ---------------------------------------------------------------------------
# Agent tokens (03-arquitetura §8.2)
# ---------------------------------------------------------------------------

class AgentTokenCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    expires_in_days: int = Field(default=30, ge=1)
    # "user": every case the owner reads; "case": only investigation_ids;
    # "author": as user, plus creating contexts and proposing case types and
    # library docs as drafts (needs agent.author, granted to a group)
    scope: Literal["user", "case", "author"] = "user"
    investigation_ids: list[UUID] = Field(default_factory=list)

    @model_validator(mode="after")
    def _case_scope_needs_ids(self):
        if self.scope == "case" and not self.investigation_ids:
            raise ValueError("a case-scoped token needs at least one investigation_id")
        return self


class AgentTokenResponse(BaseModel):
    id: UUID
    owner_email: str
    name: str
    scope: str = "user"
    investigation_ids: list[str] = Field(default_factory=list)
    created_at: datetime
    expires_at: datetime
    revoked_at: Optional[datetime] = None
    last_used_at: Optional[datetime] = None
    active: bool
    # "manual" (minted here) or "oauth" (an MCP client approved on the consent page)
    kind: str = "manual"
    client_id: Optional[str] = None
    # The program behind an OAuth connection, whatever the person named the agent
    program: Optional[str] = None


class AgentTokenCreated(AgentTokenResponse):
    token: str  # shown once; only its sha256 is stored


# ---------------------------------------------------------------------------
# Org library (05 §6): superusers write, everyone reads
# ---------------------------------------------------------------------------

class OrgLibraryDoc(BaseModel):
    slug: str
    title: str
    kind: str = "playbook"
    body: str
    updated_at: Optional[datetime] = None
    seeded: bool = False  # the built-in playbook, not yet edited


class OrgLibraryDocCreate(BaseModel):
    slug: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9_-]+$")
    title: str = Field(min_length=1, max_length=255)
    # template: a report with {{placeholders}}; mapping: a file mapping as JSON ({as, spec}).
    kind: Literal["playbook", "template", "mapping"] = "playbook"
    body: str = Field(max_length=200_000)


class OrgLibraryDocUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    kind: Literal["playbook", "template", "mapping"] = "playbook"
    body: str = Field(max_length=200_000)
