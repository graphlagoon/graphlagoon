"""Configuration an agent may write (agentic-first plan, phase 3).

Three kinds, each with the schema a person's editor already validates against:

- ``context``: a graph context. An author-scoped token creates one, owned by the
  person and private to them (sharing stays a person's act), or edits one of that
  person's contexts nobody else sees. Code the agent writes into it never runs
  for anyone until a person turns it on: a program table or an open-url action is
  saved turned off, and a cluster program or custom metric is held
  (``pending_review``): the app does not run it until a person turns it on.
- ``case_type`` and ``library_doc``: org-wide, so the agent's version is a draft
  (a library doc of kind ``draft``) that a superuser publishes or discards.

``validate`` is the dry run of ``apply``: the same checks, nothing written.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from fastapi import HTTPException
from pydantic import ValidationError

from graphlagoon.services.cases import InvestigationError

logger = logging.getLogger(__name__)

KINDS = ("context", "case_type", "library_doc")
DRAFT_TARGETS = ("case_type", "library_doc")
CASE_TYPE_SLUG = r"^[a-z][a-z0-9_]{0,63}$"
LIBRARY_SLUG = r"^[a-z0-9_-]{1,100}$"


class AuthoringError(Exception):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def _model(kind: str, update: bool = False):
    from graphlagoon.models import schemas

    if kind == "context":
        return schemas.GraphContextUpdate if update else schemas.GraphContextCreate
    if kind == "case_type":
        return schemas.CaseTypeSpec
    if kind == "library_doc":
        return schemas.OrgLibraryDocCreate
    raise AuthoringError("UNKNOWN_KIND", f"kind is one of {', '.join(KINDS)}")


def describe(kind: str) -> dict:
    """The JSON Schema of ``kind`` and what happens when an agent applies one."""
    model = _model(kind)
    how = {
        "context": (
            "apply_config creates it owned by the person you act for, private to them (a person shares it). "
            "With id, it edits one of their contexts that nobody else sees. A right-click program table or an "
            "open-url action you write is saved turned off, and cluster_programs and metric_definitions are "
            "held (pending_review), until a person reads them and turns them on: they run in people's browsers."
        ),
        "case_type": (
            "apply_config with the type's slug saves a draft; a superuser publishes it in the admin area "
            "(Library, kind draft). Until then nothing changes for any case."
        ),
        "library_doc": (
            "apply_config saves a draft of the doc (playbook, template or mapping); a superuser publishes it."
        ),
    }[kind]
    out = {"kind": kind, "schema": model.model_json_schema(), "apply": how, "examples": EXAMPLES.get(kind, {})}
    if kind == "context":
        from graphlagoon.services import context_catalog

        out["registered_sources"] = context_catalog.registered()
    return out


# The parts of a context the schema leaves open (the app's editors own their shape).
EXAMPLES = {
    "context": {
        "context_menu_actions": [
            {"id": "crm", "kind": "open-url", "label": "Open in CRM", "target": "node", "enabled": True,
             "urlTemplate": "https://crm.example.com/node/{node_id}"},
            {"id": "same-city", "kind": "show-same-value", "label": "Same city", "target": "node", "enabled": True,
             "property": "city"},
        ],
        "enrichment_tables": [
            {"name": "risk_profile", "label": "Risk profile", "description": "What it adds and where from",
             "provider": {"name": "<the name of one of registered_sources>",
                          "target": "nodes", "run": "manual"}},
        ],
        "description": "Say what each node and relationship type means and which way edges point: agents read it.",
    },
    "case_type": {"playbook": "a library slug, or the slug of a library_doc draft you proposed (published first)"},
}


def _problems(exc: ValidationError) -> list[str]:
    return [f"{'.'.join(str(p) for p in e['loc']) or 'document'}: {e['msg']}" for e in exc.errors()[:20]]


def _http_problem(exc: HTTPException) -> str:
    detail = exc.detail
    if isinstance(detail, dict) and isinstance(detail.get("error"), dict):
        return f"{detail['error'].get('code')}: {detail['error'].get('message')}"
    return str(detail)


# -- code an agent writes ---------------------------------------------------------------------


def _is_code_action(action: dict) -> bool:
    source = action.get("source")
    return action.get("kind") == "open-url" or (
        action.get("kind") == "show-table" and isinstance(source, dict) and source.get("type") == "program"
    )


def _metric_shape(entry: dict) -> dict:
    """A metric with its defaults filled, so a minimal echo compares equal to the stored one."""
    from graphlagoon.models.schemas import MetricDefinition

    try:
        return MetricDefinition.model_validate(entry).model_dump()
    except ValidationError:
        return entry


def _held_list(entries: Any, stored: Any, id_key: str, hold: dict, is_code=lambda _: True,
               shape=lambda e: e) -> tuple[Any, list]:
    """``entries`` with each code entry the agent added or changed marked with
    ``hold``; one left as stored keeps the stored entry (a person's turn-on included)."""
    if not isinstance(entries, list):
        return entries, []
    marks = set(hold) | {"created_at", "updated_at"}  # bookkeeping, not what the code does
    before = {e.get(id_key): e for e in stored or [] if isinstance(e, dict)}
    out, held = [], []
    for entry in entries:
        if not isinstance(entry, dict) or not is_code(entry):
            out.append(entry)
            continue
        old = before.get(entry.get(id_key))
        same = old is not None and {k: v for k, v in shape(entry).items() if k not in marks} == {
            k: v for k, v in shape(old).items() if k not in marks}
        if same:
            out.append(old)
        else:
            now = datetime.now().isoformat()
            stamped = {"created_at": (old or {}).get("created_at") or entry.get("created_at") or now, "updated_at": now}
            # Programs carry their dates (the library shows them); actions and metrics have none.
            out.append({**entry, **hold, **(stamped if id_key == "program_id" else {})})
            held.append(entry.get(id_key))
    return out, held


def hold_code(document: dict, stored: Optional[dict] = None) -> tuple[dict, list[str]]:
    """``document`` with the code the agent wrote or changed held until a person
    turns it on, and a line per held entry: right-click actions are saved
    ``enabled: false``; cluster programs and custom metrics ``pending_review``
    (the app never runs them; a person's "Turn on" clears it)."""
    from graphlagoon.config import get_settings

    stored = stored or {}
    if not get_settings().agent_code_needs_review:
        return document, []
    out, notes = dict(document), []
    if "context_menu_actions" in document:
        out["context_menu_actions"], ids = _held_list(
            document["context_menu_actions"], stored.get("context_menu_actions"), "id", {"enabled": False}, _is_code_action)
        notes += [f"context_menu_actions[{i}]: saved turned off; a person turns it on in the context's Actions" for i in ids]
    if "cluster_programs" in document:
        out["cluster_programs"], ids = _held_list(
            document["cluster_programs"], stored.get("cluster_programs"), "program_id", {"pending_review": True})
        notes += [f"cluster_programs[{i}]: held; a person reads it and turns it on in the cluster program library" for i in ids]
    if "metric_definitions" in document:
        out["metric_definitions"], ids = _held_list(
            document["metric_definitions"], stored.get("metric_definitions"), "id", {"pending_review": True, "auto_run": False},
            shape=_metric_shape)
        notes += [f"metric_definitions[{i}]: held, never auto-run; a person reads it and turns it on in Metrics" for i in ids]
    for key in ("context_menu_actions", "cluster_programs", "metric_definitions"):
        if key in out and out[key] is None:
            del out[key]  # null leaves them as they are on an update
    return out, notes


# -- contexts ---------------------------------------------------------------------------------


async def _own_unshared_context(user: str, context_id: UUID):
    from graphlagoon.utils.context_access import get_context_with_access

    context = await get_context_with_access(context_id, user)
    if context.owner_email != user:
        raise AuthoringError("CONTEXT_NOT_YOURS", "An agent edits only contexts the person you act for owns", 403)
    if list(context.shares or []) or await _explorations_shared(context_id):
        raise AuthoringError(
            "CONTEXT_SHARED",
            "This context is shared: a person edits it (other people and agents read what it says)", 403,
        )
    return context


async def _explorations_shared(context_id: UUID) -> bool:
    """Whether someone reads the context through a shared exploration of it."""
    from graphlagoon.db.database import get_session_maker, is_database_available

    if not is_database_available():
        from graphlagoon.db.memory_store import get_memory_store

        return any(e.shares for e in get_memory_store().explorations.values() if e.graph_context_id == context_id)
    from sqlalchemy import func, select

    from graphlagoon.db.models import Exploration, ExplorationShare

    async with get_session_maker()() as session:
        count = await session.execute(
            select(func.count()).select_from(ExplorationShare)
            .join(Exploration, ExplorationShare.exploration_id == Exploration.id)
            .where(Exploration.graph_context_id == context_id)
        )
        return count.scalar_one() > 0


def _stored(context) -> dict:
    from graphlagoon.routers.graph_contexts import context_to_response

    return context_to_response(context, context.owner_email).model_dump(mode="json")


async def _context_checks(request, data, user: str, update_of=None) -> None:
    """The checks the create and update routes run, without writing."""
    from graphlagoon.routers import graph_contexts as routes

    routes._reject_metric_definitions_if_disabled(data.metric_definitions)
    stored = list((update_of.enrichment_tables if update_of is not None else []) or [])
    if update_of is None:
        await routes._validate_datasource_or_400(data.datasource_type, data.datasource_name)
    if data.enrichment_tables is not None:
        await routes._check_enrichment_tables(
            request, [t.model_dump() for t in data.enrichment_tables], stored, update_of if update_of is not None else data
        )
    if update_of is None and data.datasource_type == "sql_warehouse":
        await routes._validate_or_400(
            routes.get_warehouse(), data.node_table_name, data.edge_table_name,
            data.node_structure.model_dump(), data.edge_structure.model_dump(),
        )


async def _prepare_context(user: str, document: dict, context_id: Optional[UUID]):
    from graphlagoon.mcp.server import _as_request

    request = _as_request(user)
    context = await _own_unshared_context(user, context_id) if context_id else None
    stored = _stored(context) if context is not None else {}
    document, held = hold_code(dict(document), stored)
    data = _model("context", update=context is not None).model_validate(document)
    await _context_checks(request, data, user, context)
    changed = sorted(k for k, v in data.model_dump(exclude_unset=True).items() if stored.get(k) != v) if context else None
    return request, context, data, held, changed


# -- drafts -----------------------------------------------------------------------------------


def draft_slug(target: str, slug: str) -> str:
    out = f"draft-{target.replace('_', '-')}-{slug}"
    if len(out) > 100:
        raise AuthoringError("SLUG_TOO_LONG", f"Keep the slug under {100 - len(out) + len(slug)} characters for its draft")
    return out


async def _drafted_library_slugs() -> set[str]:
    from graphlagoon.services import org_library

    out = set()
    for doc in await org_library.list_docs("draft"):
        body = json.loads(doc["body"])
        if body.get("target") == "library_doc":
            out.add(body["slug"])
    return out


async def _check_draft(target: str, slug: str, document: dict, published: bool = False) -> dict:
    from graphlagoon.services import case_types, org_library

    if target == "case_type":
        if not re.fullmatch(CASE_TYPE_SLUG, slug or ""):
            raise AuthoringError("INVALID_SLUG", "A case type slug is lowercase letters, digits and _, starting with a letter")
        if slug == case_types.GENERAL:
            raise AuthoringError("CASE_TYPE_BUILTIN", "The general type is built in")
        spec = _model("case_type").model_validate(document).model_dump()
        # A playbook or template still in draft may be named; publishing waits for it.
        await case_types.check_references(spec, pending=await _drafted_library_slugs() if not published else None)
        return spec
    doc = _model("library_doc").model_validate({**document, "slug": slug})
    if doc.kind == "mapping":
        try:
            org_library._check_mapping(doc.body)
        except ValueError as exc:
            raise AuthoringError("INVALID_LIBRARY_DOC", str(exc)) from None
    return doc.model_dump()


# -- the two entry points ---------------------------------------------------------------------


async def _graph_preview(document: dict, user: str) -> Optional[dict]:
    """The graph a new context's tables would make, as the page that creates one shows it:
    the document's columns, or a guess for each one it leaves out. Reads rows of the tables,
    so only for whoever may create contexts, and never for a token kept to some cases."""
    from graphlagoon.middleware.auth import get_current_actor
    from graphlagoon.routers import graph_contexts as routes
    from graphlagoon.services import context_preview
    from graphlagoon.services.permissions import check_permission

    edge_table, node_table = document.get("edge_table_name"), document.get("node_table_name")
    if document.get("datasource_type", "sql_warehouse") != "sql_warehouse" or not isinstance(edge_table, str):
        return None
    if (get_current_actor() or {}).get("scope") == "case" or not (await check_permission(user, "context.create")).allowed:
        return None
    given: dict = {}
    for part in ("edge_structure", "node_structure"):
        if isinstance(document.get(part), dict):
            given.update({k: v for k, v in document[part].items() if isinstance(v, str)})
    try:
        seen = await context_preview.preview(
            routes.get_warehouse(), edge_table, node_table if isinstance(node_table, str) else None, given)
    except context_preview.PreviewError as exc:
        return {"problem": f"{exc.code}: {exc.message[:300]}"}
    except Exception as exc:  # the dry run answers without it
        logger.warning("config preview failed: %s", exc)
        return None
    return {k: seen[k] for k in ("edges", "edge_structure", "node_structure", "match", "suggestions", "node_types",
                                 "relationship_types", "edge_columns", "node_columns", "sampled")}


async def validate(kind: str, document: dict, user: str, target: Optional[str] = None) -> dict:
    """What ``apply`` would do with ``document``: ``valid`` and the ``problems``,
    and for a valid one the ``action``, the fields that change and what is held. A new
    context over tables also gets a ``preview`` of its graph, valid or not."""
    out = await _dry_run(kind, document, user, target)
    if kind == "context" and not target and (preview := await _graph_preview(document, user)):
        out["preview"] = preview
    return out


async def _dry_run(kind: str, document: dict, user: str, target: Optional[str]) -> dict:
    _model(kind)
    try:
        if kind == "context":
            _, context, data, held, changed = await _prepare_context(user, document, UUID(target) if target else None)
            return {"valid": True, "action": "update" if context else "create", "changed": changed,
                    "held_for_review": held, "private": True}
        if not target:
            raise AuthoringError("SLUG_REQUIRED", f"A {kind} needs its slug in target")
        await _check_draft(kind, target, document)
        from graphlagoon.services import case_types, org_library

        taken = await org_library.get_any_doc(draft_slug(kind, target))
        if taken is not None and taken["kind"] != "draft":
            raise AuthoringError("DRAFT_SLUG_TAKEN", f"'{taken['slug']}' is a {taken['kind']} of the library; choose another slug")
        exists = (await case_types.get_case_type(target)) if kind == "case_type" else await org_library.get_doc(target)
        return {"valid": True, "action": "draft", "replaces": exists is not None,
                "draft": draft_slug(kind, target), "held_for_review": []}
    except ValidationError as exc:
        return {"valid": False, "problems": _problems(exc)}
    except HTTPException as exc:
        return {"valid": False, "problems": [_http_problem(exc)]}
    except AuthoringError as exc:
        return {"valid": False, "problems": [f"{exc.code}: {exc.message}"]}
    except InvestigationError as exc:
        return {"valid": False, "problems": [f"{exc.code}: {exc.message}"]}
    except ValueError as exc:  # a bad UUID in target
        return {"valid": False, "problems": [f"target: {exc}"]}


async def apply(kind: str, document: dict, user: str, actor: dict, target: Optional[str] = None) -> dict:
    """Writes ``document``; raises ``AuthoringError`` (or the route's HTTPException)
    with the same problems ``validate`` reports."""
    from graphlagoon.routers import graph_contexts as routes

    _model(kind)
    try:
        if kind == "context":
            request, context, data, held, changed = await _prepare_context(user, document, UUID(target) if target else None)
            if context is None:
                created = await routes.create_graph_context(request, data, routes.get_warehouse(), user_email=user)
                return {"action": "created", "context": created.model_dump(mode="json"), "held_for_review": held,
                        "private": True, "url": f"/graph/{created.id}"}
            updated = await routes.update_graph_context(context.id, data, request, routes.get_warehouse())
            return {"action": "updated", "changed": changed, "context": updated.model_dump(mode="json"),
                    "held_for_review": held}
        if not target:
            raise AuthoringError("SLUG_REQUIRED", f"A {kind} needs its slug in target")
        spec = await _check_draft(kind, target, document)
    except ValidationError as exc:
        raise AuthoringError("INVALID_DOCUMENT", "; ".join(_problems(exc))) from None
    except ValueError as exc:  # a target that is not a context id
        raise AuthoringError("INVALID_TARGET", f"target: {exc}") from None
    return await save_draft(kind, target, spec, user, actor)


async def save_draft(target: str, slug: str, spec: dict, user: str, actor: Optional[dict]) -> dict:
    from graphlagoon.services import org_library

    body = {
        "target": target,
        "slug": slug,
        "spec": spec,
        "proposed_by": {"agent": (actor or {}).get("name"), "for": user, "at": datetime.now().isoformat()},
    }
    title = f"Draft · {target.replace('_', ' ')} {slug}"
    taken = await org_library.get_any_doc(draft_slug(target, slug))
    if taken is not None and taken["kind"] != "draft":
        raise AuthoringError("DRAFT_SLUG_TAKEN", f"'{taken['slug']}' is a {taken['kind']} of the library; choose another slug", 409)
    doc = await org_library.put_doc(draft_slug(target, slug), title, json.dumps(body, indent=1, default=str), "draft")
    return {"action": "drafted", "draft": doc["slug"],
            "next": "A superuser publishes or discards it in the admin area (Library, kind draft)."}


def read_draft(doc: Optional[dict]) -> dict:
    if doc is None or doc.get("kind") != "draft":
        raise AuthoringError("DRAFT_NOT_FOUND", "No draft with that slug", 404)
    return json.loads(doc["body"])


async def publish(draft: str) -> dict:
    """The superuser's act: the draft becomes the case type or library doc, and goes."""
    from graphlagoon.services import case_types, org_library

    body = read_draft(await org_library.get_any_doc(draft))
    try:
        spec = await _check_draft(body["target"], body["slug"], body["spec"], published=True)
    except InvestigationError as exc:
        if exc.code in ("UNKNOWN_PLAYBOOK", "UNKNOWN_TEMPLATE"):
            raise AuthoringError(exc.code, f"{exc.message}: publish the draft of that doc first", 409) from None
        raise
    if body["target"] == "case_type":
        result = await case_types.put_case_type(body["slug"], spec)
    else:
        result = await org_library.put_doc(spec["slug"], spec["title"], spec["body"], spec["kind"])
    await org_library.delete_doc(draft)
    return {"target": body["target"], "slug": body["slug"], "published": result, "proposed_by": body.get("proposed_by")}


def check_draft_body(body: str) -> None:
    """A library doc of kind draft is what ``save_draft`` writes."""
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise ValueError(f"a draft is JSON: {exc}") from None
    if not isinstance(data, dict) or data.get("target") not in DRAFT_TARGETS or not data.get("slug") or not isinstance(data.get("spec"), dict):
        raise ValueError('a draft is {"target": "case_type" | "library_doc", "slug", "spec"}')

