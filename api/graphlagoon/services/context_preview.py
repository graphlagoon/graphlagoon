"""Look at the graph two tables would make, before a context exists.

Reads a sample of each table, guesses which column is which (by name, and by whether an
edge's ends are found among the nodes) and returns a few real edges, so whoever creates
the context sees a swapped direction or a wrong key before saving. The rows are a sample,
and the match rates are of that sample. Finding which of its ids are nodes is one lookup
by id in the node table, as an enrichment's lookup is.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional

from graphlagoon.services.sql_identifiers import qualified_from_dotted, quote_identifier

logger = logging.getLogger(__name__)

SAMPLE_ROWS = 300
MAX_CANDIDATES = 8
SHOWN_EDGES = 5
LOW_MATCH, HIGH_MATCH = 0.5, 0.9

SRC = ("src", "source", "from", "payer", "sender", "origin", "origem", "pagador", "remetente", "start", "subject")
DST = ("dst", "dest", "destination", "target", "to", "payee", "receiver", "recipient", "destino", "recebedor",
       "destinatario", "end", "object")
EDGE_TYPE = ("relationship_type", "edge_type", "rel_type", "relation", "relationship", "predicate", "type", "kind", "tipo")
EDGE_ID = ("edge_id", "relationship_id", "id")
NODE_ID = ("node_id", "id")
NODE_TYPE = ("node_type", "entity_type", "type", "kind", "label", "tipo")
NAME = ("name", "nome", "title", "full_name", "display_name", "legal_name", "label")


class PreviewError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _tokens(column: str) -> list[str]:
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", column)
    return [t for t in re.split(r"[^a-z0-9]+", spaced.lower()) if t]


def _exact(columns: list[str], names: tuple) -> Optional[str]:
    lower = {c.lower(): c for c in reversed(columns)}
    return next((lower[n] for n in names if n in lower), None)


def _by_word(columns: list[str], words: tuple) -> Optional[str]:
    """The first column with one of ``words``; one that also says ``id`` wins."""
    hits = [c for c in columns if set(_tokens(c)) & set(words)]
    return next((c for c in hits if "id" in _tokens(c)), hits[0] if hits else None)


def _values(rows: list[dict], column: str) -> list[str]:
    return [str(r[column]) for r in rows if r.get(column) not in (None, "")]


def _few(rows: list[dict], column: str) -> bool:
    """Whether a column reads as a type: few values, repeated."""
    values = _values(rows, column)
    return bool(values) and len(set(values)) <= 50 and (len(values) < 10 or len(set(values)) < len(values) / 2)


def _type_column(columns: list[str], rows: list[dict], names: tuple, taken: set) -> Optional[str]:
    free = [c for c in columns if c not in taken]
    hit = _exact(free, names)
    if hit:
        return hit
    return next((c for c in free if _tokens(c)[-1:] and _tokens(c)[-1] in ("type", "kind", "tipo") and _few(rows, c)), None)


def guess_nodes(columns: list[str], rows: list[dict]) -> dict:
    node_id = _exact(columns, NODE_ID)
    if node_id is None:
        ids = [c for c in columns if "id" in _tokens(c)]
        node_id = next((c for c in ids if len(set(_values(rows, c))) == len(rows)), ids[0] if ids else None)
    return {"node_id_col": node_id, "node_type_col": _type_column(columns, rows, NODE_TYPE, {node_id})}


def guess_edges(columns: list[str], rows: list[dict]) -> dict:
    src = _exact(columns, SRC) or _by_word(columns, SRC)
    rest = [c for c in columns if c != src]
    dst = _exact(rest, DST) or _by_word(rest, DST)
    taken = {src, dst}
    free = [c for c in columns if c not in taken]
    return {"src_col": src, "dst_col": dst, "edge_id_col": _exact(free, EDGE_ID),
            "relationship_type_col": _type_column(columns, rows, EDGE_TYPE, taken)}


async def _sample(warehouse, table: str) -> tuple[list[str], list[dict]]:
    try:
        name = qualified_from_dotted(table)
    except ValueError as exc:
        raise PreviewError(400, "INVALID_IDENTIFIER", str(exc)) from exc
    columns, rows = await _rows(warehouse, f"SELECT * FROM {name} LIMIT {SAMPLE_ROWS}", None, table)
    if not columns:
        raise PreviewError(400, "TABLE_UNREADABLE", f"'{table}' could not be read")
    return columns, rows


async def _rows(warehouse, sql: str, params: Optional[list], what: str) -> tuple[list[str], list[dict]]:
    response = await warehouse.execute_statement(sql, parameters=params)
    if response.status.state != "SUCCEEDED":
        said = response.status.error.message if response.status.error else None
        raise PreviewError(400, "TABLE_UNREADABLE", f"'{what}' could not be read: {said or 'the query failed'}")
    columns = [c.name for c in response.manifest.schema.columns] if response.manifest else []
    data = (response.result.data_array if response.result else None) or []
    return columns, [dict(zip(columns, r)) for r in data]


def _chosen(given: dict, guessed: dict, columns: list[str], optional: tuple) -> dict:
    """The person's columns over the guesses. "" is an answer for an optional one: none."""
    out = {}
    for key, guess in guessed.items():
        value = given.get(key)
        if value == "" and key in optional:
            out[key] = ""
        elif value:
            if value not in columns:
                raise PreviewError(400, "COLUMN_NOT_FOUND", f"There is no column '{value}' (it has: {', '.join(columns)})")
            out[key] = value
        else:
            out[key] = guess or ("" if key in optional else None)
    return out


async def preview(warehouse, edge_table: str, node_table: Optional[str] = None, given: Optional[dict] = None) -> dict:
    given = {k: v for k, v in (given or {}).items() if v is not None}
    edge_columns, edges = await _sample(warehouse, edge_table)
    edge = _chosen(given, guess_edges(edge_columns, edges), edge_columns, ("edge_id_col", "relationship_type_col"))
    node_columns: list[str] = []
    nodes: list[dict] = []
    node: dict[str, Any] = {"node_id_col": None, "node_type_col": ""}
    if node_table:
        node_columns, nodes = await _sample(warehouse, node_table)
        node = _chosen(given, guess_nodes(node_columns, nodes), node_columns, ("node_type_col",))

    match: dict[str, float] = {}
    found: dict[str, dict] = {}
    suggestions: list[dict] = []
    if node_table and node["node_id_col"] and edges:
        ends = [c for c in (edge["src_col"], edge["dst_col"]) if c]
        others = [c for c in edge_columns if c not in ends and _values(edges, c) and not _few(edges, c)]
        others.sort(key=lambda c: "id" not in _tokens(c))
        candidates = list(dict.fromkeys(ends + others))[:MAX_CANDIDATES]
        name = _exact(node_columns, NAME) or _by_word(node_columns, NAME)
        checked = True
        try:
            found = await _find(warehouse, node_table, node, name, {v for c in candidates for v in _values(edges, c)})
        except PreviewError as exc:
            # The edges are worth showing even when nobody can say which ends are nodes.
            logger.warning("graph preview: the node lookup failed: %s", exc.message)
            checked = False
        for column in candidates if checked else []:
            values = _values(edges, column)
            if values:
                match[column] = round(sum(v in found for v in values) / len(values), 3)
        good = [c for c in edge_columns if match.get(c, 0) >= HIGH_MATCH]
        for key in ("src_col", "dst_col"):
            other = edge["dst_col" if key == "src_col" else "src_col"]
            free = [c for c in good if c != other]
            if edge[key] is None and free:
                edge[key] = free[0]
            elif edge[key] and match.get(edge[key], 0) < LOW_MATCH and free:
                suggestions.append({"field": key, "column": free[0], "match": match[free[0]]})

    shown = []
    if edge["src_col"] and edge["dst_col"]:
        def end(value):
            hit = found.get(value) or {}
            return {"id": value, "name": hit.get("name") or value, "type": hit.get("type"),
                    "found": bool(hit) or not match}

        kinds: dict[str, list] = {}
        for row in edges:
            a, b = row.get(edge["src_col"]), row.get(edge["dst_col"])
            if a in (None, "") or b in (None, ""):
                continue
            kind = str(row.get(edge["relationship_type_col"]) or "") if edge["relationship_type_col"] else ""
            kinds.setdefault(kind, []).append({"src": end(str(a)), "dst": end(str(b)), "type": kind or None})
        # One of each type first, the ones whose ends were found before the others.
        queues = [sorted(v, key=lambda e: not (e["src"]["found"] and e["dst"]["found"])) for v in kinds.values()]
        while queues and len(shown) < SHOWN_EDGES:
            for q in list(queues):
                shown.append(q.pop(0))
                if not q:
                    queues.remove(q)
        shown = shown[:SHOWN_EDGES]
    return {
        "edge_columns": edge_columns, "node_columns": node_columns,
        "edge_structure": edge, "node_structure": node if node_table else None,
        "match": match, "suggestions": suggestions, "edges": shown,
        "sampled": {"edges": len(edges), "nodes": len(nodes)},
        "node_id_unique": len(set(_values(nodes, node["node_id_col"]))) == len(nodes) if nodes and node["node_id_col"] else None,
        "node_types": sorted(set(_values(nodes, node["node_type_col"]))) if node.get("node_type_col") else [],
        "relationship_types": sorted(set(_values(edges, edge["relationship_type_col"]))) if edge.get("relationship_type_col") else [],
    }


async def _find(warehouse, node_table: str, node: dict, name: Optional[str], wanted: set) -> dict[str, dict]:
    """``{id: {name, type}}`` of the ``wanted`` ids that are nodes. The ids travel as one
    JSON parameter, as an enrichment's do."""
    if not wanted:
        return {}
    # Names the table itself gave, so any it may have (spaces included) is quoted, not refused.
    key = f"CAST(n.{quote_identifier(node['node_id_col'])} AS STRING)"
    selected = [f"{key} AS id"]
    for alias, column in (("name", name), ("type", node.get("node_type_col"))):
        selected.append(f"any_value(CAST(n.{quote_identifier(column)} AS STRING)) AS {alias}"
                        if column else f"CAST(NULL AS STRING) AS {alias}")
    sql = (f"SELECT {', '.join(selected)} FROM {qualified_from_dotted(node_table)} n JOIN "
           f"(SELECT explode(from_json(:gl_ids, 'array<string>')) AS v) k ON {key} = k.v GROUP BY 1")
    _, rows = await _rows(warehouse, sql, [{"name": "gl_ids", "value": json.dumps(sorted(wanted)), "type": "STRING"}],
                          node_table)
    return {r["id"]: r for r in rows}
