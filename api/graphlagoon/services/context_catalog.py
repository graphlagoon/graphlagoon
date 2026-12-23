"""A graph context as a data catalog: what an agent (or a person) can discover in it
and read from it, without a graph on screen.

Three things, all read-only and all bounded by the context:

- ``catalog(context)``: its graph tables and how they map to nodes and edges, its
  types and properties, the tables it authorizes, and its *sources* — the lookups,
  enrichment queries, providers and table sources its author declared in
  ``enrichment_tables``.
- ``table_columns(...)``: the warehouse's own metadata (column names, types and
  comments) for tables of the context.
- ``run_query(...)`` / ``query_source(...)``: an ad-hoc read-only query over the
  context's tables (the console's rules), or one declared source asked about some ids.

Nothing here adds reach: every call is one a reader of the context could already make
through the REST routes (the console query, the enrichment run and lookup, a table
source's own route). Metadata is
additive, never a gate: a source or a column with no description is listed all the same.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from graphlagoon.services import enrichment

MAX_DESCRIBED_TABLES = 10
DEFAULT_QUERY_ROWS = 200
MAX_QUERY_ROWS = 5000
HOW_TO_QUERY = (
    "query_context runs one read-only SELECT (or a Cypher query) over the tables listed "
    "under 'tables' with sql_queryable true; aggregate in the query rather than fetching "
    "rows. query_source asks one entry of 'sources' by its name: each one's ask_with is the call. graph_edges and "
    "graph_nodes, seen in a source's sql, exist only inside that enrichment."
)


class CatalogError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _dump(value: Any) -> Any:
    return value.model_dump() if hasattr(value, "model_dump") else value


def _properties(columns) -> list[dict]:
    out = []
    for column in columns or []:
        c = _dump(column)
        out.append(
            {
                "name": c.get("name"),
                "data_type": c.get("data_type"),
                "description": c.get("description") or None,
            }
        )
    return out


def query_languages(context) -> list[str]:
    """What ``run_query`` accepts for this context ([] when its backend is not reachable)."""
    from fastapi import HTTPException

    from graphlagoon.routers.graph import resolve_datasource_or_400

    try:
        datasource = resolve_datasource_or_400(context)
    except HTTPException:
        return []
    return ["cypher", *(["sql"] if datasource.capabilities.supports_sql else [])]


def tables(context) -> list[dict]:
    """The context's tables: its graph tables and the ones it authorizes, each with
    whether a SQL query may read it now (the allowed sources may have changed)."""
    out, seen = [], set()

    def add(name: Optional[str], role: str, queryable: bool) -> None:
        if name and name not in seen:
            seen.add(name)
            out.append({"table": name, "role": role, "sql_queryable": queryable})

    add(getattr(context, "edge_table_name", None), "edges", True)
    add(getattr(context, "node_table_name", None), "nodes", True)
    for spec in getattr(context, "enrichment_tables", None) or []:
        if spec.get("table"):
            add(spec["table"], "authorized", enrichment.source_problem(spec["table"], context) is None)
    return out


def sources(context) -> list[dict]:
    """The entries of the context that answer a question: a lookup by key, an
    enrichment query or a provider. An entry that only authorizes its table is under
    ``tables``. Each says how ``query_source`` takes it."""
    out = []
    for entry in enrichment.describe_tables(context):
        lookup, run, table_source = entry.get("lookup"), entry.get("run"), entry.get("table_source")
        if not lookup and not run and not table_source:
            continue
        ask: dict[str, Any] = {}
        if table_source:
            opened = [p["name"] for p in table_source["params"] if p["overridable"]]
            ask["table"] = {
                "params": f"set {', '.join(opened)}" if opened else "none to set: the context fixed them all",
                "ids": (
                    f"one id: the {' or '.join(table_source['targets'])} it is about; the same as params.{table_source['about']}"
                    if table_source.get("about") in opened
                    else "optional: one id of the " + " or ".join(table_source["targets"] or ["node"])
                    + " it is about, if its description says it reads the item"
                ),
                "returns": "columns and rows",
            }
        if lookup:
            source = lookup.get("match_source", "node_id")
            ask["lookup"] = {
                "ids": "values of "
                + ("the node id" if source == "node_id" else f"the node property '{_dump(source).get('name')}'")
                + f" of {', '.join(lookup.get('match_node_types') or []) or 'any'} nodes",
                "returns": "rows per id",
            }
        if run:
            edges = run.get("target") == "edges"
            ask["run"] = {
                "ids": "items [{edge_id, src, dst, relationship_type}]" if edges else "node ids",
                "returns": "one row of values per id",
            }
            if run.get("kind") == "query" and not edges:
                # Asked without a graph, the query's graph_nodes are the ids given and
                # graph_edges is empty: a query that joins the edges matches nothing.
                ask["run"]["note"] = (
                    "graph_nodes holds only the ids you give and graph_edges is empty; "
                    "if the query needs edges, read them with query_context instead"
                )
        out.append({**entry, "how": list(ask), "ask": ask, "ask_with": _ask_with(context, entry)})
    return out


def _provider_of(entry: dict) -> Optional[dict]:
    return ((entry.get("table_source") or entry.get("run") or {}).get("provider")) or None


async def with_state(context, entries: list[dict]) -> list[dict]:
    """``entries`` (from ``sources``) with how the last question to each registered one
    went. A lookup or a query over a table has no ``state``: the warehouse answers it."""
    from graphlagoon.services import source_status

    if not any(_provider_of(e) for e in entries):
        return entries
    rows = (await source_status.statuses([context.id])).get(context.id, {})
    out = []
    for entry in entries:
        provider = _provider_of(entry)
        if provider:
            entry = {**entry, **source_status.describe(
                rows.get(entry["name"]), provider["name"], provider["registered"], entry.get("origin"))}
        out.append(entry)
    return out


def _ask_with(context, entry: dict, target: Optional[dict] = None) -> dict:
    """The ``query_source`` call that asks this source, ready to fill in: values the
    context already gives, and ``<what goes here>`` for the rest. With a ``target`` (a
    node or an edge) its id is filled in too."""
    args: dict[str, Any] = {"context_id": str(context.id), "name": entry["name"]}
    known = str(target["id"]) if target else None
    table_source = entry.get("table_source")

    def open_params(declared: list[dict], about: Optional[str] = None, about_text: str = "") -> dict:
        params = {}
        for p in declared:
            if not p["overridable"]:
                continue
            if p["name"] == about:
                params[p["name"]] = about_text
            elif p["value"] is not None:
                params[p["name"]] = p["value"]
            elif p["required"]:
                params[p["name"]] = f"<{p['description'] or p['name']}>"
        return params

    if table_source:
        args["params"] = open_params(table_source["params"], table_source.get("about"),
                                     known or f"<{' or '.join(table_source['targets'])} id>")
    elif entry.get("lookup"):
        source = entry["lookup"].get("match_source", "node_id")
        args["ids"] = [known or ("<node id>" if source == "node_id" else f"<value of {_dump(source).get('name')}>")]
    elif (entry.get("run") or {}).get("target") == "edges":
        args["items"] = [{"edge_id": "<edge id>", "src": "<node id>", "dst": "<node id>",
                          "relationship_type": "<type>"}]
    else:
        args["ids"] = [known or "<node id>"]
    if not table_source and not entry.get("lookup") and (params := open_params((entry.get("run") or {}).get("params") or [])):
        args["params"] = params
    return {"tool": "query_source", "args": args}


def about_item(context, target: dict) -> list[dict]:
    """The table sources that answer about this node or edge as they are: their provider
    says which parameter takes the item's id, and the context leaves it open."""
    out = []
    for entry in sources(context):
        source = entry.get("table_source")
        if not source or not source["provider"]["registered"] or target.get("type", "node") not in source["targets"]:
            continue
        if not any(p["name"] == source.get("about") and p["overridable"] for p in source["params"]):
            continue
        out.append({**entry, "ask_with": _ask_with(context, entry, target)})
    return out


def registered() -> list[dict]:
    """Every source a developer registered on this server, whether or not a context has
    added it: what a context may be given."""
    from graphlagoon.services.enrichment_providers import get_enrichment_providers
    from graphlagoon.services.table_providers import get_table_providers

    return [
        {**p.ui_payload(), "columns": enrichment.column_payload(p.columns), "entry_field": field, "does": does}
        for field, does, providers in (
            ("table_provider", "answers with a table", get_table_providers()),
            ("provider", "adds values to nodes or edges", get_enrichment_providers()),
        )
        for p in providers
    ]


# -- finding the right context ---------------------------------------------------------------

MAX_MATCHED_SOURCES = 5


def _fold(text: str) -> str:
    from graphlagoon.services.entity_resolution import strip_accents

    return strip_accents(text).lower().replace("_", " ")


def _has(word: str, text: str) -> bool:
    # "payments" finds "payment" and the reverse; nothing smarter than that.
    return word in text or (len(word) > 3 and word.endswith("s") and word[:-1] in text)


def _source_columns(entry: dict) -> list[dict]:
    if entry.get("table_source"):
        return entry["table_source"]["columns"]
    if (entry.get("run") or {}).get("columns"):
        return entry["run"]["columns"]
    return [{"name": c} for c in (entry.get("lookup") or {}).get("columns") or []]


def _source_text(entry: dict) -> str:
    columns = " ".join(f"{c['name']} {c.get('description', '')}" for c in _source_columns(entry))
    return _fold(" ".join([entry["name"] or "", entry.get("label") or "", entry.get("description") or "",
                           (_provider_of(entry) or {}).get("label") or "", (entry.get("origin") or {}).get("label") or "", columns]))


def search(contexts: list, q: str) -> tuple[list[tuple[Any, list[dict]]], bool]:
    """``([(context, its sources that match)], partial)`` for the words of ``q``, in any
    order, accents and case aside: over a context's title, description and tags and over
    what its sources are called, answer and return. A context whose source matches comes
    first. When nothing has every word, the ones with the most of them (``partial``)."""
    words = list(dict.fromkeys(w for w in _fold(q).split() if w))
    if not words:
        return [(c, []) for c in contexts], False
    scored = []
    for position, context in enumerate(contexts):
        own = _fold(" ".join([context.title or "", context.description or "",
                              *(getattr(context, "tags", None) or [])]))
        in_own = {w for w in words if _has(w, own)}
        hits = []
        for entry in sources(context):
            text = _source_text(entry)
            in_source = {w for w in words if _has(w, text)}
            if in_source:
                hits.append((len(in_source | in_own), len(in_source), entry))
        best = max([len(in_own), *(h[0] for h in hits)])
        if best:
            matched = sorted((h for h in hits if h[0] == best), key=lambda h: -h[1])
            scored.append((best, bool(matched), position, context, [h[2] for h in matched[:MAX_MATCHED_SOURCES]]))
    top = max((s[0] for s in scored), default=0)
    partial = top < len(words)
    # Half of the words at least: one common word in five is noise, not an answer.
    if partial and top * 2 < len(words):
        return [], False
    kept = sorted((s for s in scored if s[0] == top), key=lambda s: (not s[1], s[2]))
    return [(s[3], s[4]) for s in kept], partial and bool(kept)


async def matched_sources(context, entries: list[dict]) -> list[dict]:
    """The short form of a matched source: enough to ask it without describe_context."""
    out = []
    for e in await with_state(context, entries):
        out.append({
            "name": e["name"], "label": e.get("label"), "answers": e.get("description"),
            "returns": [f"{c['name']} ({c['unit']})" if c.get("unit") else c["name"] for c in _source_columns(e)],
            "origin": (e.get("origin") or {}).get("label"),
            **{k: e[k] for k in ("state", "data_until") if e.get(k)},
            "ask_with": e["ask_with"],
        })
    return out


def summary(context) -> dict:
    """One line of ``list_contexts``."""
    return {
        "id": str(context.id),
        "title": context.title,
        "description": context.description or None,
        "tags": list(getattr(context, "tags", None) or []),
        "datasource_type": getattr(context, "datasource_type", None) or "sql_warehouse",
        "node_types": list(context.node_types or []),
        "relationship_types": list(context.relationship_types or []),
        "sources": [s["name"] for s in sources(context)],
    }


async def catalog(context) -> dict:
    edge, node = _dump(context.edge_structure) or {}, _dump(context.node_structure) or {}
    return {
        "context": {
            "id": str(context.id),
            "title": context.title,
            # Free text by the context's author: where a type's meaning, a
            # relationship's direction and the data's caveats are said.
            "description": context.description or None,
            "tags": list(getattr(context, "tags", None) or []),
            "datasource_type": getattr(context, "datasource_type", None) or "sql_warehouse",
            "query_languages": query_languages(context),
        },
        "graph": {
            "node_table": getattr(context, "node_table_name", None),
            "edge_table": getattr(context, "edge_table_name", None),
            "node_columns": {"id": node.get("node_id_col"), "type": node.get("node_type_col")},
            "edge_columns": {
                "id": edge.get("edge_id_col"),
                "src": edge.get("src_col"),
                "dst": edge.get("dst_col"),
                "type": edge.get("relationship_type_col"),
            },
            "node_types": list(context.node_types or []),
            "relationship_types": list(context.relationship_types or []),
            "node_properties": _properties(context.node_properties),
            "edge_properties": _properties(context.edge_properties),
            "identity_keys": [_dump(k) for k in getattr(context, "identity_keys", None) or []],
            "edge_semantics": _dump(getattr(context, "edge_semantics", None)) or None,
        },
        "tables": tables(context),
        "sources": await with_state(context, sources(context)),
        "how_to_query": HOW_TO_QUERY,
    }


async def table_columns(warehouse, context, wanted: list[str]) -> list[dict]:
    """The warehouse's metadata for tables of the context: ``{table, reachable,
    columns: [{name, data_type, nullable, comment}]}``. A table that is not one of the
    context's is refused; one the warehouse cannot describe comes back unreachable."""
    from graphlagoon.services.schema_drift import parse_qualified_table

    listed = tables(context)
    known = {t["table"] for t in listed}
    # An authorized table the allowed sources no longer reach is not described either:
    # its columns are as much the warehouse's as its rows.
    closed = {t["table"] for t in listed if not t["sql_queryable"]}
    if len(wanted) > MAX_DESCRIBED_TABLES:
        raise CatalogError(400, "TOO_MANY_TABLES", f"At most {MAX_DESCRIBED_TABLES} tables per call")
    blocked = [t for t in wanted if t in closed]
    if blocked:
        raise CatalogError(
            403,
            "TABLE_NOT_ALLOWED",
            f"Outside the allowed sources now: {', '.join(blocked)}. Ask an admin, or use the context's other tables",
        )
    outside = [t for t in wanted if t not in known]
    if outside:
        raise CatalogError(
            404,
            "TABLE_NOT_IN_CONTEXT",
            f"Not a table of this context: {', '.join(outside)}. It has: {', '.join(sorted(known)) or 'none'}",
        )
    out = []
    for name in wanted:
        columns: list[dict] = []
        parsed = parse_qualified_table(name)
        if parsed is not None:
            catalog_name, database, table = parsed
            try:
                schema = await warehouse.get_table_schema(table, database, catalog_name)
                columns = [
                    {
                        "name": c.name,
                        "data_type": c.data_type,
                        "nullable": getattr(c, "nullable", None),
                        "comment": getattr(c, "comment", None) or None,
                    }
                    for c in schema.columns
                ]
            except Exception:  # an unreachable table is an answer, not a failure
                columns = []
        out.append({"table": name, "reachable": bool(columns), "columns": columns})
    return out


async def run_query(context, user_email: str, query: str, language: str = "sql",
                    row_limit: int = DEFAULT_QUERY_ROWS) -> dict:
    """One read-only query over the context, waited to its rows: the console's table
    query (same scope check, same read-only validation), for a caller with no page."""
    from fastapi import HTTPException

    from graphlagoon.models.schemas import TableQueryRequest
    from graphlagoon.routers.graph import enforce_query_scope, resolve_datasource_or_400
    from graphlagoon.services.datasource.base import GraphExecutionFailure, require_capability
    from graphlagoon.services.graph_operations import QueryExecutionError
    from graphlagoon.services.menu_action_tables import MenuActionError, _wait

    if language not in ("sql", "cypher"):
        raise CatalogError(400, "INVALID_BODY", 'language is "sql" or "cypher"')
    if not query or not query.strip():
        raise CatalogError(400, "EMPTY_QUERY", "Query must not be empty")
    row_limit = max(1, min(int(row_limit), MAX_QUERY_ROWS))
    try:
        datasource = resolve_datasource_or_400(context)
        if language == "sql":
            require_capability(datasource, "supports_sql", "SQL console queries")
        await enforce_query_scope(context, user_email, query if language == "sql" else None, None, datasource)
        request = TableQueryRequest(
            query=query,
            mode=language,
            row_limit=row_limit,
            # The procedural renderer emits a BEGIN…END script the table path refuses.
            **({"vlp_rendering_mode": "cte"}
               if language == "cypher" and getattr(datasource.capabilities, "supports_transpile", False) else {}),
        )
        response = await _wait(datasource, context, await datasource.submit_table_query(context, request), row_limit)
    except HTTPException as exc:
        detail = exc.detail.get("error", {}) if isinstance(exc.detail, dict) else {}
        raise CatalogError(exc.status_code, detail.get("code", "QUERY_FAILED"),
                           detail.get("message", str(exc.detail))) from exc
    except MenuActionError as exc:
        raise CatalogError(exc.status, exc.code, exc.message) from exc
    except QueryExecutionError as exc:
        raise CatalogError(400, getattr(exc, "code", None) or "QUERY_FAILED",
                           getattr(exc, "message", None) or str(exc)) from exc
    except GraphExecutionFailure as exc:
        raise CatalogError(400, "QUERY_FAILED", exc.message) from exc
    return {
        "language": language,
        "columns": response.columns,
        "rows": response.rows,
        "row_count": response.row_count,
        "row_limit": row_limit,
        "truncated": bool(response.truncated or (getattr(response, "total_row_count", 0) or 0) > response.row_count),
    }


def _source(context, name: str) -> dict:
    declared = sources(context)
    entry = next((s for s in declared if s["name"] == name), None)
    if entry is None:
        names = ", ".join(s["name"] for s in declared) or "none"
        raise CatalogError(
            404, "SOURCE_NOT_DECLARED",
            f"This context declares no source '{name}'. It has: {names} (describe_context lists them)",
        )
    return entry


async def query_source(
    warehouse, context, user_email: str, name: str, ids: Optional[list[str]] = None,
    items: Optional[list[dict]] = None, params: Optional[dict] = None, how: Optional[str] = None,
    row_limit: int = DEFAULT_QUERY_ROWS,
) -> dict:
    """One declared source asked about ``ids`` (or full ``items`` when it needs node
    types, properties or an edge's endpoints), or a table source asked with ``params``.
    Nothing is written anywhere."""
    from graphlagoon.models.schemas import EnrichmentRunEdge, EnrichmentRunNode

    entry = _source(context, name)
    mode = how or entry["how"][0]
    if mode not in entry["how"]:
        raise CatalogError(400, "INVALID_BODY", f"'{name}' is asked with how = {' or '.join(entry['how'])}")
    if mode == "table":
        return await _query_table_source(context, user_email, entry, ids, items, params, row_limit)
    try:
        if mode == "lookup":
            if params:
                raise CatalogError(400, "ENRICHMENT_PARAM_INVALID", "a lookup takes no params")
            keys = [str(i) for i in ids or []] or [str(i.get("node_id")) for i in items or [] if i.get("node_id")]
            if not keys:
                raise CatalogError(400, "INVALID_KEY", f"Give ids: {entry['ask']['lookup']['ids']}")
            result = await enrichment.lookup(warehouse, context, name, keys)
            return {"name": name, "how": "lookup", "label": entry.get("label"), "asked": len(keys), **{
                k: result[k] for k in ("key_column", "columns", "cardinality", "rows", "truncated")}}
        run = entry["run"]
        if run["target"] == "edges":
            if not items or any(not all(i.get(k) for k in ("edge_id", "src", "dst")) for i in items):
                raise CatalogError(
                    400, "INVALID_KEY",
                    f"'{name}' enriches edges: give items [{{edge_id, src, dst, relationship_type}}], not ids",
                )
            edges = [EnrichmentRunEdge(edge_id=str(i["edge_id"]), src=str(i["src"]), dst=str(i["dst"]),
                                       relationship_type=str(i.get("relationship_type") or ""),
                                       properties=i.get("properties") or {}) for i in items]
            nodes = [EnrichmentRunNode(node_id=n) for n in dict.fromkeys(x for e in edges for x in (e.src, e.dst))]
        else:
            given = [{"node_id": i} for i in ids or []] + list(items or [])
            if not given or any(not i.get("node_id") for i in given):
                raise CatalogError(400, "INVALID_KEY", f"'{name}' enriches nodes: give ids (node ids)")
            nodes = [EnrichmentRunNode(node_id=str(i["node_id"]), node_type=str(i.get("node_type") or ""),
                                       properties=i.get("properties") or {}) for i in given]
            edges = []
        result = await enrichment.run_over_graph(warehouse, context, name, nodes, edges, user_email, None, params)
    except enrichment.EnrichmentError as exc:
        raise CatalogError(exc.status, exc.code, exc.message) from exc
    out = {
        "name": name, "how": "run", "label": entry.get("label"), "kind": run["kind"], "target": result["target"],
        "asked": result["targets"], "matched": len(result["rows"]), "columns": result["columns"],
        "rows": result["rows"], "truncated": result["truncated"],
    }
    if result.get("params"):
        out["params"] = result["params"]
    if result.get("error"):
        out.update(partial=True, error=result["error"])
    return out


async def _query_table_source(context, user_email: str, entry: dict, ids, items, params, row_limit: int) -> dict:
    """A table source asked directly. A refusal of the parameters or a failure of the
    provider is an error here (an action's window shows them inline instead)."""
    from graphlagoon.services import menu_action_tables as mat

    given = list(items or []) + [{"id": i} for i in ids or []]
    if len(given) > 1:
        raise CatalogError(400, "INVALID_KEY", f"'{entry['name']}' is about one item at a time: give one id")
    target = None
    if given:
        item = given[0]
        ident = item.get("id") or item.get("node_id") or item.get("edge_id")
        if not ident:
            raise CatalogError(400, "INVALID_KEY", "The item needs an id")
        kind = "edge" if item.get("edge_id") or item.get("src") else "node"
        target = {k: v for k, v in {
            "type": kind, "id": str(ident), "node_type": item.get("node_type"),
            "relationship_type": item.get("relationship_type"), "src": item.get("src"), "dst": item.get("dst"),
        }.items() if v}
    params = dict(params or {})
    about = entry["table_source"].get("about")
    opened = {p["name"] for p in entry["table_source"]["params"] if p["overridable"]}
    if target and about in opened and params.get(about) in (None, ""):
        params[about] = target["id"]
    try:
        result = await mat.run_source(
            context, user_email, entry["name"], params,
            target, max(1, min(int(row_limit), MAX_QUERY_ROWS)),
        )
    except mat.MenuActionError as exc:
        raise CatalogError(exc.status, exc.code, exc.message) from exc
    if result["status"] == "needs_parameters":
        said = "; ".join(f"{k} {v}" for k, v in result["problems"].items())
        raise CatalogError(400, "TABLE_SOURCE_PARAM_INVALID", f"{said} (describe_context lists the parameters)")
    if result["status"] == "failed":
        raise CatalogError(502, result["error"]["code"], result["error"]["message"])
    return {
        "name": entry["name"], "how": "table", "label": entry.get("label"),
        "params": {p["id"]: p["value"] for p in result["parameters"]},
        "columns": result["columns"], "rows": result["rows"], "row_count": result["row_count"],
        "row_limit": result["row_limit"], "truncated": result["truncated"],
        **_reading_notes(entry, result),
    }


def _reading_notes(entry: dict, result: dict) -> dict:
    """What a caller needs to read the rows right: the units, and how old they are. ``late``
    is said here too: whoever asks may never have seen the source's state."""
    out: dict[str, Any] = {}
    units = {c["name"]: c["unit"] for c in entry["table_source"]["columns"]
             if c.get("unit") and c["name"] in result["columns"]}
    if units:
        out["units"] = units
    if result.get("data_until"):
        out["data_until"] = result["data_until"]
        limit = (entry.get("origin") or {}).get("max_age_minutes")
        if limit:
            age = datetime.now(timezone.utc) - datetime.fromisoformat(result["data_until"])
            out["late"] = age > timedelta(minutes=limit)
    return out


TRY_ROWS = 20


async def try_source(warehouse, context, user_email: str, name: str, params: dict, target: Optional[dict],
                     user_token: Optional[str] = None, how: Optional[str] = None) -> dict:
    """One question to ``name``, whatever its kind, as rows a person can look at. A
    failure is part of the answer: it is what they came to see. ``how`` picks a half of
    an entry that is both a lookup and a query."""
    from graphlagoon.models.schemas import EnrichmentRunEdge, EnrichmentRunNode
    from graphlagoon.services import menu_action_tables as mat

    entry = _source(context, name)
    given = {k: v for k, v in params.items() if v not in (None, "")}
    how = how or entry["how"][0]
    if how not in entry["how"]:
        raise CatalogError(400, "INVALID_BODY", f"'{name}' is asked with how = {' or '.join(entry['how'])}")
    if how == "table":
        about = entry["table_source"].get("about")
        opened = {p["name"] for p in entry["table_source"]["params"] if p["overridable"]}
        if target and about in opened and about not in given:
            given[about] = target["id"]
        try:
            result = await mat.run_source(context, user_email, name, given, target, TRY_ROWS, user_token)
        except mat.MenuActionError as exc:
            return {"status": "failed", "error": {"code": exc.code, "message": exc.message}}
        return {k: result[k] for k in
                ("status", "problems", "columns", "rows", "truncated", "error", "duration_ms", "data_until")}
    if not target:
        return {"status": "needs_parameters", "problems": {"target": "needs a node or an edge to ask about"}}
    started = time.perf_counter()
    try:
        if how == "run":
            ident, nodes, edges = str(target["id"]), [], []
            if entry["run"]["target"] == "edges":
                if not (target.get("src") and target.get("dst")):
                    return {"status": "needs_parameters", "problems": {"target": "needs an edge with its two ends"}}
                edges = [EnrichmentRunEdge(edge_id=ident, src=target["src"], dst=target["dst"],
                                           relationship_type=target.get("relationship_type") or "",
                                           properties=target.get("properties"))]
                nodes = [EnrichmentRunNode(node_id=n) for n in dict.fromkeys((target["src"], target["dst"]))]
            else:
                nodes = [EnrichmentRunNode(node_id=ident, node_type=target.get("node_type") or "",
                                           properties=target.get("properties"))]
            if entry["run"]["kind"] == "provider":
                result = await enrichment.run_provider(context, name, edges, nodes, user_email, given, user_token)
            else:
                result = await enrichment.run_query(warehouse, context, name, edges, nodes)
            values = result["rows"].get(ident)
            columns, rows = result["columns"], [values] if values else []
        else:
            result = await enrichment.lookup(warehouse, context, name, [str(target["id"])])
            columns, rows = result["columns"], result["rows"].get(str(target["id"]), [])
    except enrichment.EnrichmentError as exc:
        return {"status": "failed", "error": {"code": exc.code, "message": exc.message}}
    return {
        "status": "succeeded", "columns": columns, "truncated": len(rows) > TRY_ROWS,
        "rows": [[None if r.get(c) is None else str(r[c]) for c in columns] for r in rows[:TRY_ROWS]],
        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
    }


async def _every_context() -> list:
    from graphlagoon.db.database import get_session_maker, is_database_available
    from graphlagoon.db.memory_store import get_memory_store

    if not is_database_available():
        return list(get_memory_store().graph_contexts.values())
    from sqlalchemy import select

    from graphlagoon.db.models import GraphContext

    async with get_session_maker()() as session:
        return list((await session.execute(select(GraphContext))).scalars().all())


async def server_sources() -> dict:
    """The admin's view: ``{sources: [registered, with used_by], missing: [...]}``. Each
    use carries its state; ``state`` of a source is the one of its latest question."""
    from graphlagoon.services import source_status

    uses: dict[tuple[str, str], list[dict]] = {}
    contexts = await _every_context()
    rows = await source_status.statuses([c.id for c in contexts])
    for context in contexts:
        for spec in getattr(context, "enrichment_tables", None) or []:
            for field in ("table_provider", "provider"):
                ref = spec.get(field)
                if ref:
                    uses.setdefault((field, ref.get("name")), []).append({
                        "context_id": str(context.id), "context": context.title, "owner_email": context.owner_email,
                        "source": spec["name"], "row": rows.get(context.id, {}).get(spec["name"])})

    def told(used: list[dict], provider: str, known: bool, origin) -> list[dict]:
        return [{**{k: v for k, v in u.items() if k != "row"},
                 **source_status.describe(u["row"], provider, known, origin)} for u in used]

    out, seen = [], set()
    for entry in registered():
        key = (entry["entry_field"], entry["name"])
        seen.add(key)
        used = told(uses.get(key, []), entry["name"], True, entry["origin"])
        asked = [u for u in used if u["state"] != "not_asked"]
        latest = max(asked, key=lambda u: max(u["last_answer_at"] or "", u["last_failure_at"] or ""), default=None)
        out.append({**entry, "used_by": used, "state": latest["state"] if latest else "not_asked",
                    "last_answer_at": latest and latest["last_answer_at"],
                    "last_failure_at": latest and latest["last_failure_at"],
                    "last_failure": latest and latest["last_failure"], "data_until": latest and latest["data_until"]})
    missing = [{"name": name, "entry_field": field, "used_by": told(used, name, False, None)}
               for (field, name), used in uses.items() if (field, name) not in seen]
    return {"sources": out, "missing": missing}
