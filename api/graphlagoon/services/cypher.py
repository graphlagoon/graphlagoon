"""OpenCypher to SQL transpiler service using gsql2rsql."""

import re
from typing import Optional

from gsql2rsql.parser.opencypher_parser import OpenCypherParser
from gsql2rsql.planner.logical_plan import LogicalPlan
from gsql2rsql.planner.pass_manager import optimize_plan
from gsql2rsql import ProceduralBFSOptimizations
from gsql2rsql.renderer.sql_renderer import SQLRenderer
from gsql2rsql.common.exceptions import TranspilerBindingException
from gsql2rsql.common.schema import NodeSchema, EdgeSchema, EntityProperty
from gsql2rsql.renderer.schema_provider import (
    SimpleSQLSchemaProvider,
    SQLTableDescriptor,
)

from graphlagoon.db.models import GraphContext as GraphContextModel
from graphlagoon.services.graph_operations import (
    DEFAULT_NODE_TYPE,
    DEFAULT_RELATIONSHIP_TYPE,
    resolve_node_table,
)


def spark_type_to_python_type(spark_type: str) -> type:
    """Convert Spark SQL type to Python type for gsql2rsql."""
    spark_type_lower = spark_type.lower()

    if spark_type_lower in ("string", "varchar", "char", "text"):
        return str
    elif spark_type_lower in (
        "int",
        "integer",
        "bigint",
        "smallint",
        "tinyint",
        "long",
    ):
        return int
    elif spark_type_lower in ("float", "double", "decimal", "numeric", "real"):
        return float
    elif spark_type_lower in ("boolean", "bool"):
        return bool
    else:
        return str


def build_schema_provider(context: GraphContextModel) -> SimpleSQLSchemaProvider:
    """
    Build a SimpleSQLSchemaProvider from a GraphContext.

    Creates NodeSchema for each node_type and EdgeSchema for each
    (source_type, edge_type, sink_type) combination.
    """
    schema = SimpleSQLSchemaProvider()

    # Extract structure info
    node_struct = context.node_structure or {}
    edge_struct = context.edge_structure or {}

    node_id_col = node_struct.get("node_id_col", "node_id")
    # "" (frontend "None" option) means the table has no such column — for
    # the type columns this collapses the schema to a single constant
    # label/relationship type, matching the read-path constants.
    node_type_col = node_struct.get("node_type_col", "node_type") or None

    src_col = edge_struct.get("src_col", "src")
    dst_col = edge_struct.get("dst_col", "dst")
    relationship_type_col = (
        edge_struct.get("relationship_type_col", "relationship_type") or None
    )
    edge_id_col = edge_struct.get("edge_id_col", "edge_id") or None

    # Convert property columns to dict {name: type}
    extra_node_attrs: dict[str, type] = {}
    for prop in context.node_properties or []:
        prop_name = (
            prop.get("name") if isinstance(prop, dict) else getattr(prop, "name", None)
        )
        prop_type = (
            prop.get("data_type", "string")
            if isinstance(prop, dict)
            else getattr(prop, "data_type", "string")
        )
        if prop_name:
            extra_node_attrs[prop_name] = spark_type_to_python_type(
                prop_type or "string"
            )

    extra_edge_attrs: dict[str, type] = {}
    for prop in context.edge_properties or []:
        prop_name = (
            prop.get("name") if isinstance(prop, dict) else getattr(prop, "name", None)
        )
        prop_type = (
            prop.get("data_type", "string")
            if isinstance(prop, dict)
            else getattr(prop, "data_type", "string")
        )
        if prop_name:
            extra_edge_attrs[prop_name] = spark_type_to_python_type(
                prop_type or "string"
            )

    # Get types. With no relationship type column, every edge carries the
    # constant type regardless of what an older context stored.
    if relationship_type_col is None:
        edge_types = [DEFAULT_RELATIONSHIP_TYPE]
    else:
        edge_types = context.relationship_types or [DEFAULT_RELATIONSHIP_TYPE]

    if not context.node_table_name:
        # Nodeless (triple-store-only) context: exactly one label, "Node",
        # mapped onto the derived virtual node table. table_or_view_name is
        # set directly — the table_name convenience path rsplits on "." and
        # would mangle a subquery. filter=None: the per-type filter is
        # pointless against a table whose type column is a constant.
        node_types = [DEFAULT_NODE_TYPE]
        node_properties = [EntityProperty(property_name=node_id_col, data_type=str)]
        if node_type_col:
            node_properties.insert(
                0, EntityProperty(property_name=node_type_col, data_type=str)
            )
        node_schema = NodeSchema(
            name=DEFAULT_NODE_TYPE,
            properties=node_properties,
            node_id_property=EntityProperty(property_name=node_id_col, data_type=str),
        )
        schema.add_node(
            node_schema,
            SQLTableDescriptor(
                table_or_view_name=resolve_node_table(context),
                schema_name="",
                node_id_columns=[node_id_col],
                filter=None,
            ),
        )
    elif node_type_col is None:
        # Physical node table with no type column: single constant label over
        # the real table — same shape as the nodeless branch, but the table
        # is real (and may carry real property columns).
        node_types = [DEFAULT_NODE_TYPE]
        node_schema = NodeSchema(
            name=DEFAULT_NODE_TYPE,
            properties=[
                EntityProperty(property_name=prop_name, data_type=data_type)
                for prop_name, data_type in extra_node_attrs.items()
            ]
            + [EntityProperty(property_name=node_id_col, data_type=str)],
            node_id_property=EntityProperty(property_name=node_id_col, data_type=str),
        )
        schema.add_node(
            node_schema,
            SQLTableDescriptor(
                table_name=context.node_table_name,
                node_id_columns=[node_id_col],
                filter=None,
            ),
        )
    else:
        node_types = context.node_types or [DEFAULT_NODE_TYPE]

        # Create NodeSchema for each node_type
        for node_type in node_types:
            node_schema = NodeSchema(
                name=node_type,
                properties=[
                    EntityProperty(property_name=prop_name, data_type=data_type)
                    for prop_name, data_type in extra_node_attrs.items()
                ]
                + [
                    EntityProperty(property_name=node_type_col, data_type=str),
                    EntityProperty(property_name=node_id_col, data_type=str),
                ],
                node_id_property=EntityProperty(
                    property_name=node_id_col, data_type=str
                ),
            )
            schema.add_node(
                node_schema,
                SQLTableDescriptor(
                    table_name=context.node_table_name,
                    node_id_columns=[node_id_col],
                    filter=f"{node_type_col} = '{node_type}'",
                ),
            )

    # Edge properties are invariant across type combinations. The edge id and
    # relationship type properties use the context's own column names; each is
    # omitted when the context has no such column.
    edge_properties = [
        EntityProperty(property_name=prop_name, data_type=data_type)
        for prop_name, data_type in extra_edge_attrs.items()
    ] + [
        EntityProperty(property_name=src_col, data_type=str),
        EntityProperty(property_name=dst_col, data_type=str),
    ]
    if relationship_type_col:
        edge_properties.append(
            EntityProperty(property_name=relationship_type_col, data_type=str)
        )
    if edge_id_col:
        edge_properties.append(EntityProperty(property_name=edge_id_col, data_type=str))

    # Create EdgeSchema for each (source_type, edge_type, sink_type) combination
    # Without edge_combinations discovery, we create all possible combinations
    for edge_type in edge_types:
        for source_type in node_types:
            for sink_type in node_types:
                edge_id = f"{source_type}@{edge_type}@{sink_type}"

                edge_schema = EdgeSchema(
                    name=edge_type,
                    source_node_id=source_type,
                    sink_node_id=sink_type,
                    source_id_property=EntityProperty(
                        property_name=src_col, data_type=str
                    ),
                    sink_id_property=EntityProperty(
                        property_name=dst_col, data_type=str
                    ),
                    properties=edge_properties,
                )
                schema.add_edge(
                    edge_schema,
                    SQLTableDescriptor(
                        entity_id=edge_id,
                        table_name=context.edge_table_name,
                        # No type column ⇒ no per-type filter (the single
                        # constant type matches every row).
                        filter=(
                            f"{relationship_type_col} = '{edge_type}'"
                            if relationship_type_col
                            else None
                        ),
                        node_id_columns=[src_col, dst_col],
                    ),
                )
    return schema


def transpile_cypher_to_sql(
    cypher_query: str,
    context: GraphContextModel,
    vlp_rendering_mode: str = "cte",
    materialization_strategy: str = "numbered_views",
    procedural_optimizations: Optional[object] = None,
) -> str:
    """
    Transpile an OpenCypher query to Spark SQL.

    Args:
        cypher_query: The OpenCypher query string
        context: The GraphContext with schema information
        vlp_rendering_mode: "cte" (WITH RECURSIVE) or "procedural" (BFS)
        materialization_strategy: "temp_tables" or "numbered_views"
        procedural_optimizations: Optional object exposing the six
            ProceduralBFSOptions boolean fields (e.g. the Pydantic model).
            Only applied when ``vlp_rendering_mode == "procedural"``.

    Returns:
        The transpiled SQL query string

    Raises:
        ValueError: If the query cannot be parsed/transpiled, or if the
            procedural optimization flags are inconsistent (e.g. both
            undirected_doubled_adjacency and undirected_union_all enabled).
    """
    # Build schema provider from context
    schema = build_schema_provider(context)

    # Parse the OpenCypher query
    parser = OpenCypherParser()
    ast = parser.parse(cypher_query)
    _refuse_properties_in_where_patterns(ast)

    try:
        plan = LogicalPlan.process_query_tree(ast, schema)
    except TranspilerBindingException as e:
        # When the context can only ever expose constant labels/relationship
        # types, a binding failure is almost always a label or type the
        # schema cannot have. Say that, instead of the generic binding error.
        # ValueError is the transpile-input error type the datasource already
        # turns into a clean 400.
        node_struct = context.node_structure or {}
        edge_struct = context.edge_structure or {}
        only_node_label = not context.node_table_name or not node_struct.get(
            "node_type_col", "node_type"
        )
        only_rel_type = not edge_struct.get(
            "relationship_type_col", "relationship_type"
        )
        constraints = []
        if only_node_label:
            reason = (
                "no node table"
                if not context.node_table_name
                else "no node type column"
            )
            constraints.append(
                f"This context has {reason} — node labels other than "
                f":{DEFAULT_NODE_TYPE} are not available. Use unlabeled "
                f"patterns like MATCH (a)-[r]->(b), or :{DEFAULT_NODE_TYPE}."
            )
        if only_rel_type:
            constraints.append(
                "This context's edge table has no relationship type column — "
                f"relationship types other than :{DEFAULT_RELATIONSHIP_TYPE} "
                f"are not available. Use -[r]-> or -[r:"
                f"{DEFAULT_RELATIONSHIP_TYPE}]->."
            )
        if constraints:
            raise ValueError(f"{' '.join(constraints)} ({e})")
        raise

    optimize_plan(plan, enabled=True, pushdown_enabled=True)

    plan.resolve(original_query=cypher_query)

    # Procedural BFS optimization flags only apply in procedural mode.
    procedural_opts = None
    if vlp_rendering_mode == "procedural" and procedural_optimizations is not None:
        # Accept either the Pydantic model or a plain dict of the six flags.
        if hasattr(procedural_optimizations, "model_dump"):
            flags = procedural_optimizations.model_dump()
        else:
            flags = dict(procedural_optimizations)
        procedural_opts = ProceduralBFSOptimizations(**flags)

    # Render to SQL
    renderer = SQLRenderer(
        db_schema_provider=schema,
        vlp_rendering_mode=vlp_rendering_mode,
        materialization_strategy=materialization_strategy,
        procedural_optimizations=procedural_opts,
    )

    sql = renderer.render_plan(plan)

    return sql


def _ast_children(node: object):
    values = node.__dict__.values() if hasattr(node, "__dict__") else ()
    for value in values:
        for child in value if isinstance(value, (list, tuple)) else (value,):
            if hasattr(child, "__dict__") and not isinstance(child, type):
                yield child


def _refuse_properties_in_where_patterns(ast: object) -> None:
    """The transpiler drops ``{…}`` properties on a node or a relationship of a
    pattern inside WHERE (``WHERE (p)-->(:Company {node_id: 'x'})``): the query
    would silently return every match of the MATCH. Refuse it and say the form
    that works (seen in an agent trial, 2026-11-29)."""
    stack, seen = [ast], set()
    while stack:
        node = stack.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if type(node).__name__ == "QueryExpressionExists":
            if any(getattr(e, "inline_properties", None) for e in getattr(node, "pattern_entities", None) or []):
                raise ValueError(
                    "Properties inside a WHERE pattern ({…}) are not applied, so the query would return every "
                    "match. Match that node in its own MATCH instead: "
                    "MATCH (p)-->(b:Company {node_id: 'boreal'}) MATCH (p)-[r]->(c) RETURN r"
                )
        stack.extend(_ast_children(node))


# Regex to find relationship alias in patterns like [r], [r:TYPE], [:TYPE]
RELATIONSHIP_ALIAS_PATTERN = re.compile(r"\[(\w+)(?::\w+)?\]")


def extract_relationship_alias(query: str) -> Optional[str]:
    """
    Extract the relationship alias from a Cypher query.

    Examples:
        "MATCH (s)-[r]->(d)" -> "r"
        "MATCH (s:Product)-[rel:KNOWS]->(d)" -> "rel"
        "MATCH (s)-[:TYPE]->(d)" -> None (no alias)

    Returns:
        The relationship alias or None if not found.
    """
    match = RELATIONSHIP_ALIAS_PATTERN.search(query)
    if match:
        return match.group(1)
    return None


def validate_cypher_query(query: str) -> tuple[bool, str]:
    """
    Validate that a Cypher query has the required structure.

    The query must:
    1. Start with MATCH (case insensitive)
    2. Have RETURN r (with optional DISTINCT, e.g., RETURN r, RETURN DISTINCT r)

    Returns:
        (is_valid, error_message)
    """
    query_stripped = query.strip()
    query_upper = query_stripped.upper()

    # Check if starts with MATCH
    if not query_upper.startswith("MATCH"):
        return False, "Query must start with MATCH"

    # Check for RETURN r (with optional DISTINCT)
    if not re.search(r"\bRETURN\s+(?:DISTINCT\s+)?r\b", query_stripped, re.IGNORECASE):
        return False, "Query must have RETURN r (or RETURN DISTINCT r)"

    return True, ""
