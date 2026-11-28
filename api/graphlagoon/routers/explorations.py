from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from uuid import UUID
from typing import TYPE_CHECKING, Optional, Union

if TYPE_CHECKING:
    from graphlagoon.db.models import Exploration

from graphlagoon.db.database import is_database_available, get_session_maker
from graphlagoon.db.memory_store import (
    get_memory_store,
    MemoryExploration,
    MemoryGraphContext,
)
from graphlagoon.models.schemas import (
    ExplorationCreate,
    ExplorationUpdate,
    ExplorationRemoveRequest,
    ExplorationRemoveResponse,
    ExplorationResponse,
    ExplorationState,
    GraphOverlay,
    GraphSnapshot,
    ShareRequest,
)
from graphlagoon.middleware.auth import get_current_user
from graphlagoon.services.share_groups import (
    group_shares_if_needed,
    prime_group_shares,
    validate_group_share_target,
)
from graphlagoon.utils.sharing import (
    is_group_share,
    user_has_share_access,
    validate_share_email,
)
from graphlagoon.services import audit
from graphlagoon.services.audit import AuditAction
from graphlagoon.utils.authz import (
    can_manage,
    forbid_agents,
    can_read,
    can_write,
    is_superuser,
    require_permission,
)
from graphlagoon.config import get_settings
from graphlagoon.utils.context_access import get_context_with_access

logger = logging.getLogger(__name__)

router = APIRouter(tags=["explorations"])


# ---------------------------------------------------------------------------
# Snapshot helpers
# ---------------------------------------------------------------------------


async def _persist_snapshot(
    exploration_id: UUID, snapshot: Union[GraphSnapshot, GraphOverlay], kind: str = "snapshot"
) -> None:
    """Compress and save a snapshot file (or, with ``kind="overlay"``, the user's layer).

    Raises:
        HTTPException 400: misconfiguration (missing volume path).
        HTTPException 403: Databricks permission denied.
        HTTPException 504: upstream timeout.
        HTTPException 502: network/connection error.
        HTTPException 500: unexpected storage error.
    """
    from graphlagoon.services.snapshot import (
        get_snapshot_service,
        compress_snapshot,
    )

    try:
        svc = get_snapshot_service()
        data = compress_snapshot(snapshot.model_dump())
        await (svc.save(exploration_id, data) if kind == "snapshot" else svc.save(exploration_id, data, kind=kind))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except (ConnectionError, OSError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        logger.error(
            "Unexpected snapshot save error for %s: %s",
            exploration_id,
            exc,
            exc_info=True,
        )
        raise HTTPException(
            status_code=500, detail=f"Snapshot storage error: {exc}"
        ) from exc


async def _delete_snapshot_if_exists(state: dict, exploration_id: UUID) -> None:
    """Delete the snapshot file (and the user's layer) when the exploration is
    deleted. Logs but never raises."""
    from graphlagoon.services.snapshot import get_snapshot_service

    if state.get("has_snapshot"):
        try:
            await get_snapshot_service().delete(exploration_id)
        except Exception as exc:
            logger.warning("Could not delete snapshot for exploration %s: %s", exploration_id, exc)
    if state.get("has_overlay"):
        try:
            await get_snapshot_service().delete(exploration_id, kind="overlay")
        except Exception as exc:
            logger.warning("Could not delete the layer of exploration %s: %s", exploration_id, exc)


# Code a person's browser runs on opening or querying the exploration (cluster
# programs, and the program run after each query): a person writes it, never an
# agent token, which may read untrusted case data.
PERSON_ONLY_STATE = (("clusters", "programs"), ("behaviors", "afterQueryClusterProgram"))


def keep_person_code(current: dict, new_state: dict) -> dict:
    """``new_state`` with the person-only fields of ``current`` when an agent writes."""
    from graphlagoon.middleware.auth import get_current_actor

    if get_current_actor() is None:
        return new_state
    out = dict(new_state)
    for section, key in PERSON_ONLY_STATE:
        kept = dict(out.get(section) or {})
        before = (current.get(section) or {})
        if key in before:
            kept[key] = before[key]
        else:
            kept.pop(key, None)
        if kept or out.get(section) is not None:
            out[section] = kept
    return out


def _stamp_write(current: dict, new_state: dict, user_email: str) -> dict:
    """Server-owned fields of a written state: ``revision`` + 1 and who wrote
    (the live refresh of an open page polls them; the client never sets them)."""
    from datetime import datetime

    from graphlagoon.middleware.auth import get_current_actor

    return {
        **keep_person_code(current, new_state),
        "revision": int(current.get("revision") or 0) + 1,
        "last_change": {
            "by": user_email,
            "author_kind": "agent" if get_current_actor() else "human",
            "at": datetime.now().isoformat(),
        },
    }


def _check_revision(current: dict, expected: Optional[int]) -> None:
    """409 when the writer read an older revision than the stored one."""
    stored = int(current.get("revision") or 0)
    if expected is not None and expected != stored:
        raise HTTPException(
            status_code=409,
            detail={
                "error": {
                    "code": "EXPLORATION_CHANGED",
                    "message": "The exploration changed since it was loaded (an agent or another tab saved it)",
                    "details": {"revision": stored, "last_change": current.get("last_change")},
                }
            },
        )


def exploration_to_response(
    exploration: Union["Exploration", MemoryExploration],
    user_email: str = "",
) -> ExplorationResponse:
    """Convert Exploration model to response schema."""
    shared_with = [share.shared_with_email for share in exploration.shares]
    state_data = exploration.state
    has_write = can_write(exploration.owner_email, exploration.shares, user_email)
    nodes = state_data.get("nodes") if isinstance(state_data, dict) else None
    # The state lists the nodes it laid out; a snapshot-only state keeps them in the file.
    node_count = len(nodes) if nodes else (None if (state_data or {}).get("has_snapshot") else 0)
    return ExplorationResponse(
        id=exploration.id,
        graph_context_id=exploration.graph_context_id,
        title=exploration.title,
        owner_email=exploration.owner_email,
        shared_with=shared_with,
        has_write_access=has_write,
        state=ExplorationState(**state_data)
        if isinstance(state_data, dict)
        else state_data,
        created_at=exploration.created_at,
        updated_at=exploration.updated_at,
        node_count=node_count,
    )


async def _group_share_name(target: str) -> Optional[str]:
    """The group's name for a ``group:<uuid>`` share target (400 if it does not exist)."""
    if not is_group_share(target):
        return None
    ok, message, name = await validate_group_share_target(target)
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    return name


async def check_context_access_db(session, context_id: UUID, user_email: str):
    """Check if user has access to a graph context (database mode).

    Access granted via context ownership, context share, or exploration share.
    """
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload
    from graphlagoon.db.models import GraphContext, Exploration, ExplorationShare
    from graphlagoon.utils.sharing import share_match_emails

    result = await session.execute(
        select(GraphContext)
        .options(selectinload(GraphContext.shares))
        .where(GraphContext.id == context_id)
    )
    context = result.scalar_one_or_none()

    if context is None:
        raise HTTPException(status_code=404, detail="Graph context not found")

    if is_superuser(user_email):
        return context

    if context.owner_email == user_email:
        return context

    await prime_group_shares(user_email)  # a group share may be the only grant
    if user_has_share_access(user_email, context.shares):
        return context

    # Check exploration-level shares (exact, domain wildcard, public or group)
    exp_share_result = await session.execute(
        select(ExplorationShare.id)
        .join(Exploration, ExplorationShare.exploration_id == Exploration.id)
        .where(
            Exploration.graph_context_id == context_id,
            ExplorationShare.shared_with_email.in_(share_match_emails(user_email)),
        )
        .limit(1)
    )
    if exp_share_result.scalar_one_or_none() is not None:
        return context

    raise HTTPException(status_code=403, detail="No access to this context")


async def check_context_access_memory(
    context_id: UUID, user_email: str
) -> MemoryGraphContext:
    """Check if user has access to a graph context (memory mode).

    Access granted via context ownership, context share, or exploration share.
    """
    store = get_memory_store()
    context = store.get_graph_context(context_id)

    if context is None:
        raise HTTPException(status_code=404, detail="Graph context not found")

    if is_superuser(user_email):
        return context

    if context.owner_email == user_email:
        return context

    await prime_group_shares(user_email)  # a group share may be the only grant
    if user_has_share_access(user_email, context.shares):
        return context

    # Check exploration-level shares
    for exp in store.explorations.values():
        if exp.graph_context_id == context_id and user_has_share_access(
            user_email, exp.shares
        ):
            return context

    raise HTTPException(status_code=403, detail="No access to this context")


def _page(
    explorations: list,
    user_email: str,
    q: Optional[str],
    mine: bool,
    limit: Optional[int],
    offset: int,
) -> list[ExplorationResponse]:
    """F1 (05 §4): title search, "only mine", and a window; newest first.
    shortcut: filtered in Python after the access query; paginate in SQL
    when a user owns thousands of explorations."""
    needle = (q or "").strip().lower()
    rows = [
        e
        for e in explorations
        if (not mine or e.owner_email == user_email)
        and (not needle or needle in (e.title or "").lower())
    ]
    rows = rows[offset:]
    if limit is not None:
        rows = rows[:limit]
    return [exploration_to_response(e, user_email) for e in rows]


@router.get("/api/explorations", response_model=list[ExplorationResponse])
async def list_all_explorations(
    request: Request,
    q: Optional[str] = None,
    mine: bool = False,
    limit: Optional[int] = Query(None, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """List all explorations the user has access to.

    Includes explorations from contexts the user owns/has context-level shares,
    plus explorations directly shared with the user via ExplorationShare.
    ``q`` (title), ``mine`` (owner = caller), ``limit``/``offset`` narrow it.
    """
    user_email = get_current_user(request)
    if not is_superuser(user_email):
        await prime_group_shares(user_email)  # group shares count as grants below

    if is_database_available():
        from sqlalchemy import select, or_
        from sqlalchemy.orm import selectinload
        from graphlagoon.db.models import (
            Exploration,
            GraphContext,
            GraphContextShare,
            ExplorationShare,
        )
        from graphlagoon.utils.sharing import share_match_emails

        match_emails = share_match_emails(user_email)

        session_maker = get_session_maker()
        async with session_maker() as session:
            if is_superuser(user_email):
                result = await session.execute(
                    select(Exploration)
                    .options(selectinload(Exploration.shares))
                    .order_by(Exploration.updated_at.desc())
                )
                explorations = result.scalars().all()
                return _page(explorations, user_email, q, mine, limit, offset)

            # Get all context IDs the user has access to (via ownership or
            # context share — exact, domain wildcard or public)
            contexts_result = await session.execute(
                select(GraphContext.id)
                .outerjoin(GraphContextShare)
                .where(
                    or_(
                        GraphContext.owner_email == user_email,
                        GraphContextShare.shared_with_email.in_(match_emails),
                    )
                )
            )
            accessible_context_ids = [row[0] for row in contexts_result.fetchall()]

            # Get exploration IDs directly shared with the user
            direct_exp_result = await session.execute(
                select(ExplorationShare.exploration_id).where(
                    ExplorationShare.shared_with_email.in_(match_emails)
                )
            )
            direct_exploration_ids = [row[0] for row in direct_exp_result.fetchall()]

            if not accessible_context_ids and not direct_exploration_ids:
                return []

            # Build combined query: explorations from accessible contexts + directly shared
            conditions = []
            if accessible_context_ids:
                conditions.append(
                    Exploration.graph_context_id.in_(accessible_context_ids)
                )
            if direct_exploration_ids:
                conditions.append(Exploration.id.in_(direct_exploration_ids))

            result = await session.execute(
                select(Exploration)
                .options(selectinload(Exploration.shares))
                .where(or_(*conditions))
                .order_by(Exploration.updated_at.desc())
            )
            explorations = result.scalars().all()
            return _page(explorations, user_email, q, mine, limit, offset)
    else:
        store = get_memory_store()
        if is_superuser(user_email):
            explorations = list(store.explorations.values())
        else:
            # Get accessible context IDs (via ownership or context share)
            accessible_context_ids = set()
            for ctx in store.graph_contexts.values():
                if ctx.owner_email == user_email:
                    accessible_context_ids.add(ctx.id)
                elif user_has_share_access(user_email, ctx.shares):
                    accessible_context_ids.add(ctx.id)

            # Collect explorations: from accessible contexts + directly shared
            seen_ids = set()
            explorations = []
            for e in store.explorations.values():
                if e.graph_context_id in accessible_context_ids:
                    explorations.append(e)
                    seen_ids.add(e.id)
                elif e.id not in seen_ids and user_has_share_access(
                    user_email, e.shares
                ):
                    explorations.append(e)
                    seen_ids.add(e.id)

        explorations.sort(key=lambda e: e.updated_at, reverse=True)
        return _page(explorations, user_email, q, mine, limit, offset)


@router.get(
    "/api/graph-contexts/{context_id}/explorations",
    response_model=list[ExplorationResponse],
)
async def list_explorations(context_id: UUID, request: Request):
    """List all explorations for a graph context (user must have context access)."""
    user_email = get_current_user(request)

    if is_database_available():
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload
        from graphlagoon.db.models import Exploration

        session_maker = get_session_maker()
        async with session_maker() as session:
            # Check context access
            await check_context_access_db(session, context_id, user_email)

            # Return ALL explorations for this context
            result = await session.execute(
                select(Exploration)
                .options(selectinload(Exploration.shares))
                .where(Exploration.graph_context_id == context_id)
                .order_by(Exploration.updated_at.desc())
            )
            explorations = result.scalars().all()
            await group_shares_if_needed(user_email, [s for e in explorations for s in e.shares])
            return [exploration_to_response(e, user_email) for e in explorations]
    else:
        # Check context access
        await check_context_access_memory(context_id, user_email)

        store = get_memory_store()
        explorations = [
            e for e in store.explorations.values() if e.graph_context_id == context_id
        ]
        explorations.sort(key=lambda e: e.updated_at, reverse=True)
        await group_shares_if_needed(user_email, [s for e in explorations for s in e.shares])
        return [exploration_to_response(e, user_email) for e in explorations]


@router.post(
    "/api/graph-contexts/{context_id}/explorations", response_model=ExplorationResponse
)
async def create_exploration(
    context_id: UUID,
    data: ExplorationCreate,
    request: Request,
    user_email: str = Depends(require_permission("exploration.save")),
):
    """Create a new exploration for a graph context."""

    # Build state dict, marking has_snapshot if a snapshot is provided
    state_dict = data.state.model_dump()
    if data.snapshot is not None:
        state_dict["has_snapshot"] = True
    # The user's layer is written by its own route, after the exploration exists.
    state_dict["has_overlay"] = False
    state_dict = keep_person_code({}, state_dict)

    if is_database_available():
        from sqlalchemy import select
        from graphlagoon.db.models import Exploration

        session_maker = get_session_maker()
        async with session_maker() as session:
            # Check context access
            await check_context_access_db(session, context_id, user_email)

            # Check for duplicate name in this context
            existing = await session.execute(
                select(Exploration)
                .where(Exploration.graph_context_id == context_id)
                .where(Exploration.title == data.title)
            )
            existing_exploration = existing.scalar_one_or_none()

            if existing_exploration:
                raise HTTPException(
                    status_code=409,
                    detail=f"An exploration named '{data.title}' already exists in this context",
                )

            exploration = Exploration(
                graph_context_id=context_id,
                title=data.title,
                owner_email=user_email,
                state=state_dict,
            )
            session.add(exploration)
            await session.commit()
            await session.refresh(exploration)
            await session.refresh(exploration, ["shares"])

            if data.snapshot is not None:
                await _persist_snapshot(exploration.id, data.snapshot)

            return exploration_to_response(exploration, user_email)
    else:
        # Check context access
        await check_context_access_memory(context_id, user_email)

        store = get_memory_store()

        # Check for duplicate name
        for exp in store.explorations.values():
            if exp.graph_context_id == context_id and exp.title == data.title:
                raise HTTPException(
                    status_code=409,
                    detail=f"An exploration named '{data.title}' already exists in this context",
                )

        exploration = store.create_exploration(
            graph_context_id=context_id,
            title=data.title,
            owner_email=user_email,
            state=state_dict,
        )

        if data.snapshot is not None:
            await _persist_snapshot(exploration.id, data.snapshot)

        return exploration_to_response(exploration, user_email)


@router.get("/api/explorations/{exploration_id}", response_model=ExplorationResponse)
async def get_exploration(exploration_id: UUID, request: Request):
    """Get a specific exploration.

    Access granted if user has context access OR a direct ExplorationShare.
    """
    user_email = get_current_user(request)

    if is_database_available():
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload
        from graphlagoon.db.models import Exploration

        session_maker = get_session_maker()
        async with session_maker() as session:
            result = await session.execute(
                select(Exploration)
                .options(selectinload(Exploration.shares))
                .where(Exploration.id == exploration_id)
            )
            exploration = result.scalar_one_or_none()

            if exploration is None:
                raise HTTPException(status_code=404, detail="Exploration not found")
            await group_shares_if_needed(user_email, exploration.shares)

            # Allow if user owns the exploration, has a direct share, or is superuser
            if can_read(exploration.owner_email, exploration.shares, user_email):
                return exploration_to_response(exploration, user_email)

            # Otherwise check context-level access (incl. a case's file context)
            await get_context_with_access(exploration.graph_context_id, user_email)
            return exploration_to_response(exploration, user_email)
    else:
        store = get_memory_store()
        exploration = store.get_exploration(exploration_id)

        if exploration is None:
            raise HTTPException(status_code=404, detail="Exploration not found")
        await group_shares_if_needed(user_email, exploration.shares)

        # Allow if user owns the exploration, has a direct share, or is superuser
        if can_read(exploration.owner_email, exploration.shares, user_email):
            return exploration_to_response(exploration, user_email)

        # Otherwise check context-level access (incl. a case's file context)
        await get_context_with_access(exploration.graph_context_id, user_email)
        return exploration_to_response(exploration, user_email)


@router.put("/api/explorations/{exploration_id}", response_model=ExplorationResponse)
async def update_exploration(
    exploration_id: UUID,
    data: ExplorationUpdate,
    request: Request,
    user_email: str = Depends(require_permission("exploration.save")),
):
    """Update an exploration (only owner can update)."""

    if is_database_available():
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload
        from graphlagoon.db.models import Exploration

        session_maker = get_session_maker()
        async with session_maker() as session:
            result = await session.execute(
                select(Exploration)
                .options(selectinload(Exploration.shares))
                .where(Exploration.id == exploration_id)
            )
            exploration = result.scalar_one_or_none()

            if exploration is None:
                raise HTTPException(status_code=404, detail="Exploration not found")
            await group_shares_if_needed(user_email, exploration.shares)

            if not can_write(exploration.owner_email, exploration.shares, user_email):
                raise HTTPException(
                    status_code=403,
                    detail="No write access to update exploration",
                )
            _check_revision(exploration.state or {}, data.expected_revision)

            # Check for duplicate name if title is being changed
            if data.title is not None and data.title != exploration.title:
                existing = await session.execute(
                    select(Exploration)
                    .where(Exploration.graph_context_id == exploration.graph_context_id)
                    .where(Exploration.title == data.title)
                    .where(Exploration.id != exploration_id)
                )
                if existing.scalar_one_or_none():
                    raise HTTPException(
                        status_code=409,
                        detail=f"An exploration named '{data.title}' already exists in this context",
                    )
                exploration.title = data.title

            current = dict(exploration.state or {})
            if data.state is not None:
                new_state = data.state.model_dump()
                if data.snapshot is not None:
                    new_state["has_snapshot"] = True
                # Only PUT .../overlay sets the layer flag; a state from the client keeps it.
                new_state["has_overlay"] = bool(current.get("has_overlay"))
            else:
                # title- or snapshot-only update: patch the existing state
                new_state = {**current, **({"has_snapshot": True} if data.snapshot is not None else {})}
            exploration.state = _stamp_write(current, new_state, user_email)

            await session.commit()
            await session.refresh(exploration)
            await session.refresh(exploration, ["shares"])

            if data.snapshot is not None:
                await _persist_snapshot(exploration.id, data.snapshot)

            return exploration_to_response(exploration, user_email)
    else:
        store = get_memory_store()
        exploration = store.get_exploration(exploration_id)

        if exploration is None:
            raise HTTPException(status_code=404, detail="Exploration not found")
        await group_shares_if_needed(user_email, exploration.shares)

        if not can_write(exploration.owner_email, exploration.shares, user_email):
            raise HTTPException(
                status_code=403,
                detail="No write access to update exploration",
            )
        _check_revision(exploration.state or {}, data.expected_revision)

        updates = {}

        # Check for duplicate name if title is being changed
        if data.title is not None and data.title != exploration.title:
            for exp in store.explorations.values():
                if (
                    exp.graph_context_id == exploration.graph_context_id
                    and exp.title == data.title
                    and exp.id != exploration_id
                ):
                    raise HTTPException(
                        status_code=409,
                        detail=f"An exploration named '{data.title}' already exists in this context",
                    )
            updates["title"] = data.title

        current = dict(exploration.state or {})
        if data.state is not None:
            new_state = data.state.model_dump()
            if data.snapshot is not None:
                new_state["has_snapshot"] = True
            # Only PUT .../overlay sets the layer flag; a state from the client keeps it.
            new_state["has_overlay"] = bool(current.get("has_overlay"))
        else:
            # title- or snapshot-only update: patch the existing state
            new_state = {**current, **({"has_snapshot": True} if data.snapshot is not None else {})}
        updates["state"] = _stamp_write(current, new_state, user_email)

        exploration = store.update_exploration(exploration_id, **updates)

        if data.snapshot is not None:
            await _persist_snapshot(exploration.id, data.snapshot)

        return exploration_to_response(exploration, user_email)


@router.delete("/api/explorations/{exploration_id}", dependencies=[Depends(forbid_agents)])
async def delete_exploration(exploration_id: UUID, request: Request):
    """Delete an exploration."""
    user_email = get_current_user(request)

    if is_database_available():
        from sqlalchemy import select
        from graphlagoon.db.models import Exploration

        session_maker = get_session_maker()
        async with session_maker() as session:
            result = await session.execute(
                select(Exploration).where(Exploration.id == exploration_id)
            )
            exploration = result.scalar_one_or_none()

            if exploration is None:
                raise HTTPException(status_code=404, detail="Exploration not found")

            if not can_manage(exploration.owner_email, user_email):
                raise HTTPException(status_code=403, detail="Only owner can delete")

            state = exploration.state or {}
            audit_meta = {"title": exploration.title, "owner": exploration.owner_email}
            await session.delete(exploration)
            await audit.record(
                user_email,
                AuditAction.EXPLORATION_DELETE,
                resource_type="exploration",
                resource_id=exploration_id,
                metadata=audit_meta,
                session=session,
            )
            await session.commit()

        await _delete_snapshot_if_exists(state, exploration_id)
    else:
        store = get_memory_store()
        exploration = store.get_exploration(exploration_id)

        if exploration is None:
            raise HTTPException(status_code=404, detail="Exploration not found")
        await group_shares_if_needed(user_email, exploration.shares)

        if not can_manage(exploration.owner_email, user_email):
            raise HTTPException(status_code=403, detail="Only owner can delete")

        state = exploration.state or {}
        audit_meta = {"title": exploration.title, "owner": exploration.owner_email}
        store.delete_exploration(exploration_id)
        await audit.record(
            user_email,
            AuditAction.EXPLORATION_DELETE,
            resource_type="exploration",
            resource_id=exploration_id,
            metadata=audit_meta,
        )
        await _delete_snapshot_if_exists(state, exploration_id)

    return {"status": "deleted"}


async def _readable_state(exploration_id: UUID, user_email: str) -> dict:
    """The state of an exploration the caller may read (as ``get_exploration``)."""
    if is_database_available():
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload
        from graphlagoon.db.models import Exploration

        session_maker = get_session_maker()
        async with session_maker() as session:
            result = await session.execute(
                select(Exploration)
                .options(selectinload(Exploration.shares))
                .where(Exploration.id == exploration_id)
            )
            exploration = result.scalar_one_or_none()
            if exploration is None:
                raise HTTPException(status_code=404, detail="Exploration not found")
            await group_shares_if_needed(user_email, exploration.shares)

            if not can_read(exploration.owner_email, exploration.shares, user_email):
                await check_context_access_db(
                    session, exploration.graph_context_id, user_email
                )
            return exploration.state or {}
    store = get_memory_store()
    exploration = store.get_exploration(exploration_id)
    if exploration is None:
        raise HTTPException(status_code=404, detail="Exploration not found")
    await group_shares_if_needed(user_email, exploration.shares)

    if not can_read(exploration.owner_email, exploration.shares, user_email):
        await check_context_access_memory(exploration.graph_context_id, user_email)
    return exploration.state or {}


@router.get("/api/explorations/{exploration_id}/snapshot")
async def get_exploration_snapshot(exploration_id: UUID, request: Request):
    """Return the graph snapshot (nodes + edges) for an exploration.

    Returns 404 if the exploration has no snapshot or the file is missing.
    Access control mirrors get_exploration.
    """
    user_email = get_current_user(request)
    state = await _readable_state(exploration_id, user_email)

    if not state.get("has_snapshot"):
        raise HTTPException(status_code=404, detail="This exploration has no snapshot")

    from graphlagoon.services.snapshot import get_snapshot_service, decompress_snapshot

    try:
        svc = get_snapshot_service()
    except ValueError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    data = await svc.load(exploration_id)
    if data is None:
        raise HTTPException(
            status_code=404,
            detail="Snapshot file not found (may have been deleted)",
        )

    return decompress_snapshot(data)


# ---------------------------------------------------------------------------
# The user's layer (BYOD-2): nodes, edges and enrichment files on top of the
# context's answer, in a file beside the snapshot. The context never sees it.
# ---------------------------------------------------------------------------


async def enforce_overlay_body_limit(request: Request) -> None:
    """Rejects an oversized layer from Content-Length, before the JSON is parsed."""
    limit = get_settings().exploration_overlay_max_bytes
    try:
        length = int(request.headers.get("content-length") or 0)
    except ValueError:
        return
    if length > limit:
        raise HTTPException(
            status_code=413,
            detail=f"The layer is {length} bytes; an exploration keeps at most {limit}. "
            "Keep only the columns you need, or split the file across explorations.",
        )


@router.get("/api/explorations/{exploration_id}/overlay")
async def get_exploration_overlay(exploration_id: UUID, request: Request):
    """The user's layer of an exploration: who may read the exploration reads it.
    404 when there is none."""
    user_email = get_current_user(request)
    state = await _readable_state(exploration_id, user_email)
    if not state.get("has_overlay"):
        raise HTTPException(status_code=404, detail="This exploration has no layer of its own")

    from graphlagoon.services.snapshot import get_snapshot_service, decompress_snapshot

    data = await get_snapshot_service().load(exploration_id, kind="overlay")
    if data is None:
        raise HTTPException(status_code=404, detail="The layer file is missing (it may have been deleted)")
    return decompress_snapshot(data)


@router.put(
    "/api/explorations/{exploration_id}/overlay",
    response_model=ExplorationResponse,
    dependencies=[Depends(enforce_overlay_body_limit)],
)
async def put_exploration_overlay(
    exploration_id: UUID,
    overlay: GraphOverlay,
    request: Request,
    user_email: str = Depends(require_permission("exploration.edit_graph")),
):
    """Replaces the user's layer of an exploration the caller can write; an empty
    layer removes it. The snapshot and the context are never touched."""
    import json as _json

    limit = get_settings().exploration_overlay_max_bytes
    size = len(_json.dumps(overlay.model_dump(), separators=(",", ":")))
    if size > limit:
        # Content-Length can be absent (chunked); the parsed size is the real check.
        raise HTTPException(status_code=413, detail=f"The layer is {size} bytes; an exploration keeps at most {limit}.")
    empty = overlay.is_empty()

    async def write_file(state: dict) -> None:
        if empty:
            if state.get("has_overlay"):
                from graphlagoon.services.snapshot import get_snapshot_service

                try:
                    await get_snapshot_service().delete(exploration_id, kind="overlay")
                except Exception as exc:  # the flag goes off; a stray file is harmless
                    logger.warning("Could not delete the layer of exploration %s: %s", exploration_id, exc)
        else:
            await _persist_snapshot(exploration_id, overlay, kind="overlay")

    if is_database_available():
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload
        from graphlagoon.db.models import Exploration

        session_maker = get_session_maker()
        async with session_maker() as session:
            result = await session.execute(
                select(Exploration).options(selectinload(Exploration.shares)).where(Exploration.id == exploration_id)
            )
            exploration = result.scalar_one_or_none()
            if exploration is None:
                raise HTTPException(status_code=404, detail="Exploration not found")
            await group_shares_if_needed(user_email, exploration.shares)
            if not can_write(exploration.owner_email, exploration.shares, user_email):
                raise HTTPException(status_code=403, detail="No write access to this exploration")
            # The file first: a failed write leaves the flag as it was.
            await write_file(exploration.state or {})
            exploration.state = _stamp_write(exploration.state or {}, {**(exploration.state or {}), "has_overlay": not empty}, user_email)
            await session.commit()
            await session.refresh(exploration)
            await session.refresh(exploration, ["shares"])
            return exploration_to_response(exploration, user_email)

    store = get_memory_store()
    exploration = store.get_exploration(exploration_id)
    if exploration is None:
        raise HTTPException(status_code=404, detail="Exploration not found")
    await group_shares_if_needed(user_email, exploration.shares)
    if not can_write(exploration.owner_email, exploration.shares, user_email):
        raise HTTPException(status_code=403, detail="No write access to this exploration")
    await write_file(exploration.state or {})
    exploration = store.update_exploration(
        exploration_id,
        state=_stamp_write(exploration.state or {}, {**(exploration.state or {}), "has_overlay": not empty}, user_email),
    )
    return exploration_to_response(exploration, user_email)


@router.post("/api/explorations/{exploration_id}/share", dependencies=[Depends(forbid_agents)])
async def share_exploration(exploration_id: UUID, data: ShareRequest, request: Request):
    """Share an exploration with another user."""
    user_email = get_current_user(request)

    if is_database_available():
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload
        from graphlagoon.db.models import Exploration, ExplorationShare

        session_maker = get_session_maker()
        async with session_maker() as session:
            result = await session.execute(
                select(Exploration)
                .options(selectinload(Exploration.shares))
                .where(Exploration.id == exploration_id)
            )
            exploration = result.scalar_one_or_none()

            if exploration is None:
                raise HTTPException(status_code=404, detail="Exploration not found")

            if not can_manage(exploration.owner_email, user_email):
                raise HTTPException(status_code=403, detail="Only owner can share")

            # Validate email/wildcard
            settings = get_settings()
            is_valid, error_msg = validate_share_email(
                data.email,
                settings.allowed_share_domain_list,
            )
            if not is_valid:
                raise HTTPException(status_code=400, detail=error_msg)
            group_name = await _group_share_name(data.email)

            audit_meta = {"with": data.email, "permission": data.permission}
            if group_name:
                audit_meta["group_name"] = group_name
            # Check if already shared
            for share in exploration.shares:
                if share.shared_with_email == data.email:
                    share.permission = data.permission
                    await audit.record(
                        user_email,
                        AuditAction.EXPLORATION_SHARE,
                        resource_type="exploration",
                        resource_id=exploration_id,
                        metadata={**audit_meta, "updated": True},
                        session=session,
                    )
                    await session.commit()
                    return {"status": "updated"}

            # Create new share
            share = ExplorationShare(
                exploration_id=exploration_id,
                shared_with_email=data.email,
                permission=data.permission,
            )
            session.add(share)
            await audit.record(
                user_email,
                AuditAction.EXPLORATION_SHARE,
                resource_type="exploration",
                resource_id=exploration_id,
                metadata=audit_meta,
                session=session,
            )
            await session.commit()
    else:
        store = get_memory_store()
        exploration = store.get_exploration(exploration_id)

        if exploration is None:
            raise HTTPException(status_code=404, detail="Exploration not found")

        if not can_manage(exploration.owner_email, user_email):
            raise HTTPException(status_code=403, detail="Only owner can share")

        # Validate email/wildcard
        settings = get_settings()
        is_valid, error_msg = validate_share_email(
            data.email,
            settings.allowed_share_domain_list,
        )
        if not is_valid:
            raise HTTPException(status_code=400, detail=error_msg)
        group_name = await _group_share_name(data.email)

        store.share_exploration(exploration_id, data.email, data.permission)
        await audit.record(
            user_email,
            AuditAction.EXPLORATION_SHARE,
            resource_type="exploration",
            resource_id=exploration_id,
            metadata={
                "with": data.email,
                "permission": data.permission,
                **({"group_name": group_name} if group_name else {}),
            },
        )

    return {"status": "shared"}


@router.delete("/api/explorations/{exploration_id}/share/{email}", dependencies=[Depends(forbid_agents)])
async def unshare_exploration(exploration_id: UUID, email: str, request: Request):
    """Remove sharing for an exploration."""
    user_email = get_current_user(request)

    if is_database_available():
        from sqlalchemy import select
        from graphlagoon.db.models import Exploration, ExplorationShare

        session_maker = get_session_maker()
        async with session_maker() as session:
            result = await session.execute(
                select(Exploration).where(Exploration.id == exploration_id)
            )
            exploration = result.scalar_one_or_none()

            if exploration is None:
                raise HTTPException(
                    status_code=404,
                    detail="Exploration not found",
                )

            if not can_manage(exploration.owner_email, user_email):
                raise HTTPException(
                    status_code=403,
                    detail="Only owner can manage sharing",
                )

            result = await session.execute(
                select(ExplorationShare).where(
                    ExplorationShare.exploration_id == exploration_id,
                    ExplorationShare.shared_with_email == email,
                )
            )
            share = result.scalar_one_or_none()

            if share:
                await session.delete(share)
                await audit.record(
                    user_email,
                    AuditAction.EXPLORATION_UNSHARE,
                    resource_type="exploration",
                    resource_id=exploration_id,
                    metadata={"with": email},
                    session=session,
                )
                await session.commit()
    else:
        store = get_memory_store()
        exploration = store.get_exploration(exploration_id)

        if exploration is None:
            raise HTTPException(
                status_code=404,
                detail="Exploration not found",
            )

        if not can_manage(exploration.owner_email, user_email):
            raise HTTPException(
                status_code=403,
                detail="Only owner can manage sharing",
            )

        store.unshare_exploration(exploration_id, email)
        await audit.record(
            user_email,
            AuditAction.EXPLORATION_UNSHARE,
            resource_type="exploration",
            resource_id=exploration_id,
            metadata={"with": email},
        )

    return {"status": "removed"}


@router.post("/api/explorations/{exploration_id}/remove", response_model=ExplorationRemoveResponse)
async def remove_exploration_elements(
    exploration_id: UUID,
    data: ExplorationRemoveRequest,
    user_email: str = Depends(require_permission("exploration.save")),
):
    """Delete nodes (with every edge touching them) and edges from a saved
    exploration, for good: from its saved graph and from the person's layer.
    Ids match exactly, else case-insensitively; an unknown id refuses the whole
    request (``NODE_NOT_FOUND`` / ``EDGE_NOT_FOUND``) and nothing changes. Give
    the ``revision`` you read as ``expected_revision`` to get a 409
    ``EXPLORATION_CHANGED`` instead of editing a newer save. A page with the
    exploration open picks the change up within seconds. Agents do the same
    with the MCP tool ``edit_exploration`` (``remove_node_ids`` /
    ``remove_edge_ids``)."""
    from graphlagoon.services import exploration_graph
    from graphlagoon.services.permissions import check_permission

    def fail(exc: exploration_graph.ExplorationEditError) -> HTTPException:
        return HTTPException(status_code=exc.status, detail={"error": {"code": exc.code, "message": exc.message}})

    try:
        loaded = await exploration_graph.load(exploration_id, user_email, write=True)
        _check_revision(loaded.state, data.expected_revision)
        if not loaded.state.get("has_snapshot"):
            # Never saved with a graph: the page would run its query; do the same.
            query = loaded.state.get("graph_query")
            if not query:
                raise exploration_graph.ExplorationEditError(
                    "EXPLORATION_NOT_MATERIALIZED", "Nothing is saved in this exploration yet", 409
                )
            loaded.snapshot, _ = await exploration_graph.run_graph_query(loaded.context_id, user_email, query)
        snapshot, overlay, report = exploration_graph.apply_edit(
            loaded.snapshot, loaded.overlay, {"remove_node_ids": data.node_ids, "remove_edge_ids": data.edge_ids}
        )
        if overlay is not None and not (await check_permission(user_email, "exploration.edit_graph")).allowed:
            raise exploration_graph.ExplorationEditError(
                "PERMISSION_DENIED", "Removing from your data layer needs exploration.edit_graph", 403
            )
        change = {"by": user_email, "author_kind": "person", "tool": "remove",
                  "summary": exploration_graph.summary(report)}
        saved = await exploration_graph.save(loaded, user_email, snapshot=snapshot, overlay=overlay, last_change=change)
    except exploration_graph.ExplorationEditError as exc:
        raise fail(exc) from exc
    return ExplorationRemoveResponse(
        removed_nodes=report["removed_nodes"], removed_edges=report["removed_edges"], revision=saved.state.revision
    )
