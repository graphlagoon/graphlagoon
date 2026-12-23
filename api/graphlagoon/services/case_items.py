"""Case items (05 §1): everything in a case is an item of kind graph | table |
query | document | note with N immutable versions on the case storage
(``BlobStore``, sha256, never overwritten). A pinned version is the evidence.

Replaces investigation_{files,artifacts,evidence,sources}: an upload is a
``table/csv`` or ``document/upload`` item, a saved exploration a
``graph/exploration_ref`` (live reference), a frozen graph a ``graph/snapshot``,
the brief the single ``document/brief`` item.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import re
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from graphlagoon.middleware.auth import get_current_actor
from graphlagoon.services import investigation_storage as storage
from graphlagoon.services import text_extract
from graphlagoon.services.agent_identity import same_agent
from graphlagoon.services.cases import (
    InvestigationError,
    _session,
    add_row,
    append_event,
    author_fields,
    canonical,
    commit,
    delete_row,
    ensure_not_closed,
    get_row,
    list_rows,
    load_case,
    lock_row,
    update_row,
    write_status,
)

ITEMS = "case_items"
VERSIONS = "case_item_versions"

SUBKINDS: dict[str, tuple[str, ...]] = {
    "graph": ("exploration_ref", "snapshot", "selection", "derived", "view", "sketch"),
    "table": ("result", "csv", "enrichment", "metrics"),
    "query": ("sql", "cypher"),
    "document": ("upload", "markdown", "link", "brief"),
    "note": ("free", "anchored"),
}
DEFAULT_CONTENT_TYPES = {
    "document/markdown": "text/markdown",
    "document/brief": "text/markdown",
    "document/link": "text/plain",
    "note/free": "text/markdown",
    "note/anchored": "text/markdown",
    "table/csv": "text/csv",
}
TEXT_LIKE = ("text/", "application/json")


def _invalid(message: str) -> InvestigationError:
    return InvestigationError(422, "INVALID_ITEM", message)


def check_kind(kind: str, subkind: str) -> None:
    if subkind not in SUBKINDS.get(kind, ()):
        raise _invalid(f"Unknown item kind {kind}/{subkind}")


def check_filename(name: Optional[str]) -> str:
    name = (name or "").strip()
    if (
        not name
        or len(name) > 255
        or name.startswith(".")
        or any(c in name for c in "/\\")
        or any(ord(c) < 32 for c in name)
    ):
        raise InvestigationError(422, "INVALID_FILE_NAME", "Give the file a plain file name")
    return name


def validate_mapping(mapping: Optional[dict]) -> Optional[dict]:
    """``{as: graph, spec, extra_item_ids?}`` (a file-mapping spec, 03 §4) or
    ``{as: enrichment, spec}`` (a ``FileEnrichmentSpec``). Of the case, never a context."""
    if mapping is None:
        return None
    from pydantic import ValidationError

    from graphlagoon.models.schemas import FileEnrichmentSpec
    from graphlagoon.services import file_mapping

    how, spec = mapping.get("as"), mapping.get("spec")
    if how == "graph":
        try:
            file_mapping.validate(spec)
        except file_mapping.MappingError as exc:
            raise InvestigationError(422, "INVALID_MAPPING", str(exc))
        try:
            extra = [str(UUID(str(i))) for i in mapping.get("extra_item_ids") or []]
        except ValueError:
            raise InvestigationError(422, "INVALID_MAPPING", "extra_item_ids are the ids of the case's items") from None
        return {"as": "graph", "spec": spec, "extra_item_ids": extra}
    if how == "enrichment":
        try:
            return {"as": "enrichment", "spec": FileEnrichmentSpec.model_validate(spec).model_dump()}
        except ValidationError as exc:
            raise InvestigationError(422, "INVALID_MAPPING", str(exc.errors()[0]["msg"]))
    raise InvestigationError(422, "INVALID_MAPPING", 'mapping.as must be "graph" or "enrichment"')


def validate_graph_content(subkind: str, content: Optional[bytes]) -> None:
    """``graph/view``, ``graph/selection`` and ``graph/sketch`` have a documented
    shape (06 P8, A5, BYOD-2): a wrong one is a 422 here, not a blank canvas later.
    A ``graph/snapshot`` or ``graph/derived`` payload is whatever was saved, but
    its ``style`` (the look frozen with it) is a ``GraphLook`` when given."""
    if subkind not in ("view", "selection", "sketch", "snapshot", "derived") or content is None:
        return
    import json

    from pydantic import ValidationError

    from graphlagoon.models.schemas import CaseViewContent, GraphLook, GraphSelectionContent, GraphSketchContent

    try:
        payload = json.loads(content)
    except ValueError:
        raise InvestigationError(422, "INVALID_CONTENT", f"graph/{subkind} content is JSON")
    if subkind in ("snapshot", "derived"):
        if isinstance(payload, dict) and payload.get("style") is not None:
            try:
                GraphLook.model_validate(payload["style"])
            except ValidationError as exc:
                raise InvestigationError(422, "INVALID_CONTENT", f"graph/{subkind} style: {exc.errors()[0]['msg']}")
        return
    model = {"view": CaseViewContent, "selection": GraphSelectionContent, "sketch": GraphSketchContent}[subkind]
    try:
        model.model_validate(payload)
    except ValidationError as exc:
        err = exc.errors()[0]
        where = ".".join(str(p) for p in err["loc"]) or "content"
        raise InvestigationError(422, "INVALID_CONTENT", f"graph/{subkind} {where}: {err['msg']}")


def check_state(kind: str, state: Optional[dict]) -> None:
    """A view state fits its item: ``chart`` is a table's, ``look`` a graph item's."""
    state = state or {}
    if kind != "table" and state.get("chart"):
        raise _invalid("Only a table is seen as a chart")
    if kind != "graph" and state.get("look"):
        raise _invalid("Only a graph item has a look")


def validate_query(query: Optional[dict]) -> Optional[dict]:
    if query is None:
        return None
    from pydantic import ValidationError

    from graphlagoon.models.schemas import CaseQuerySpec

    try:
        return CaseQuerySpec.model_validate(query).model_dump()
    except ValidationError as exc:
        raise InvestigationError(422, "INVALID_QUERY", str(exc.errors()[0]["msg"]))


def serialize_version(v: Any) -> dict:
    return {
        "id": v.id,
        "item_id": v.item_id,
        "version": v.version,
        "sha256": v.sha256,
        "size_bytes": v.size_bytes,
        "content_type": v.content_type,
        "has_text": v.text_blob_key is not None,
        "run": v.run,
        "created_by": v.created_by,
        "author_kind": v.author_kind,
        "agent_token_id": v.agent_token_id,
        "agent_name": v.agent_name,
        "based_on": v.based_on or [],
        "checked_sources": v.checked_sources or [],
        "created_at": v.created_at,
        "pinned_at": v.pinned_at,
        "pinned_by": v.pinned_by,
        "pin_label": v.pin_label,
    }


def outdated_sources(version: Any, items: dict[str, Any]) -> list[dict]:
    """The sources of ``version`` that moved on since: ``[{item_id, title, version, current_version}]``.
    One a person checked at its current version is not outdated; a live item (version 0) never is."""
    checked = {str(c["item_id"]): c["version"] for c in version.checked_sources or []}
    out = []
    for s in version.based_on or []:
        source = items.get(str(s["item_id"]))
        if source is None or not s["version"]:
            continue
        if source.current_version > max(s["version"], checked.get(str(s["item_id"]), 0)):
            out.append({"item_id": s["item_id"], "title": source.title, "version": s["version"],
                        "current_version": source.current_version})
    return out


def serialize_item(item: Any, versions: list, accessible: bool = True, items: Optional[dict[str, Any]] = None) -> dict:
    """``items``: the case's items by id, to tell which sources of the latest version are outdated."""
    latest = versions[-1] if versions else None
    return {
        "id": item.id,
        "kind": item.kind,
        "subkind": item.subkind,
        "title": item.title,
        "description": item.description,
        "tags": item.tags or [],
        "status": item.status,
        "author_kind": item.author_kind,
        "author_email": item.author_email,
        "agent_token_id": item.agent_token_id,
        "agent_name": item.agent_name,
        "provenance": item.provenance or {},
        "exploration_id": item.exploration_id,
        "context_id": item.context_id,
        "query": item.query,
        "mapping": item.mapping,
        "anchor": item.anchor,
        "state": getattr(item, "state", None),
        "current_version": item.current_version,
        "position": item.position,
        "created_at": item.created_at,
        "updated_at": item.updated_at,
        "deleted_at": item.deleted_at,
        "accessible": accessible,
        "latest": serialize_version(latest) if latest else None,
        "outdated_sources": outdated_sources(latest, items or {}) if latest else [],
        "pinned": [serialize_version(v) for v in versions if v.pinned_at is not None],
    }


async def _versions_by_item(session, investigation_id: UUID) -> dict[UUID, list]:
    out: dict[UUID, list] = {}
    for v in sorted(await list_rows(session, VERSIONS, investigation_id), key=lambda v: v.version):
        out.setdefault(v.item_id, []).append(v)
    return out


async def _context_readable(context_id: Optional[UUID], user_email: str) -> bool:
    from fastapi import HTTPException

    from graphlagoon.utils.context_access import get_context_with_access

    if context_id is None:
        return True
    try:
        await get_context_with_access(context_id, user_email)
        return True
    except HTTPException:
        return False


_MEDIA_TYPE = re.compile(r"^[a-z0-9][a-z0-9!#$&^_.+-]{0,126}/[a-z0-9][a-z0-9!#$&^_.+-]{0,126}$")
_CHARSET = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,39}$")


def normalize_content_type(value: Optional[str]) -> Optional[str]:
    """One media type as the client declared it (``text/csv; charset=latin-1``),
    lowercased; anything that is not a single well-formed type (``text/plain,
    text/html``, parameters other than a charset) is None, so the file name or
    ``application/octet-stream`` decides. What is stored is what the content
    route serves."""
    if not value:
        return None
    main, _, params = value.strip().lower().partition(";")
    main = main.strip()
    if not _MEDIA_TYPE.match(main):
        return None
    params = params.strip()
    if not params:
        return main
    key, _, charset = params.partition("=")
    charset = charset.strip().strip('"')
    if key.strip() == "charset" and main.startswith("text/") and _CHARSET.match(charset):
        return f"{main}; charset={charset}"
    return main


def source_contexts(item: Any) -> set[UUID]:
    """The graph contexts an item's content comes from: its own ``context_id``
    plus, for a table derived from others (join, promote, a mapping over extra
    files), the ``provenance.context_ids`` its sources had."""
    out = {item.context_id} if item.context_id else set()
    for c in (item.provenance or {}).get("context_ids") or []:
        try:
            out.add(UUID(str(c)))
        except ValueError:
            continue
    return out


async def sources_readable(item: Any, user_email: str, cache: Optional[dict] = None) -> bool:
    """Whether the caller reads every context the item's content comes from. A
    case reader without one of them sees the item listed (``accessible:
    false``), never its content."""
    cache = {} if cache is None else cache
    for context_id in source_contexts(item):
        if context_id not in cache:
            cache[context_id] = await _context_readable(context_id, user_email)
        if not cache[context_id]:
            return False
    return True


async def ensure_sources_readable(item: Any, user_email: str) -> None:
    if not await sources_readable(item, user_email):
        raise InvestigationError(403, "SOURCE_RESTRICTED", "You don't have access to this item's context")


async def item_row(session, investigation_id: UUID, item_id: UUID, *, deleted_ok: bool = False) -> Any:
    item = await get_row(session, ITEMS, item_id)
    if item is None or item.investigation_id != investigation_id or (item.deleted_at and not deleted_ok):
        raise InvestigationError(404, "ITEM_NOT_FOUND", f"Item with id '{item_id}' not found")
    return item


async def _serialize(session, item: Any, user_email: str, versions: Optional[list] = None) -> dict:
    if versions is None:
        versions = sorted(
            [v for v in await list_rows(session, VERSIONS, item.investigation_id) if v.item_id == item.id],
            key=lambda v: v.version,
        )
    items = {}
    if versions and versions[-1].based_on:
        items = {str(i.id): i for i in await list_rows(session, ITEMS, item.investigation_id)}
    return serialize_item(item, versions, await sources_readable(item, user_email), items)


def evidence_numbers(items: list[dict]) -> dict[tuple[str, int], str]:
    """E1, E2… by pin order over the case's items, keyed ``(item_id, version)``:
    the numbers a person sees in the dossier (frontend utils/caseShortIds)."""
    pins = sorted(
        ((str(i["id"]), v["version"], str(v.get("pinned_at") or "")) for i in items for v in i.get("pinned") or []),
        key=lambda p: p[2],
    )
    return {(item_id, version): f"E{n}" for n, (item_id, version, _) in enumerate(pins, 1)}


async def list_items(
    investigation_id: UUID,
    user_email: str,
    kind: Optional[str] = None,
    status: Optional[str] = None,
    include_deleted: bool = False,
) -> list[dict]:
    async with _session() as session:
        await load_case(session, investigation_id, user_email)
        rows = await list_rows(session, ITEMS, investigation_id)
        versions = await _versions_by_item(session, investigation_id)
        readable: dict = {}
        by_id = {str(i.id): i for i in rows}
        out = []
        for item in sorted(rows, key=lambda i: (i.position, i.created_at, str(i.id))):
            if (item.deleted_at and not include_deleted) or (kind and item.kind != kind):
                continue
            if status and item.status != status:
                continue
            out.append(serialize_item(item, versions.get(item.id, []), await sources_readable(item, user_email, readable), by_id))
        return out


async def get_item(investigation_id: UUID, user_email: str, item_id: UUID) -> dict:
    async with _session() as session:
        await load_case(session, investigation_id, user_email)
        return await _serialize(session, await item_row(session, investigation_id, item_id), user_email)


# ---------------------------------------------------------------------------
# Versions: the bytes live on the case storage, content-addressed per item
# ---------------------------------------------------------------------------


def _name_of(item: Any) -> str:
    return (item.provenance or {}).get("filename") or f"{item.title}.{'json' if item.kind in ('graph', 'table') and item.subkind != 'csv' else 'md'}"


async def _sources(session, investigation_id: UUID, based_on: Optional[list], own_id: Optional[UUID] = None) -> list[dict]:
    """``based_on`` checked against the case and stamped: ``[{item_id, version}]``, the
    source's current version when none is given (0: a live item, not versioned yet)."""
    out: dict[str, dict] = {}
    for s in based_on or []:
        try:
            source_id = UUID(str(s["item_id"]))
            version = None if s.get("version") is None else int(s["version"])
        except (KeyError, TypeError, ValueError, AttributeError):
            raise InvestigationError(422, "INVALID_SOURCE", "based_on is a list of {item_id, version?}") from None
        source = await get_row(session, ITEMS, source_id)
        if source is None or source.investigation_id != investigation_id:
            raise InvestigationError(422, "INVALID_SOURCE", f"based_on names '{source_id}', which is not an item of this case")
        if source.id == own_id:
            raise InvestigationError(422, "INVALID_SOURCE", "A version is not based on its own item: its earlier versions are its history")
        # Version 0 is a live item: only while it has none.
        if version is not None and not min(1, source.current_version) <= version <= source.current_version:
            raise InvestigationError(422, "INVALID_SOURCE", f"“{source.title}” has no version {version}")
        out[str(source_id)] = {"item_id": str(source_id), "version": source.current_version if version is None else version}
    return list(out.values())


async def _check_expected(session, item: Any, expected: Optional[int], needed: bool = False) -> None:
    """409 when the item moved on since the version the writer read. ``needed``: an agent
    says which version it read before writing over someone else's."""
    if expected is not None and expected == item.current_version:
        return
    if expected is None and not (needed and item.current_version):
        return
    latest = await version_row(session, item.investigation_id, item, None) if item.current_version else None
    agent = get_current_actor()
    if expected is None and same_agent(agent, latest.agent_token_id, latest.agent_name):
        return
    who = "" if latest is None else f" by {f'agent {latest.agent_name} for ' if latest.agent_name else ''}{latest.created_by}"
    if expected is None:
        raise InvestigationError(
            409, "EXPECTED_VERSION_REQUIRED",
            f"“{item.title}” is at version {item.current_version}{who}: read it, then write with expected_version={item.current_version}",
        )
    raise InvestigationError(
        409, "ITEM_CHANGED",
        f"“{item.title}” is now at version {item.current_version}{who}, not {expected}: read it again and redo your change on it",
    )


async def _write_version(
    session,
    inv: Any,
    item: Any,
    user_email: str,
    data: bytes,
    content_type: Optional[str],
    run: Optional[dict] = None,
    received: Optional[storage.Received] = None,
    based_on: Optional[list] = None,
    expected: Optional[int] = None,
) -> Any:
    """Stores ``data`` (or the spooled ``received`` upload) as the next version.
    The blob key is the sha256: the same bytes in the same item share a blob."""
    sha = received.sha256 if received else hashlib.sha256(data).hexdigest()
    size = received.size_bytes if received else len(data)
    key = storage.version_key(inv.id, item.id, sha)
    name = _name_of(item)
    content_type = normalize_content_type(content_type) or mimetypes.guess_type(name)[0] or "application/octet-stream"
    try:
        if received is not None:
            await storage.put(key, received)
        else:
            await storage.save_new(key, data)
    except FileExistsError:
        pass  # content-addressed: the bytes are already there
    text = text_extract.extract(data, name, content_type)
    text_blob_key = None
    if text is not None:
        text_blob_key = storage.text_key(inv.id, item.id, sha)
        await storage.save_bytes(text_blob_key, text.encode("utf-8"))
    await _check_expected(session, item, expected)  # again: storing the bytes yielded to other writers
    author = author_fields(user_email)
    version = await add_row(
        session,
        VERSIONS,
        investigation_id=inv.id,
        item_id=item.id,
        version=item.current_version + 1,
        sha256=sha,
        blob_key=key,
        size_bytes=size,
        content_type=content_type,
        text_blob_key=text_blob_key,
        run=run,
        created_by=user_email,
        author_kind=author["author_kind"],
        agent_token_id=author["agent_token_id"],
        agent_name=author["agent_name"],
        based_on=based_on or [],
        created_at=datetime.now(),
    )
    await update_row(session, ITEMS, item, current_version=version.version)
    await append_event(
        session,
        inv.id,
        user_email,
        "item.version_added",
        {
            "item_id": str(item.id),
            "kind": item.kind,
            "title": item.title,
            "version": version.version,
            "sha256": sha,
            "size_bytes": size,
            **({"based_on": based_on} if based_on else {}),
            **({"run": {k: run[k] for k in ("statement_id", "row_count", "duration_ms") if k in run}} if run else {}),
        },
    )
    return version


def encode_content(content: Optional[str], content_json: Any) -> tuple[Optional[bytes], Optional[str]]:
    """JSON bodies carry text (``content``) or JSON (``content_json``)."""
    if content_json is not None:
        return canonical(content_json).encode("utf-8"), "application/json"
    if content is not None:
        return content.encode("utf-8"), None
    return None, None


async def create_item(
    investigation_id: UUID,
    user_email: str,
    data: dict,
    content: Optional[bytes] = None,
    content_type: Optional[str] = None,
    received: Optional[storage.Received] = None,
    status: Optional[str] = None,
    allow_closed: bool = False,
) -> dict:
    """Creates the item and, when there is content, its version 1. ``data`` is
    an ``ItemCreate`` dump; uploads come spooled in ``received``. ``status``
    overrides the author's default; ``allow_closed`` lets a closed case take it
    (a rendered report)."""
    kind, subkind = data["kind"], data["subkind"]
    check_kind(kind, subkind)
    provenance = dict(data.get("provenance") or {})
    if received is not None:
        provenance["filename"] = check_filename(data.get("filename") or data.get("title"))
    mapping = validate_mapping(data.get("mapping"))
    if kind == "graph":
        validate_graph_content(subkind, content)
    query = validate_query(data.get("query")) if kind == "query" else None
    if kind == "query" and query is None:
        raise _invalid("A query item needs its query")
    check_state(kind, data.get("state"))
    try:
        async with _session() as session:
            inv = await load_case(session, investigation_id, user_email, "write")
            if not allow_closed:
                ensure_not_closed(inv)
            context_id = data.get("context_id")
            exploration_id = data.get("exploration_id")
            title = (data.get("title") or "").strip()
            if subkind == "exploration_ref":
                exploration = await _exploration(session, exploration_id)
                if exploration is None:
                    raise InvestigationError(404, "EXPLORATION_NOT_FOUND", f"Exploration '{exploration_id}' not found")
                context_id = exploration.graph_context_id
                title = title or exploration.title
                if any(
                    i.exploration_id == exploration.id and i.deleted_at is None
                    for i in await list_rows(session, ITEMS, investigation_id)
                ):
                    raise InvestigationError(409, "ITEM_EXISTS", "This exploration is already in the case")
            if context_id is not None and not await _context_readable(context_id, user_email):
                raise InvestigationError(403, "FORBIDDEN", "You need read access to that graph context")
            if subkind == "brief":
                existing = next(
                    (i for i in await list_rows(session, ITEMS, investigation_id) if i.subkind == "brief" and not i.deleted_at),
                    None,
                )
                if existing is not None:
                    raise InvestigationError(409, "ITEM_EXISTS", "The case already has its brief")
            if not title:
                title = provenance.get("filename") or f"{kind}/{subkind}"
            has_content = content is not None or received is not None
            if data.get("based_on") and not has_content:
                raise InvestigationError(422, "INVALID_SOURCE", "Sources are recorded on a version: give content with based_on")
            based_on = await _sources(session, investigation_id, data.get("based_on"))
            siblings = await list_rows(session, ITEMS, investigation_id)
            item = await add_row(
                session,
                ITEMS,
                investigation_id=investigation_id,
                kind=kind,
                subkind=subkind,
                title=title[:255],
                description=data.get("description"),
                tags=data.get("tags") or [],
                status=status or write_status(inv, kind),
                provenance=provenance,
                exploration_id=exploration_id if subkind == "exploration_ref" else None,
                context_id=context_id,
                query=query,
                mapping=mapping,
                anchor=data.get("anchor"),
                state=data.get("state"),
                position=len(siblings),
                created_at=datetime.now(),
                updated_at=datetime.now(),
                **author_fields(user_email),
            )
            await append_event(
                session,
                investigation_id,
                user_email,
                "item.created",
                {
                    "item_id": str(item.id),
                    "kind": kind,
                    "subkind": subkind,
                    "title": item.title,
                    "status": item.status,
                    **({"exploration_id": str(exploration_id)} if exploration_id else {}),
                },
            )
            if has_content:
                if content is None:
                    with open(received.path, "rb") as f:
                        content = f.read()
                await _write_version(
                    session, inv, item, user_email, content,
                    content_type or DEFAULT_CONTENT_TYPES.get(f"{kind}/{subkind}"), received=received, based_on=based_on,
                )
                received = None
            await commit(session)
            return await _serialize(session, item, user_email)
    finally:
        if received is not None:
            received.discard()


async def _exploration(session, exploration_id: Optional[UUID]) -> Any:
    if exploration_id is None:
        return None
    if session is None:
        from graphlagoon.db.memory_store import get_memory_store

        return get_memory_store().get_exploration(exploration_id)
    from graphlagoon.db.models import Exploration

    return await session.get(Exploration, exploration_id)


async def add_version(
    investigation_id: UUID,
    user_email: str,
    item_id: UUID,
    content: Optional[bytes],
    content_type: Optional[str] = None,
    received: Optional[storage.Received] = None,
    run: Optional[dict] = None,
    based_on: Optional[list] = None,
    expected_version: Optional[int] = None,
) -> dict:
    """The next version. ``expected_version``: the one the writer read (409 ``ITEM_CHANGED``
    when it is no longer the current one); an agent must give it over a version it did not write."""
    try:
        async with _session() as session:
            inv = await load_case(session, investigation_id, user_email, "write")
            ensure_not_closed(inv)
            item = await item_row(session, investigation_id, item_id)
            if item.subkind == "exploration_ref":
                raise _invalid("A live exploration reference has no versions; pin it instead")
            await lock_row(session, item)
            await _check_expected(session, item, expected_version, needed=run is None and get_current_actor() is not None)
            sources = await _sources(session, investigation_id, based_on, item.id)
            if content is None:
                with open(received.path, "rb") as f:
                    content = f.read()
            if item.kind == "graph":
                validate_graph_content(item.subkind, content)
            await _write_version(
                session, inv, item, user_email, content,
                content_type or DEFAULT_CONTENT_TYPES.get(f"{item.kind}/{item.subkind}"), run=run, received=received,
                based_on=sources, expected=expected_version,
            )
            received = None
            await commit(session)
            return await _serialize(session, item, user_email)
    finally:
        if received is not None:
            received.discard()


_EDITABLE = ("title", "description", "tags", "mapping", "query", "anchor", "state", "position")


async def update_item(investigation_id: UUID, user_email: str, item_id: UUID, changes: dict) -> dict:
    changes = {k: v for k, v in changes.items() if k in _EDITABLE}
    if "mapping" in changes:
        changes["mapping"] = validate_mapping(changes["mapping"])
    if "query" in changes:
        changes["query"] = validate_query(changes["query"])
    if "title" in changes:
        changes["title"] = (changes["title"] or "").strip()[:255]
        if not changes["title"]:
            raise _invalid("Give the item a title")
    async with _session() as session:
        inv = await load_case(session, investigation_id, user_email, "write")
        ensure_not_closed(inv)
        item = await item_row(session, investigation_id, item_id)
        if get_current_actor() and item.author_kind != "agent" and {"mapping", "query"} & set(changes):
            # What a person's table maps or a person's query runs is the person's.
            raise InvestigationError(
                403, "ITEM_NOT_YOURS", "An agent changes the mapping or query only of items agents wrote; add its own instead"
            )
        if item.kind != "query" and "query" in changes:
            changes.pop("query")
        if item.kind != "table" and "mapping" in changes:
            changes.pop("mapping")
        if "state" in changes:
            check_state(item.kind, changes["state"])
        await update_row(session, ITEMS, item, **changes)
        await append_event(
            session,
            investigation_id,
            user_email,
            "item.updated",
            {"item_id": str(item_id), "title": item.title, "fields": sorted(changes)},
        )
        await commit(session)
        return await _serialize(session, item, user_email)


async def delete_item(investigation_id: UUID, user_email: str, item_id: UUID) -> dict:
    """Soft delete: the versions (and the journal) stay; the item leaves the material list."""
    async with _session() as session:
        inv = await load_case(session, investigation_id, user_email, "write")
        ensure_not_closed(inv)
        item = await item_row(session, investigation_id, item_id)
        await update_row(session, ITEMS, item, deleted_at=datetime.now())
        await append_event(
            session, investigation_id, user_email, "item.deleted",
            {"item_id": str(item_id), "kind": item.kind, "title": item.title},
        )
        await commit(session)
        return {"title": item.title, "kind": item.kind}


async def list_versions(investigation_id: UUID, user_email: str, item_id: UUID) -> list[dict]:
    async with _session() as session:
        await load_case(session, investigation_id, user_email)
        item = await item_row(session, investigation_id, item_id, deleted_ok=True)
        rows = [v for v in await list_rows(session, VERSIONS, investigation_id) if v.item_id == item.id]
        return [serialize_version(v) for v in sorted(rows, key=lambda v: v.version)]


async def version_row(session, investigation_id: UUID, item: Any, version: Optional[int]) -> Any:
    rows = [v for v in await list_rows(session, VERSIONS, investigation_id) if v.item_id == item.id]
    wanted = version or item.current_version
    row = next((v for v in rows if v.version == wanted), None)
    if row is None:
        raise InvestigationError(404, "VERSION_NOT_FOUND", f"Item '{item.id}' has no version {wanted}")
    return row


async def get_content(
    investigation_id: UUID, user_email: str, item_id: UUID, version: Optional[int] = None
) -> tuple[bytes, dict, dict]:
    """(bytes, version, item) of a version (the current one by default); the
    sha256 is checked on read."""
    async with _session() as session:
        await load_case(session, investigation_id, user_email)
        item = await item_row(session, investigation_id, item_id, deleted_ok=True)
        await ensure_sources_readable(item, user_email)
        row = await version_row(session, investigation_id, item, version)
        data = await storage.load(row.blob_key)
        if data is None:
            raise InvestigationError(404, "CONTENT_MISSING", "The stored content was not found")
        if hashlib.sha256(data).hexdigest() != row.sha256:
            raise InvestigationError(500, "CONTENT_HASH_MISMATCH", "The stored content does not match its sha256")
        return data, serialize_version(row), await _serialize(session, item, user_email)


async def get_text(
    investigation_id: UUID, user_email: str, item_id: UUID, version: Optional[int] = None
) -> tuple[Optional[str], dict]:
    """The text extraction of a version (None when the format has none)."""
    async with _session() as session:
        await load_case(session, investigation_id, user_email)
        item = await item_row(session, investigation_id, item_id, deleted_ok=True)
        await ensure_sources_readable(item, user_email)
        row = await version_row(session, investigation_id, item, version)
        if row.text_blob_key is None:
            return None, serialize_version(row)
        data = await storage.load(row.text_blob_key)
        return (data.decode("utf-8") if data is not None else None), serialize_version(row)


async def pin_version(
    investigation_id: UUID, user_email: str, item_id: UUID, version: Optional[int], label: Optional[str]
) -> dict:
    """Pins a version as evidence (immutable: a pin is never undone). A live
    exploration reference is frozen first: its snapshot becomes version n."""
    async with _session() as session:
        inv = await load_case(session, investigation_id, user_email, "write")
        ensure_not_closed(inv)
        item = await item_row(session, investigation_id, item_id)
        # Pinning a live exploration freezes (reads) it: only someone who reads its source.
        await ensure_sources_readable(item, user_email)
        if item.subkind == "exploration_ref" and version is None:
            from graphlagoon.services.case_graph import item_snapshot

            payload = await item_snapshot(session, inv, item, user_email)
            await _write_version(session, inv, item, user_email, canonical(payload).encode("utf-8"), "application/json")
        row = await version_row(session, investigation_id, item, version)
        if row.pinned_at is not None:
            raise InvestigationError(409, "ALREADY_PINNED", f"Version {row.version} is already pinned")
        await update_row(
            session, VERSIONS, row, pinned_at=datetime.now(), pinned_by=user_email, pin_label=(label or "").strip() or None
        )
        await append_event(
            session,
            investigation_id,
            user_email,
            "item.pinned",
            {"item_id": str(item_id), "title": item.title, "version": row.version, "sha256": row.sha256, "label": row.pin_label},
        )
        await commit(session)
        return serialize_version(row)


async def restore_item(investigation_id: UUID, user_email: str, item_id: UUID) -> dict:
    """Undo a removal (UX-1): the item is back in the material with its versions. Refused (409
    ``ITEM_EXISTS``) when the case meanwhile got what only exists once: the same exploration,
    or another brief."""
    async with _session() as session:
        inv = await load_case(session, investigation_id, user_email, "write")
        ensure_not_closed(inv)
        item = await item_row(session, investigation_id, item_id, deleted_ok=True)
        if item.deleted_at is None:
            return await _serialize(session, item, user_email)
        live = [i for i in await list_rows(session, ITEMS, investigation_id) if i.deleted_at is None and i.id != item.id]
        if item.exploration_id and any(i.exploration_id == item.exploration_id for i in live):
            raise InvestigationError(409, "ITEM_EXISTS", "This exploration is already in the case")
        if item.subkind == "brief" and any(i.subkind == "brief" for i in live):
            raise InvestigationError(409, "ITEM_EXISTS", "The case already has its brief")
        await update_row(session, ITEMS, item, deleted_at=None)
        await append_event(
            session, investigation_id, user_email, "item.restored",
            {"item_id": str(item_id), "kind": item.kind, "title": item.title},
        )
        await commit(session)
        return await _serialize(session, item, user_email)


async def reopen_item(investigation_id: UUID, user_email: str, item_id: UUID) -> dict:
    """A rejected suggestion becomes a suggestion again (UX-1): rejecting is no longer final.
    Only a rejected item reopens (409 ``NOT_REJECTED``)."""
    async with _session() as session:
        inv = await load_case(session, investigation_id, user_email, "write")
        ensure_not_closed(inv)
        item = await item_row(session, investigation_id, item_id)
        if item.status != "rejected":
            raise InvestigationError(409, "NOT_REJECTED", "Only a rejected item is reopened")
        await update_row(session, ITEMS, item, status="suggested")
        await append_event(
            session, investigation_id, user_email, "item.reopened",
            {"item_id": str(item_id), "title": item.title, "author_email": item.author_email},
        )
        await commit(session)
        return await _serialize(session, item, user_email)


async def set_status(investigation_id: UUID, user_email: str, item_id: UUID, status: str) -> dict:
    """confirm | reject a suggested item (people only; the route forbids agents)."""
    async with _session() as session:
        inv = await load_case(session, investigation_id, user_email, "write")
        ensure_not_closed(inv)
        item = await item_row(session, investigation_id, item_id)
        if item.status != "suggested":
            raise InvestigationError(409, "NOT_SUGGESTED", "Only a suggested item is confirmed or rejected")
        await update_row(session, ITEMS, item, status=status)
        await append_event(
            session, investigation_id, user_email, f"item.{status}",
            {"item_id": str(item_id), "title": item.title, "author_email": item.author_email},
        )
        await commit(session)
        return await _serialize(session, item, user_email)


# ---------------------------------------------------------------------------
# Brief: the single document/brief item (05 §6)
# ---------------------------------------------------------------------------


async def get_brief(investigation_id: UUID, user_email: str) -> dict:
    """``{item, text}``; a case without a brief answers item None, text ""."""
    async with _session() as session:
        await load_case(session, investigation_id, user_email)
        item = next(
            (i for i in await list_rows(session, ITEMS, investigation_id) if i.subkind == "brief" and not i.deleted_at),
            None,
        )
        if item is None:
            return {"item": None, "text": ""}
        text = ""
        if item.current_version:
            row = await version_row(session, investigation_id, item, None)
            data = await storage.load(row.blob_key)
            text = data.decode("utf-8") if data else ""
        return {"item": await _serialize(session, item, user_email), "text": text}


async def put_brief(
    investigation_id: UUID, user_email: str, text: str, expected_version: Optional[int] = None,
    based_on: Optional[list] = None,
) -> dict:
    """Creates the brief or adds a version to it; unchanged text adds nothing."""
    current = await get_brief(investigation_id, user_email)
    if current["item"] is None:
        item = await create_item(
            investigation_id, user_email,
            {"kind": "document", "subkind": "brief", "title": "Brief", "based_on": based_on}, text.encode("utf-8"), "text/markdown",
        )
        return {"item": item, "text": text}
    if current["text"] == text:
        return current
    item = await add_version(investigation_id, user_email, current["item"]["id"], text.encode("utf-8"), "text/markdown",
                             based_on=based_on, expected_version=expected_version)
    return {"item": item, "text": text}


# ---------------------------------------------------------------------------
# Search (05 §6): titles, descriptions, tags and the text of the latest version
# ---------------------------------------------------------------------------


def snippet_of(text: str, needle: str) -> Optional[str]:
    """The text around the first ``needle`` (any case), or None."""
    at = text.lower().find(needle.lower())
    if at < 0:
        return None
    start, end = max(0, at - 60), min(len(text), at + 100)
    while start > 0 and not text[start - 1].isspace():  # whole tokens: never half an identifier
        start -= 1
    while end < len(text) and not text[end].isspace():
        end += 1
    return text[start:end]


async def search(investigation_id: UUID, user_email: str, q: str, limit: int = 50) -> list[dict]:
    """shortcut: Python ``in`` over the latest text blobs; FTS/ILIKE in Postgres is F5."""
    needle = (q or "").strip().lower()
    if not needle:
        return []
    async with _session() as session:
        await load_case(session, investigation_id, user_email)
        versions = await _versions_by_item(session, investigation_id)
        readable: dict = {}  # restricted sources: found by title, never by their text
        hits = []
        for item in await list_rows(session, ITEMS, investigation_id):
            if item.deleted_at:
                continue
            fields = [item.title, item.description or "", " ".join(map(str, item.tags or []))]
            if item.query:
                fields.append(item.query.get("text") or "")
            where = "title" if any(needle in f.lower() for f in fields) else None
            snippet = None
            latest = versions.get(item.id, [])[-1:] or [None]
            if where is None and latest[0] is not None and latest[0].text_blob_key and await sources_readable(item, user_email, readable):
                data = await storage.load(latest[0].text_blob_key)
                text = data.decode("utf-8") if data else ""
                found = snippet_of(text, needle)
                if found is not None:
                    where, snippet = "text", found
            if where is not None:
                hits.append({**serialize_item(item, versions.get(item.id, [])), "match": where, "snippet": snippet})
                if len(hits) >= limit:
                    break
        return hits
