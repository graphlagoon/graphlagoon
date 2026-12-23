"""Org-wide reads for everyone signed in (05 §6, 06 §1): the playbooks of the
library and the case types. Superusers write them in ``routers/admin.py``;
agents read the same data as ``org://`` MCP resources."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from graphlagoon.models.schemas import CaseTypeResponse, OrgLibraryDoc
from graphlagoon.middleware.auth import get_current_actor, get_current_user
from graphlagoon.services import agent_guides, agent_profile, audit, authoring, case_types, config_authoring, org_library
from graphlagoon.services.audit import AuditAction
from graphlagoon.services.cases import InvestigationError
from graphlagoon.services.permissions import check_permission

router = APIRouter(prefix="/api/org", tags=["org"])


def _not_found(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=404, detail={"error": {"code": code, "message": message, "details": {}}})


@router.get("/authoring")
async def get_authoring():
    """What writing case types and library docs needs (06): the case type
    schema, the report placeholders, the mapping operators, the suggestible
    kinds and the agent's tools. The admin area's help is built from it."""
    return await authoring.catalog()


@router.get("/agent-profile")
async def get_agent_profile(request: Request):
    """Who the caller acts for and what is left to people: the person's permissions (an
    agent never has more), the token's scope when an agent asks, the acts no agent does
    (`people_only`) and where a person does what no tool does (`people_do`)."""
    return await agent_profile.profile(get_current_user(request), get_current_actor())


class ConfigDocument(BaseModel):
    kind: str
    document: dict[str, Any]
    # The context id to edit, or the slug of the case type / library doc.
    target: Optional[str] = None


def _authoring_error(exc: Exception) -> HTTPException:
    if isinstance(exc, config_authoring.AuthoringError):
        return HTTPException(exc.status, {"error": {"code": exc.code, "message": exc.message, "details": {}}})
    if isinstance(exc, InvestigationError):
        return HTTPException(exc.status_code, {"error": {"code": exc.code, "message": exc.message, "details": {}}})
    raise exc


@router.get("/agent-guides")
async def list_agent_guides():
    """The guides an AI agent reads before writing a look, label templates, icons, cluster
    programs, custom metrics, right-click actions or enrichments: `[{topic, title, summary}]`.
    The same text as the "Ask an AI" prompts, without a graph's metadata."""
    return agent_guides.list_guides()


@router.get("/agent-guides/{topic}")
async def get_agent_guide(topic: str):
    """One guide: `{topic, title, summary, markdown}`."""
    guide = agent_guides.get_guide(topic)
    if guide is None:
        topics = ", ".join(g["topic"] for g in agent_guides.list_guides())
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "GUIDE_NOT_FOUND", "message": f"No guide '{topic}'. Topics: {topics}"}},
        )
    return guide


@router.get("/config-schema/{kind}")
async def get_config_schema(kind: str):
    """The JSON Schema of a configuration kind an agent may write (`context`, `case_type`,
    `library_doc`) and what applying one does."""
    try:
        return config_authoring.describe(kind)
    except config_authoring.AuthoringError as exc:
        raise _authoring_error(exc)


@router.post("/config/validate")
async def validate_config(data: ConfigDocument, request: Request):
    """Dry run: the checks saving the document would run, and what it would do (create, update
    or draft; the fields that change; the code held for review). Writes nothing."""
    try:
        return await config_authoring.validate(data.kind, data.document, get_current_user(request), data.target)
    except config_authoring.AuthoringError as exc:
        raise _authoring_error(exc)


async def require_author(request: Request) -> str:
    """An author-scoped agent token, or a person an admin let configure through agents."""
    user = get_current_user(request)
    actor = get_current_actor()
    allowed = actor.get("scope") == "author" if actor else (await check_permission(user, "agent.author")).allowed
    if not allowed:
        raise HTTPException(403, {"error": {"code": "AUTHOR_SCOPE_REQUIRED", "message": (
            "Writing configuration needs an agent token with the author scope, minted by someone an "
            "admin allowed to (agent.author)."), "details": {}}})
    return user


@router.post("/drafts", status_code=201)
async def create_draft(data: ConfigDocument, request: Request):
    """Proposes a case type or a library doc (`target`: its slug) as a draft a superuser publishes."""
    user = await require_author(request)
    if data.kind not in config_authoring.DRAFT_TARGETS:
        raise HTTPException(422, {"error": {"code": "NOT_A_DRAFT_KIND", "message": (
            "Drafts are case_type or library_doc; a context is created directly"), "details": {}}})
    try:
        result = await config_authoring.apply(data.kind, data.document, user, get_current_actor(), data.target)
    except (config_authoring.AuthoringError, InvestigationError) as exc:
        raise _authoring_error(exc)
    await audit.record(user, AuditAction.DRAFT_WRITE, resource_type="org_library", resource_id=None,
                       metadata={"draft": result["draft"], "target": data.kind, "slug": data.target})
    return result


@router.get("/library", response_model=list[OrgLibraryDoc])
async def list_library(kind: Optional[str] = None):
    """The org library: playbooks, report templates and file mappings (`kind` filters). Built-in
    playbooks are marked `seeded`."""
    return await org_library.list_docs(kind)


@router.get("/library/{slug}", response_model=OrgLibraryDoc)
async def get_library_doc(slug: str):
    """One library doc by slug."""
    doc = await org_library.get_doc(slug)
    if doc is None:
        raise _not_found("LIBRARY_DOC_NOT_FOUND", f"No library doc '{slug}'")
    return doc


@router.get("/case-types", response_model=list[CaseTypeResponse])
async def list_case_types():
    """``general`` first, then the org's types by label."""
    return await case_types.list_case_types()


@router.get("/case-types/{slug}", response_model=CaseTypeResponse)
async def get_case_type(slug: str):
    """One case type in full: vocabulary, outcomes and actions, fields, stages, SLA hours,
    retention, notice, playbook, starter queries, report templates and trace defaults.
    `general` is built in."""
    case_type = await case_types.get_case_type(slug)
    if case_type is None:
        raise _not_found("CASE_TYPE_NOT_FOUND", f"No case type '{slug}'")
    return case_type
