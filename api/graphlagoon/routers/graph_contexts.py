from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, Request, Depends
from uuid import UUID
from typing import TYPE_CHECKING, Optional, Union

if TYPE_CHECKING:
    from graphlagoon.db.models import GraphContext

from graphlagoon.db.database import is_database_available, get_session_maker
from graphlagoon.db.memory_store import get_memory_store, MemoryGraphContext
from graphlagoon.models.schemas import (
    EnrichmentRunRequest,
    EnrichmentRunResponse,
    DEFAULT_DATASOURCE_TYPE,
    EnrichmentLookupRequest,
    MenuActionTableRequest,
    MenuActionTableResponse,
    TableSourceRequest,
    SourceTryRequest,
    SourceTryResponse,
    GraphContextCreate,
    GraphContextUpdate,
    GraphContextResponse,
    MetricDefinition,
    ShareRequest,
    EdgeStructure,
    NodeStructure,
    PropertyColumn,
)
from graphlagoon.middleware.auth import get_current_user
from graphlagoon.services.share_groups import (
    group_shares_if_needed,
    prime_group_shares,
    validate_group_share_target,
)
from graphlagoon.utils.sharing import (
    is_group_share,
    share_match_emails,
    user_has_share_access,
    validate_share_email,
)
from graphlagoon.services import audit
from graphlagoon.services.audit import AuditAction
from graphlagoon.utils.authz import (
    can_manage,
    forbid_agents,
    can_write,
    is_superuser,
    require_permission,
)
from graphlagoon.config import get_settings
from graphlagoon.services.graph_operations import (
    DEFAULT_NODE_TYPE,
    DEFAULT_RELATIONSHIP_TYPE,
)
from graphlagoon.services.warehouse import get_warehouse_client, WarehouseClient
from graphlagoon.services.schema_drift import (
    validate_context_tables,
    ContextValidationError,
)
from graphlagoon.services.datasource import (
    DatasourceNotConfiguredError,
    UnknownDatasourceError,
    get_datasource,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/graph-contexts", tags=["graph-contexts"])


def get_warehouse() -> WarehouseClient:
    return get_warehouse_client()


async def _validate_datasource_or_400(
    datasource_type: str, datasource_name: str | None = None
) -> None:
    """Reject a context whose backend this server cannot reach.

    Creating a Neptune context on a server with no Neptune endpoint — or a
    REST context naming a connection nobody registered — would produce a
    context that fails on its first query with a confusing error; failing at
    creation says exactly what is missing.
    """
    details = {"datasource_type": datasource_type}
    if datasource_name:
        details["datasource_name"] = datasource_name
    try:
        get_datasource(datasource_type, datasource_name)
    except DatasourceNotConfiguredError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "error": {
                    "code": "DATASOURCE_NOT_CONFIGURED",
                    "message": str(e),
                    "details": details,
                }
            },
        )
    except UnknownDatasourceError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "error": {
                    "code": "UNKNOWN_DATASOURCE",
                    "message": str(e),
                    "details": details,
                }
            },
        )


async def _validate_or_400(
    warehouse: WarehouseClient,
    node_table_name: Optional[str],
    edge_table_name: str,
    node_structure: Optional[dict],
    edge_structure: Optional[dict],
) -> None:
    """Run ``validate_context_tables`` and translate a failure into the
    standard error envelope. Shared by create and update."""
    try:
        await validate_context_tables(
            warehouse,
            node_table_name,
            edge_table_name,
            node_structure,
            edge_structure,
        )
    except ContextValidationError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "error": {
                    "code": e.code,
                    "message": e.message,
                    "details": e.details,
                }
            },
        )


async def _audit_context_write(user_email: str, action: str, context, data, session=None) -> None:
    """One audit line per context create or update: who, and which fields
    changed (an agent's write carries its token, see services/audit.record)."""
    fields = sorted(data.model_dump(exclude_unset=True)) if data is not None else None
    await audit.record(
        user_email,
        action,
        resource_type="graph_context",
        resource_id=context.id,
        metadata={"title": context.title, **({"fields": fields} if fields is not None else {})},
        session=session,
    )


async def _check_enrichment_tables(request: Request, new, stored, context) -> None:
    """Attaching or changing an enrichment table takes ``context.create`` and a
    table inside the author's scope; a writer without it may only remove, and
    not a table a kept query still reads."""
    from graphlagoon.services.enrichment import (
        changed_tables,
        orphan_problem,
        provider_problem,
        scope_problem,
    )

    orphan = orphan_problem(new, stored, context)
    if orphan:
        raise HTTPException(
            status_code=400,
            detail={
                "error": {
                    "code": "ENRICHMENT_QUERY_ORPHANED",
                    "message": orphan,
                    "details": {},
                }
            },
        )
    changed = changed_tables(new, stored)
    if not changed:
        return
    await require_permission("context.create")(request)
    for spec in changed:
        refused = (spec.get("provider") or spec.get("table_provider")) and provider_problem(spec, context)
        if refused:
            raise HTTPException(
                status_code=refused.status,
                detail={"error": {"code": refused.code, "message": refused.message, "details": {}}},
            )
    problem = scope_problem(changed, context, all_tables=new)
    if problem:
        raise HTTPException(
            status_code=403,
            detail={
                "error": {
                    "code": "ENRICHMENT_SCOPE_DENIED",
                    "message": problem,
                    "details": {},
                }
            },
        )


def _normalize_typeless_types(data, context) -> None:
    """Force constant type lists when the EFFECTIVE structure has no type column.

    Mirrors the create-time normalization in ``GraphContextCreate``: an empty
    ``node_type_col``/``relationship_type_col`` means "this table has no such
    column", so the stored type lists must be the constants every node/edge
    will carry. Runs on every warehouse update (idempotent), which also
    self-heals contexts saved before this rule existed. The effective
    structure is the request's, falling back to the stored one — so a
    cluster-programs-only PATCH re-forces from what is already stored.
    """
    if (
        getattr(context, "datasource_type", None) or DEFAULT_DATASOURCE_TYPE
    ) != "sql_warehouse":
        return
    node_struct = (
        data.node_structure.model_dump()
        if data.node_structure is not None
        else (context.node_structure or {})
    )
    edge_struct = (
        data.edge_structure.model_dump()
        if data.edge_structure is not None
        else (context.edge_structure or {})
    )
    if not node_struct.get("node_type_col", "node_type"):
        data.node_types = [DEFAULT_NODE_TYPE]
    if not edge_struct.get("relationship_type_col", "relationship_type"):
        data.relationship_types = [DEFAULT_RELATIONSHIP_TYPE]


def _reject_metric_definitions_if_disabled(
    definitions: Optional[list[MetricDefinition]],
) -> None:
    """Writes of custom metrics are refused while the feature is off.

    An empty list is allowed (it is what a full-object PUT carries), so a
    client that never learned about the feature keeps working.
    """
    if definitions and not get_settings().custom_metrics_enabled:
        raise HTTPException(
            status_code=400,
            detail={
                "error": {
                    "code": "CUSTOM_METRICS_DISABLED",
                    "message": "Custom metrics are disabled on this server "
                    "(GRAPH_LAGOON_CUSTOM_METRICS_ENABLED=false)",
                    "details": {},
                }
            },
        )


async def _group_share_name(target: str) -> Optional[str]:
    """The group's name for a ``group:<uuid>`` share target (400 if it does not exist)."""
    if not is_group_share(target):
        return None
    ok, message, name = await validate_group_share_target(target)
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    return name


def context_to_response(
    context: Union["GraphContext", MemoryGraphContext],
    user_email: str = "",
) -> GraphContextResponse:
    """Convert GraphContext model to response schema.

    Every endpoint (list, get, create, update) builds its response here, so
    this is the single place the visibility rule for custom metrics lives:
    `metric_definitions` is returned only to users with write access. A
    read-only user gets an empty list — they never receive another user's
    JavaScript, so the frontend never evaluates it for them.
    """
    shared_with = [share.shared_with_email for share in context.shares]
    has_write = can_write(context.owner_email, context.shares, user_email)

    # getattr: rows/dataclasses predating the column report an empty list.
    # The feature flag hides definitions for everyone, writers included.
    raw_metric_defs = (
        (getattr(context, "metric_definitions", None) or [])
        if has_write and get_settings().custom_metrics_enabled
        else []
    )
    metric_defs = [
        MetricDefinition(**d) if isinstance(d, dict) else d for d in raw_metric_defs
    ]

    # Parse structure configs from JSON/dict
    edge_struct = context.edge_structure or {}
    node_struct = context.node_structure or {}

    # Parse property columns from JSON/list
    edge_props_raw = context.edge_properties or []
    node_props_raw = context.node_properties or []

    # Handle both dict and PropertyColumn objects
    edge_props = [
        PropertyColumn(**p) if isinstance(p, dict) else p for p in edge_props_raw
    ]
    node_props = [
        PropertyColumn(**p) if isinstance(p, dict) else p for p in node_props_raw
    ]

    return GraphContextResponse(
        id=context.id,
        title=context.title,
        description=context.description,
        tags=context.tags or [],
        # Rows predating the column report the default rather than failing.
        datasource_type=getattr(context, "datasource_type", None)
        or DEFAULT_DATASOURCE_TYPE,
        datasource_name=getattr(context, "datasource_name", None),
        edge_table_name=context.edge_table_name,
        node_table_name=context.node_table_name,
        edge_structure=(
            EdgeStructure(**edge_struct)
            if isinstance(edge_struct, dict)
            else edge_struct
        ),
        node_structure=(
            NodeStructure(**node_struct)
            if isinstance(node_struct, dict)
            else node_struct
        ),
        edge_properties=edge_props,
        node_properties=node_props,
        node_types=context.node_types or [],
        relationship_types=context.relationship_types or [],
        # `or {}` / `or []` cover rows created before the columns existed (NULL).
        default_behaviors=context.default_behaviors or {},
        cluster_programs=context.cluster_programs or [],
        context_menu_actions=context.context_menu_actions or [],
        metric_definitions=metric_defs,
        identity_keys=getattr(context, "identity_keys", None) or [],
        enrichment_tables=getattr(context, "enrichment_tables", None) or [],
        edge_semantics=getattr(context, "edge_semantics", None) or {},
        owner_email=context.owner_email,
        shared_with=shared_with,
        has_write_access=has_write,
        created_at=context.created_at,
        updated_at=context.updated_at,
    )


async def accessible_contexts(user_email: str) -> list:
    """The contexts ``user_email`` can read, newest first: owned, shared with them
    (directly or through a group), or holding an exploration shared with them.
    Shared by the list route and the agent's ``list_contexts``."""
    if not is_superuser(user_email):
        await prime_group_shares(user_email)  # group shares count as grants below

    if is_database_available():
        from sqlalchemy import select, or_
        from sqlalchemy.orm import selectinload
        from graphlagoon.db.models import (
            GraphContext,
            GraphContextShare,
            Exploration,
            ExplorationShare,
        )

        match_emails = share_match_emails(user_email)

        session_maker = get_session_maker()
        async with session_maker() as session:
            # Context IDs shared directly with user (exact, domain wildcard or public)
            ctx_share_q = select(GraphContextShare.graph_context_id).where(
                GraphContextShare.shared_with_email.in_(match_emails)
            )
            # Context IDs accessible via exploration shares
            exp_share_q = (
                select(Exploration.graph_context_id)
                .join(
                    ExplorationShare, ExplorationShare.exploration_id == Exploration.id
                )
                .where(ExplorationShare.shared_with_email.in_(match_emails))
            )

            query = select(GraphContext).options(selectinload(GraphContext.shares))
            if not is_superuser(user_email):
                query = query.where(
                    or_(
                        GraphContext.owner_email == user_email,
                        GraphContext.id.in_(ctx_share_q),
                        GraphContext.id.in_(exp_share_q),
                    )
                )
            result = await session.execute(
                query.order_by(GraphContext.updated_at.desc())
            )
            return list(result.scalars().all())

    store = get_memory_store()
    if is_superuser(user_email):
        accessible = list(store.graph_contexts.values())
    else:
        accessible = []
        for ctx in store.graph_contexts.values():
            if ctx.owner_email == user_email:
                accessible.append(ctx)
                continue
            if user_has_share_access(user_email, ctx.shares):
                accessible.append(ctx)
                continue
            # Check exploration-level shares
            for exp in store.explorations.values():
                if exp.graph_context_id == ctx.id and user_has_share_access(
                    user_email, exp.shares
                ):
                    accessible.append(ctx)
                    break

    accessible.sort(key=lambda c: c.updated_at, reverse=True)
    return accessible


@router.get("", response_model=list[GraphContextResponse])
async def list_graph_contexts(request: Request):
    """List graph contexts the user has access to.

    Returns contexts where the user:
    - Owns the context, OR
    - Has a context-level share (GraphContextShare), OR
    - Has an exploration-level share (ExplorationShare) for any exploration in the context
    """
    user_email = get_current_user(request)
    return [context_to_response(ctx, user_email) for ctx in await accessible_contexts(user_email)]


@router.post("", response_model=GraphContextResponse)
async def create_graph_context(
    request: Request,
    data: GraphContextCreate,
    warehouse: WarehouseClient = Depends(get_warehouse),
    user_email: str = Depends(require_permission("context.create")),
):
    """Create a new graph context."""
    _reject_metric_definitions_if_disabled(data.metric_definitions)

    await _validate_datasource_or_400(data.datasource_type, data.datasource_name)
    enrichment_tables = [t.model_dump() for t in data.enrichment_tables]
    await _check_enrichment_tables(request, enrichment_tables, [], data)

    # Table validation only means something for a table-backed context; a
    # schemaless graph database has nothing to check here.
    if data.datasource_type == "sql_warehouse":
        await _validate_or_400(
            warehouse,
            data.node_table_name,
            data.edge_table_name,
            data.node_structure.model_dump(),
            data.edge_structure.model_dump(),
        )

    if is_database_available():
        from graphlagoon.db.models import GraphContext

        session_maker = get_session_maker()
        async with session_maker() as session:
            context = GraphContext(
                title=data.title,
                description=data.description,
                tags=data.tags,
                datasource_type=data.datasource_type,
                datasource_name=data.datasource_name,
                edge_table_name=data.edge_table_name,
                node_table_name=data.node_table_name,
                edge_structure=data.edge_structure.model_dump(),
                node_structure=data.node_structure.model_dump(),
                edge_properties=[p.model_dump() for p in data.edge_properties],
                node_properties=[p.model_dump() for p in data.node_properties],
                node_types=data.node_types,
                relationship_types=data.relationship_types,
                default_behaviors=data.default_behaviors,
                cluster_programs=data.cluster_programs,
                context_menu_actions=data.context_menu_actions,
                metric_definitions=[m.model_dump() for m in data.metric_definitions],
                identity_keys=[k.model_dump() for k in data.identity_keys],
                enrichment_tables=enrichment_tables,
                edge_semantics=data.edge_semantics.model_dump(),
                owner_email=user_email,
            )
            session.add(context)
            await session.flush()
            await _audit_context_write(user_email, AuditAction.CONTEXT_CREATE, context, None, session)
            await session.commit()
            await session.refresh(context)
            await session.refresh(context, ["shares"])
            return context_to_response(context, user_email)
    else:
        store = get_memory_store()
        context = store.create_graph_context(
            title=data.title,
            description=data.description,
            tags=data.tags,
            datasource_type=data.datasource_type,
            datasource_name=data.datasource_name,
            edge_table_name=data.edge_table_name,
            node_table_name=data.node_table_name,
            edge_structure=data.edge_structure.model_dump(),
            node_structure=data.node_structure.model_dump(),
            edge_properties=[p.model_dump() for p in data.edge_properties],
            node_properties=[p.model_dump() for p in data.node_properties],
            node_types=data.node_types,
            relationship_types=data.relationship_types,
            default_behaviors=data.default_behaviors,
            cluster_programs=data.cluster_programs,
            context_menu_actions=data.context_menu_actions,
            metric_definitions=[m.model_dump() for m in data.metric_definitions],
            identity_keys=[k.model_dump() for k in data.identity_keys],
            enrichment_tables=enrichment_tables,
            edge_semantics=data.edge_semantics.model_dump(),
            owner_email=user_email,
        )
        await _audit_context_write(user_email, AuditAction.CONTEXT_CREATE, context, None)
        return context_to_response(context, user_email)


@router.get("/search")
async def search_graph_contexts(
    request: Request,
    q: str = Query(..., min_length=1, max_length=200),
    context_id: Optional[UUID] = Query(default=None, description="Look in this context only"),
):
    """What an agent's ``list_contexts(q)`` finds: the contexts you can read whose text,
    or whose sources (what they answer and return), have the words of ``q``. Each with
    ``matched_sources`` and, per source, the call that asks it. ``partial``: no context
    has every word, these have the most."""
    from graphlagoon.services import context_catalog

    user_email = get_current_user(request)
    readable = await accessible_contexts(user_email)
    if context_id is not None:
        readable = [c for c in readable if c.id == context_id]
    found, partial = context_catalog.search(readable, q)
    return {
        "contexts": [
            {**context_catalog.summary(context), "matched_sources": await context_catalog.matched_sources(context, entries)}
            for context, entries in found[:50]
        ],
        "total": len(found),
        "partial": partial,
    }


@router.get("/{context_id}", response_model=GraphContextResponse)
async def get_graph_context(context_id: UUID, request: Request):
    """Get a specific graph context (all contexts are globally accessible)."""
    user_email = get_current_user(request)

    if is_database_available():
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload
        from graphlagoon.db.models import GraphContext

        session_maker = get_session_maker()
        async with session_maker() as session:
            result = await session.execute(
                select(GraphContext)
                .options(selectinload(GraphContext.shares))
                .where(GraphContext.id == context_id)
            )
            context = result.scalar_one_or_none()
    else:
        store = get_memory_store()
        context = store.get_graph_context(context_id)

    if context is None:
        raise HTTPException(
            status_code=404,
            detail={
                "error": {
                    "code": "GRAPH_CONTEXT_NOT_FOUND",
                    "message": f"Graph context with id '{context_id}' not found",
                    "details": {},
                }
            },
        )

    await group_shares_if_needed(user_email, context.shares)
    return context_to_response(context, user_email)


@router.put("/{context_id}", response_model=GraphContextResponse)
async def update_graph_context(
    context_id: UUID,
    data: GraphContextUpdate,
    request: Request,
    warehouse: WarehouseClient = Depends(get_warehouse),
):
    """Update a graph context."""
    user_email = get_current_user(request)
    _reject_metric_definitions_if_disabled(data.metric_definitions)

    if is_database_available():
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload
        from graphlagoon.db.models import GraphContext

        session_maker = get_session_maker()
        async with session_maker() as session:
            result = await session.execute(
                select(GraphContext)
                .options(selectinload(GraphContext.shares))
                .where(GraphContext.id == context_id)
            )
            context = result.scalar_one_or_none()

            if context is None:
                raise HTTPException(status_code=404, detail="Graph context not found")

            # Check write access
            await group_shares_if_needed(user_email, context.shares)
            if not can_write(context.owner_email, context.shares, user_email):
                raise HTTPException(status_code=403, detail="No write access")
            if data.enrichment_tables is not None:
                await _check_enrichment_tables(
                    request,
                    [t.model_dump() for t in data.enrichment_tables],
                    context.enrichment_tables,
                    context,
                )

            _normalize_typeless_types(data, context)

            # Table names are immutable — validate the EFFECTIVE structure (new
            # if provided, else the stored one) against the existing tables, and
            # only when structure is actually part of this request; skip the
            # warehouse round-trip entirely for e.g. the cluster_programs-only
            # writer in stores/cluster.ts.
            # Warehouse-only: a schemaless graph database has no tables whose
            # columns could disagree with the structure.
            if (
                getattr(context, "datasource_type", None) or DEFAULT_DATASOURCE_TYPE
            ) == "sql_warehouse" and (
                data.node_structure is not None or data.edge_structure is not None
            ):
                await _validate_or_400(
                    warehouse,
                    context.node_table_name,
                    context.edge_table_name,
                    (
                        data.node_structure.model_dump()
                        if data.node_structure is not None
                        else context.node_structure
                    ),
                    (
                        data.edge_structure.model_dump()
                        if data.edge_structure is not None
                        else context.edge_structure
                    ),
                )

            # Update fields
            if data.title is not None:
                context.title = data.title
            if data.description is not None:
                context.description = data.description
            if data.tags is not None:
                context.tags = data.tags
            if data.edge_structure is not None:
                context.edge_structure = data.edge_structure.model_dump()
            if data.node_structure is not None:
                context.node_structure = data.node_structure.model_dump()
            if data.edge_properties is not None:
                context.edge_properties = [p.model_dump() for p in data.edge_properties]
            if data.node_properties is not None:
                context.node_properties = [p.model_dump() for p in data.node_properties]
            if data.node_types is not None:
                context.node_types = data.node_types
            if data.relationship_types is not None:
                context.relationship_types = data.relationship_types
            if data.default_behaviors is not None:
                context.default_behaviors = data.default_behaviors
            if data.cluster_programs is not None:
                context.cluster_programs = data.cluster_programs
            if data.context_menu_actions is not None:
                context.context_menu_actions = data.context_menu_actions
            if data.metric_definitions is not None:
                context.metric_definitions = [
                    m.model_dump() for m in data.metric_definitions
                ]
            if data.identity_keys is not None:
                context.identity_keys = [k.model_dump() for k in data.identity_keys]
            if data.enrichment_tables is not None:
                context.enrichment_tables = [
                    t.model_dump() for t in data.enrichment_tables
                ]
            if data.edge_semantics is not None:
                context.edge_semantics = data.edge_semantics.model_dump()

            await _audit_context_write(user_email, AuditAction.CONTEXT_UPDATE, context, data, session)
            await session.commit()
            await session.refresh(context)
            await session.refresh(context, ["shares"])
            return context_to_response(context, user_email)
    else:
        store = get_memory_store()
        context = store.get_graph_context(context_id)

        if context is None:
            raise HTTPException(status_code=404, detail="Graph context not found")

        # Check write access
        await group_shares_if_needed(user_email, context.shares)
        if not can_write(context.owner_email, context.shares, user_email):
            raise HTTPException(status_code=403, detail="No write access")
        if data.enrichment_tables is not None:
            await _check_enrichment_tables(
                request,
                [t.model_dump() for t in data.enrichment_tables],
                context.enrichment_tables,
                context,
            )

        _normalize_typeless_types(data, context)

        # Warehouse-only: a schemaless graph database has no tables whose
        # columns could disagree with the structure.
        if (
            getattr(context, "datasource_type", None) or DEFAULT_DATASOURCE_TYPE
        ) == "sql_warehouse" and (
            data.node_structure is not None or data.edge_structure is not None
        ):
            await _validate_or_400(
                warehouse,
                context.node_table_name,
                context.edge_table_name,
                (
                    data.node_structure.model_dump()
                    if data.node_structure is not None
                    else context.node_structure
                ),
                (
                    data.edge_structure.model_dump()
                    if data.edge_structure is not None
                    else context.edge_structure
                ),
            )

        # Update fields
        updates = {}
        if data.title is not None:
            updates["title"] = data.title
        if data.description is not None:
            updates["description"] = data.description
        if data.tags is not None:
            updates["tags"] = data.tags
        if data.edge_structure is not None:
            updates["edge_structure"] = data.edge_structure.model_dump()
        if data.node_structure is not None:
            updates["node_structure"] = data.node_structure.model_dump()
        if data.edge_properties is not None:
            updates["edge_properties"] = [p.model_dump() for p in data.edge_properties]
        if data.node_properties is not None:
            updates["node_properties"] = [p.model_dump() for p in data.node_properties]
        if data.node_types is not None:
            updates["node_types"] = data.node_types
        if data.relationship_types is not None:
            updates["relationship_types"] = data.relationship_types
        if data.default_behaviors is not None:
            updates["default_behaviors"] = data.default_behaviors
        if data.cluster_programs is not None:
            updates["cluster_programs"] = data.cluster_programs
        if data.context_menu_actions is not None:
            updates["context_menu_actions"] = data.context_menu_actions
        if data.metric_definitions is not None:
            updates["metric_definitions"] = [
                m.model_dump() for m in data.metric_definitions
            ]
        if data.identity_keys is not None:
            updates["identity_keys"] = [k.model_dump() for k in data.identity_keys]
        if data.enrichment_tables is not None:
            updates["enrichment_tables"] = [
                t.model_dump() for t in data.enrichment_tables
            ]
        if data.edge_semantics is not None:
            updates["edge_semantics"] = data.edge_semantics.model_dump()

        context = store.update_graph_context(context_id, **updates)
        await _audit_context_write(user_email, AuditAction.CONTEXT_UPDATE, context, data)
        return context_to_response(context, user_email)


async def _purge_style_presets(context_id: UUID) -> None:
    """Drop a deleted context's style presets, best effort.

    Same stance as the cache purge: owner-initiated cleanup, never allowed to
    fail the deletion.
    """
    from graphlagoon.services.style_presets import (
        get_style_preset_service,
        style_presets_enabled,
    )

    try:
        if not style_presets_enabled():
            return
        await get_style_preset_service().delete_context(context_id)
    except Exception as exc:
        logger.warning(
            "Failed to purge style presets for deleted context %s: %s", context_id, exc
        )


async def _purge_precomputed_graphs(context_id: UUID) -> None:
    """Drop a deleted context's precomputed graphs, best effort.

    Every provider that declares `delete_context` is asked, not just the first
    one that would have served a read: a context's entries can live in several
    backends at once.

    Deliberately not gated on who is deleting, unlike the write endpoints: this
    is cleanup the owner asked for, not authoring, and skipping it in production
    would leak volume storage permanently. Never fails the deletion — the same
    stance `_delete_snapshot_if_exists` takes in explorations.py.
    """
    from graphlagoon.services.precomputed import (
        precomputed_graphs_enabled,
        purge_context,
    )

    try:
        if not precomputed_graphs_enabled():
            return
        await purge_context(context_id)
    except Exception as exc:
        logger.warning(
            "Failed to purge precomputed graphs for deleted context %s: %s",
            context_id,
            exc,
        )


@router.delete("/{context_id}")
async def delete_graph_context(context_id: UUID, request: Request):
    """Delete a graph context."""
    user_email = get_current_user(request)

    if is_database_available():
        from sqlalchemy import select
        from graphlagoon.db.models import GraphContext

        session_maker = get_session_maker()
        async with session_maker() as session:
            result = await session.execute(
                select(GraphContext).where(GraphContext.id == context_id)
            )
            context = result.scalar_one_or_none()

            if context is None:
                raise HTTPException(status_code=404, detail="Graph context not found")

            if not can_manage(context.owner_email, user_email):
                raise HTTPException(status_code=403, detail="Only owner can delete")

            audit_meta = {"title": context.title, "owner": context.owner_email}
            await session.delete(context)
            await audit.record(
                user_email,
                AuditAction.CONTEXT_DELETE,
                resource_type="graph_context",
                resource_id=context_id,
                metadata=audit_meta,
                session=session,
            )
            await session.commit()
    else:
        store = get_memory_store()
        context = store.get_graph_context(context_id)

        if context is None:
            raise HTTPException(status_code=404, detail="Graph context not found")

        if not can_manage(context.owner_email, user_email):
            raise HTTPException(status_code=403, detail="Only owner can delete")

        audit_meta = {"title": context.title, "owner": context.owner_email}
        store.delete_graph_context(context_id)
        await audit.record(
            user_email,
            AuditAction.CONTEXT_DELETE,
            resource_type="graph_context",
            resource_id=context_id,
            metadata=audit_meta,
        )

    await _purge_precomputed_graphs(context_id)
    await _purge_style_presets(context_id)

    return {"status": "deleted"}


@router.post("/{context_id}/share", dependencies=[Depends(forbid_agents)])
async def share_graph_context(context_id: UUID, data: ShareRequest, request: Request):
    """Share a graph context with another user."""
    user_email = get_current_user(request)

    if is_database_available():
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload
        from graphlagoon.db.models import GraphContext, GraphContextShare

        session_maker = get_session_maker()
        async with session_maker() as session:
            result = await session.execute(
                select(GraphContext)
                .options(selectinload(GraphContext.shares))
                .where(GraphContext.id == context_id)
            )
            context = result.scalar_one_or_none()

            if context is None:
                raise HTTPException(status_code=404, detail="Graph context not found")

            if not can_manage(context.owner_email, user_email):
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
            for share in context.shares:
                if share.shared_with_email == data.email:
                    share.permission = data.permission
                    await audit.record(
                        user_email,
                        AuditAction.CONTEXT_SHARE,
                        resource_type="graph_context",
                        resource_id=context_id,
                        metadata={**audit_meta, "updated": True},
                        session=session,
                    )
                    await session.commit()
                    return {"status": "updated"}

            # Create new share
            share = GraphContextShare(
                graph_context_id=context_id,
                shared_with_email=data.email,
                permission=data.permission,
            )
            session.add(share)
            await audit.record(
                user_email,
                AuditAction.CONTEXT_SHARE,
                resource_type="graph_context",
                resource_id=context_id,
                metadata=audit_meta,
                session=session,
            )
            await session.commit()
    else:
        store = get_memory_store()
        context = store.get_graph_context(context_id)

        if context is None:
            raise HTTPException(status_code=404, detail="Graph context not found")

        if not can_manage(context.owner_email, user_email):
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

        store.share_graph_context(context_id, data.email, data.permission)
        await audit.record(
            user_email,
            AuditAction.CONTEXT_SHARE,
            resource_type="graph_context",
            resource_id=context_id,
            metadata={
                "with": data.email,
                "permission": data.permission,
                **({"group_name": group_name} if group_name else {}),
            },
        )

    return {"status": "shared"}


@router.delete("/{context_id}/share/{email}", dependencies=[Depends(forbid_agents)])
async def unshare_graph_context(context_id: UUID, email: str, request: Request):
    """Remove sharing for a user."""
    user_email = get_current_user(request)

    if is_database_available():
        from sqlalchemy import select
        from graphlagoon.db.models import GraphContext, GraphContextShare

        session_maker = get_session_maker()
        async with session_maker() as session:
            result = await session.execute(
                select(GraphContext).where(GraphContext.id == context_id)
            )
            context = result.scalar_one_or_none()

            if context is None:
                raise HTTPException(status_code=404, detail="Graph context not found")

            if not can_manage(context.owner_email, user_email):
                raise HTTPException(
                    status_code=403, detail="Only owner can manage sharing"
                )

            result = await session.execute(
                select(GraphContextShare).where(
                    GraphContextShare.graph_context_id == context_id,
                    GraphContextShare.shared_with_email == email,
                )
            )
            share = result.scalar_one_or_none()

            if share:
                await session.delete(share)
                await audit.record(
                    user_email,
                    AuditAction.CONTEXT_UNSHARE,
                    resource_type="graph_context",
                    resource_id=context_id,
                    metadata={"with": email},
                    session=session,
                )
                await session.commit()
    else:
        store = get_memory_store()
        context = store.get_graph_context(context_id)

        if context is None:
            raise HTTPException(status_code=404, detail="Graph context not found")

        if not can_manage(context.owner_email, user_email):
            raise HTTPException(status_code=403, detail="Only owner can manage sharing")

        store.unshare_graph_context(context_id, email)
        await audit.record(
            user_email,
            AuditAction.CONTEXT_UNSHARE,
            resource_type="graph_context",
            resource_id=context_id,
            metadata={"with": email},
        )

    return {"status": "removed"}


@router.post("/{context_id}/enrichment/{name}/lookup")
async def lookup_enrichment(
    context_id: UUID,
    name: str,
    body: EnrichmentLookupRequest,
    request: Request,
    warehouse: WarehouseClient = Depends(get_warehouse),
):
    """Declared columns of enrichment table ``name`` for a batch of node keys.
    Anyone who can read the context may look up; attaching is the author's."""
    from graphlagoon.utils.context_access import get_context_with_access

    user_email = get_current_user(request)
    context = await get_context_with_access(context_id, user_email)
    return await run_enrichment_lookup(warehouse, context, name, body.keys, user_email)


@router.post(
    "/{context_id}/menu-actions/{action_id}/table",
    response_model=MenuActionTableResponse,
)
async def run_menu_action_table(
    context_id: UUID,
    action_id: str,
    body: MenuActionTableRequest,
    request: Request,
):
    """Run a table action of the right-click menu (a ``run-query-template``
    action with ``resultMode: "table"``) for one node or edge and return its rows,
    without touching the graph. Anyone who can read the context may run it; the
    query is scoped and read-only like the Query Console's. ``running`` is polled
    and cancelled on ``.../query/table/{statement_id}``. A ``run-table-provider``
    action runs the deployer's registered table provider instead and answers at
    once (``succeeded`` or ``failed``)."""
    from graphlagoon.middleware.auth import ACCESS_TOKEN_HEADER
    from graphlagoon.services import menu_action_tables
    from graphlagoon.utils.context_access import get_context_with_access

    user_email = get_current_user(request)
    context = await get_context_with_access(context_id, user_email)
    try:
        return await menu_action_tables.run(
            context,
            user_email,
            action_id,
            body.target.model_dump(),
            body.parameters,
            body.row_limit,
            check_match=False,
            user_token=request.headers.get(ACCESS_TOKEN_HEADER, "").strip() or None,
        )
    except menu_action_tables.MenuActionError as e:
        raise HTTPException(
            status_code=e.status,
            detail={"error": {"code": e.code, "message": e.message, "details": {}}},
        )


@router.post(
    "/{context_id}/sources/{name}/table",
    response_model=MenuActionTableResponse,
)
async def run_table_source(
    context_id: UUID,
    name: str,
    body: TableSourceRequest,
    request: Request,
):
    """Ask a table source of the context (an ``enrichment_tables`` entry with a
    ``table_provider``) directly, by its name, with no right-click action:
    ``parameters`` sets the ones the source lets a caller set, ``target`` is the item
    it is about when its provider reads one. Anyone who can read the context may ask;
    the answer has the shape of a table action's (``needs_parameters``, ``succeeded``
    or ``failed``). The agent's ``query_source`` is its twin."""
    from graphlagoon.middleware.auth import ACCESS_TOKEN_HEADER
    from graphlagoon.services import menu_action_tables
    from graphlagoon.utils.context_access import get_context_with_access

    user_email = get_current_user(request)
    context = await get_context_with_access(context_id, user_email)
    try:
        return await menu_action_tables.run_source(
            context,
            user_email,
            name,
            body.parameters,
            body.target.model_dump(exclude_none=True) if body.target else None,
            body.row_limit,
            user_token=request.headers.get(ACCESS_TOKEN_HEADER, "").strip() or None,
        )
    except menu_action_tables.MenuActionError as e:
        raise HTTPException(
            status_code=e.status,
            detail={"error": {"code": e.code, "message": e.message, "details": {}}},
        )


@router.post("/{context_id}/sources/try", response_model=SourceTryResponse)
async def try_source(
    context_id: UUID,
    body: SourceTryRequest,
    request: Request,
    warehouse: WarehouseClient = Depends(get_warehouse),
):
    """One question to a source, to see what it answers. ``source`` is the name of one
    the context has (whoever can read the context may ask), or a whole entry not saved
    yet: the same checks as saving it, and nothing is kept; that needs write access and
    the "Create graph contexts" permission. ``target`` is the node or edge to ask about."""
    from types import SimpleNamespace

    from graphlagoon.middleware.auth import ACCESS_TOKEN_HEADER, get_current_actor
    from graphlagoon.services import context_catalog
    from graphlagoon.utils.context_access import get_context_with_access

    user_email = get_current_user(request)
    context = await get_context_with_access(context_id, user_email)
    asked, name = context, body.source
    if not isinstance(body.source, str):
        if not can_write(context.owner_email, context.shares, user_email):
            raise HTTPException(status_code=403, detail="No write access")
        await require_permission("context.create")(request)
        entry = body.source.model_dump()
        name = entry["name"]
        others = [t for t in context.enrichment_tables or [] if t.get("name") != name]
        await _check_enrichment_tables(request, [*others, entry], others, context)
        asked = SimpleNamespace(
            **{k: getattr(context, k, None) for k in (
                "id", "title", "description", "tags", "owner_email", "datasource_type", "datasource_name",
                "edge_table_name", "node_table_name", "edge_structure", "node_structure", "node_types",
                "relationship_types", "node_properties", "edge_properties", "identity_keys", "edge_semantics")},
            enrichment_tables=[*others, entry], trial=True,
        )
    if get_current_actor():
        await audit.record(user_email, AuditAction.AGENT_READ, resource_type="graph_context", resource_id=context.id,
                           metadata={"tool": "sources/try", "source": name})
    try:
        return await context_catalog.try_source(
            warehouse, asked, user_email, name, body.parameters,
            body.target.model_dump(exclude_none=True) if body.target else None,
            request.headers.get(ACCESS_TOKEN_HEADER, "").strip() or None, body.how)
    except context_catalog.CatalogError as e:
        raise HTTPException(
            status_code=e.status, detail={"error": {"code": e.code, "message": e.message, "details": {}}})


@router.get("/{context_id}/catalog")
async def get_context_catalog(
    context_id: UUID,
    request: Request,
    tables: list[str] = Query(default_factory=list),
    warehouse: WarehouseClient = Depends(get_warehouse),
):
    """The context as a data catalog, for whoever reads it without a graph on screen
    (an agent's ``describe_context``): its graph tables and their column mapping, node
    and relationship types, properties, the tables it authorizes and the sources its
    author declared (lookups, enrichment queries, providers). ``tables`` (repeatable,
    up to 10, each one of the context's) adds the warehouse's own metadata for those
    tables: column names, types and comments. Needs read access to the context."""
    from graphlagoon.services import context_catalog
    from graphlagoon.utils.context_access import get_context_with_access

    user_email = get_current_user(request)
    context = await get_context_with_access(context_id, user_email)
    out = await context_catalog.catalog(context)
    if tables:
        try:
            described = await context_catalog.table_columns(warehouse, context, tables)
        except context_catalog.CatalogError as e:
            raise HTTPException(
                status_code=e.status,
                detail={"error": {"code": e.code, "message": e.message, "details": {}}},
            )
        by_name = {d["table"]: d for d in described}
        for table in out["tables"]:
            if table["table"] in by_name:
                table.update(reachable=by_name[table["table"]]["reachable"],
                             columns=by_name[table["table"]]["columns"])
    return out


@router.post("/{context_id}/enrichment/{name}/run", response_model=EnrichmentRunResponse)
async def run_enrichment_query(
    context_id: UUID,
    name: str,
    body: EnrichmentRunRequest,
    request: Request,
    warehouse: WarehouseClient = Depends(get_warehouse),
):
    """Run enrichment query ``name`` over a batch of the loaded graph: the edges
    (and their endpoint nodes) or the nodes (and the edges between them) it
    targets. Anyone who can read the context may run it; writing the query is
    the author's. An entry with a ``provider`` runs the deployer's registered
    provider instead of SQL, with the same result shape."""
    from graphlagoon.services import enrichment
    from graphlagoon.utils.context_access import get_context_with_access

    user_email = get_current_user(request)
    context = await get_context_with_access(context_id, user_email)
    try:
        if enrichment.find_table(context, name).get("provider"):
            from graphlagoon.middleware.auth import ACCESS_TOKEN_HEADER

            result = await enrichment.run_provider(
                context, name, body.edges, body.nodes, user_email, body.params,
                request.headers.get(ACCESS_TOKEN_HEADER, "").strip() or None,
            )
        elif body.params:
            raise enrichment.EnrichmentError(
                400, "ENRICHMENT_PARAM_INVALID", f"'{name}' is a SQL query: it takes no parameters"
            )
        else:
            result = await enrichment.run_query(warehouse, context, name, body.edges, body.nodes)
    except enrichment.EnrichmentError as e:
        raise HTTPException(
            status_code=e.status,
            detail={"error": {"code": e.code, "message": e.message, "details": {}}},
        )
    await audit.record(
        user_email,
        AuditAction.ENRICHMENT_RUN,
        resource_type="graph_context",
        resource_id=context.id,
        metadata={
            "query": name,
            "target": result["target"],
            "edges": len(body.edges),
            "nodes": len(body.nodes),
            "rows": len(result["rows"]),
            "truncated": result["truncated"],
            **({"params": result["params"]} if result.get("params") else {}),
        },
    )
    return result


async def run_enrichment_lookup(warehouse, context, name, keys, user_email) -> dict:
    """Lookup + ``enrichment.read`` audit, shared by the route and the MCP tool."""
    from graphlagoon.services import enrichment

    try:
        result = await enrichment.lookup(warehouse, context, name, keys)
    except enrichment.EnrichmentError as e:
        raise HTTPException(
            status_code=e.status,
            detail={"error": {"code": e.code, "message": e.message, "details": {}}},
        )
    await audit.record(
        user_email,
        AuditAction.ENRICHMENT_READ,
        resource_type="graph_context",
        resource_id=context.id,
        metadata={
            "table": name,
            "keys": len(keys),
            "rows": sum(len(r) for r in result["rows"].values()),
        },
    )
    return result
