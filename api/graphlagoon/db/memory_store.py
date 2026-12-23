"""In-memory storage for when database is disabled.

Provides the same interface as database models but stores data in memory.
Data is lost when the application restarts.
"""

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Deque, Dict, List, Optional
from uuid import UUID, uuid4

from graphlagoon.utils.sharing import email_matches_share, group_share_value


@dataclass
class MemoryUser:
    email: str
    display_name: str
    created_at: datetime = field(default_factory=datetime.now)
    last_seen_at: Optional[datetime] = None
    idp_claims: Optional[List[str]] = None
    idp_claims_at: Optional[datetime] = None


@dataclass
class MemoryUsageLog:
    """In-memory twin of db.models.UsageLog (the audit trail)."""

    id: UUID
    user_email: str
    action: str
    resource_type: Optional[str] = None
    resource_id: Optional[UUID] = None
    log_metadata: Optional[Dict[str, Any]] = None
    created_at: datetime = field(default_factory=datetime.now)


@dataclass
class MemoryGraphContextShare:
    id: UUID
    graph_context_id: UUID
    shared_with_email: str
    permission: str = "read"
    created_at: datetime = field(default_factory=datetime.now)


@dataclass
class MemoryGraphContext:
    id: UUID
    title: str
    # Optional because a native graph database (Neptune) context defines no
    # tables; the positional slots stay put so existing construction sites are
    # unaffected.
    edge_table_name: Optional[str]
    node_table_name: Optional[str]
    owner_email: str
    datasource_type: str = "sql_warehouse"
    # Named connection for "rest" contexts; None for the single-instance types.
    datasource_name: Optional[str] = None
    description: Optional[str] = None
    tags: List[str] = field(default_factory=list)
    edge_structure: Dict[str, str] = field(
        default_factory=lambda: {
            "edge_id_col": "edge_id",
            "src_col": "src",
            "dst_col": "dst",
            "relationship_type_col": "relationship_type",
        }
    )
    node_structure: Dict[str, str] = field(
        default_factory=lambda: {"node_id_col": "node_id", "node_type_col": "node_type"}
    )
    edge_properties: List[Dict[str, Any]] = field(default_factory=list)
    node_properties: List[Dict[str, Any]] = field(default_factory=list)
    node_types: List[str] = field(default_factory=list)
    relationship_types: List[str] = field(default_factory=list)
    default_behaviors: Dict[str, Any] = field(default_factory=dict)
    cluster_programs: List[Dict[str, Any]] = field(default_factory=list)
    context_menu_actions: List[Dict[str, Any]] = field(default_factory=list)
    metric_definitions: List[Dict[str, Any]] = field(default_factory=list)
    identity_keys: List[Dict[str, Any]] = field(default_factory=list)
    enrichment_tables: List[Dict[str, Any]] = field(default_factory=list)
    edge_semantics: Dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)
    shares: List[MemoryGraphContextShare] = field(default_factory=list)


@dataclass
class MemoryExplorationShare:
    id: UUID
    exploration_id: UUID
    shared_with_email: str
    permission: str = "read"
    created_at: datetime = field(default_factory=datetime.now)


@dataclass
class MemoryExploration:
    id: UUID
    graph_context_id: UUID
    title: str
    owner_email: str
    state: Dict[str, Any]
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)
    shares: List[MemoryExplorationShare] = field(default_factory=list)


@dataclass
class MemoryQueryTemplate:
    id: UUID
    graph_context_id: UUID
    owner_email: str
    name: str
    query_type: str  # "cypher" | "sql"
    query: str
    description: Optional[str] = None
    parameters: List[Dict[str, Any]] = field(default_factory=list)
    options: Dict[str, Any] = field(default_factory=dict)
    visibility: str = "shared"  # "shared" | "private"
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)


@dataclass
class MemoryGroupMember:
    """In-memory twin of db.models.GroupMember."""

    id: UUID
    group_id: UUID
    kind: str  # "email" | "databricks_group"
    value: str  # lowercased
    created_at: datetime = field(default_factory=datetime.now)


@dataclass
class MemoryGroup:
    """In-memory twin of db.models.Group (members inline, like shares)."""

    id: UUID
    name: str
    description: Optional[str] = None
    members: List[MemoryGroupMember] = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)


@dataclass
class MemoryPermissionRule:
    """In-memory twin of db.models.PermissionRule."""

    id: UUID
    permission_id: str
    group_id: UUID
    effect: str  # "allow" | "deny"
    created_at: datetime = field(default_factory=datetime.now)


@dataclass
class MemoryInvestigationShare:
    id: UUID
    investigation_id: UUID
    email: str
    role: str = "reader"
    created_at: datetime = field(default_factory=datetime.now)


@dataclass
class MemoryInvestigation:
    """In-memory twin of db.models.Investigation (shares inline)."""

    id: UUID
    title: str
    owner_email: str
    description: Optional[str] = None
    case_type: str = "general"
    fields: Dict[str, Any] = field(default_factory=dict)
    external_ref: Optional[str] = None
    status: str = "open"
    assignee_email: Optional[str] = None
    occurred_at: Optional[datetime] = None
    alert_at: Optional[datetime] = None
    sla_hours: Optional[Dict[str, Any]] = None
    tags: List[Any] = field(default_factory=list)
    settings: Dict[str, Any] = field(default_factory=dict)
    state: Dict[str, Any] = field(default_factory=dict)
    stage: Optional[str] = None
    decisions: List[Any] = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)
    shares: List[MemoryInvestigationShare] = field(default_factory=list)


@dataclass
class MemoryCaseItem:
    id: UUID
    investigation_id: UUID
    kind: str
    subkind: str
    title: str
    author_email: str
    description: Optional[str] = None
    tags: List[Any] = field(default_factory=list)
    status: str = "confirmed"
    author_kind: str = "human"
    agent_token_id: Optional[UUID] = None
    agent_name: Optional[str] = None
    provenance: Dict[str, Any] = field(default_factory=dict)
    exploration_id: Optional[UUID] = None
    context_id: Optional[UUID] = None
    query: Optional[Dict[str, Any]] = None
    mapping: Optional[Dict[str, Any]] = None
    anchor: Optional[Dict[str, Any]] = None
    state: Optional[Dict[str, Any]] = None
    current_version: int = 0
    position: int = 0
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)
    deleted_at: Optional[datetime] = None


@dataclass
class MemoryCaseItemVersion:
    id: UUID
    investigation_id: UUID
    item_id: UUID
    version: int
    sha256: str
    blob_key: str
    size_bytes: int
    content_type: str
    created_by: str
    text_blob_key: Optional[str] = None
    run: Optional[Dict[str, Any]] = None
    author_kind: str = "human"
    agent_token_id: Optional[UUID] = None
    agent_name: Optional[str] = None
    based_on: List[Any] = field(default_factory=list)
    checked_sources: List[Any] = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.now)
    pinned_at: Optional[datetime] = None
    pinned_by: Optional[str] = None
    pin_label: Optional[str] = None


@dataclass
class MemoryCaseAnnotation:
    id: UUID
    investigation_id: UUID
    kind: str
    author_email: str
    targets: List[Any] = field(default_factory=list)
    value: Dict[str, Any] = field(default_factory=dict)
    reason: Optional[str] = None
    status: str = "confirmed"
    author_kind: str = "human"
    agent_token_id: Optional[UUID] = None
    agent_name: Optional[str] = None
    confirmed_by: Optional[str] = None
    confirmed_at: Optional[datetime] = None
    created_at: datetime = field(default_factory=datetime.now)


@dataclass
class MemoryCaseEntity:
    id: UUID
    investigation_id: UUID
    uid: str = ""
    stamp: str = ""
    entity: Optional[str] = None
    node_type: Optional[str] = None
    label: Optional[str] = None
    updated_at: datetime = field(default_factory=datetime.now)


@dataclass
class MemoryInvestigationEvent:
    id: UUID
    investigation_id: UUID
    actor_email: str
    kind: str
    payload: Dict[str, Any] = field(default_factory=dict)
    actor_kind: str = "human"
    agent_token_id: Optional[UUID] = None
    agent_name: Optional[str] = None
    created_at: datetime = field(default_factory=datetime.now)


@dataclass
class MemoryAgentToken:
    id: UUID
    owner_email: str
    name: str
    token_hash: str
    expires_at: datetime
    scope: str = "user"
    investigation_ids: List[str] = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.now)
    revoked_at: Optional[datetime] = None
    last_used_at: Optional[datetime] = None
    kind: str = "manual"
    client_id: Optional[str] = None
    resource: Optional[str] = None
    refresh_hash: Optional[str] = None
    access_expires_at: Optional[datetime] = None


@dataclass
class MemoryOAuthGrant:
    """In-memory twin of db.models.OAuthGrant (single process only)."""

    id: str
    kind: str
    client_id: str
    data: Dict[str, Any]
    expires_at: datetime
    browser_hash: Optional[str] = None
    owner_email: Optional[str] = None


@dataclass
class MemoryCaseType:
    slug: str
    spec: Dict[str, Any] = field(default_factory=dict)
    updated_at: datetime = field(default_factory=datetime.now)


@dataclass
class MemoryOrgLibrary:
    slug: str
    title: str
    body: str
    kind: str = "playbook"
    updated_at: datetime = field(default_factory=datetime.now)


# Child tables of an investigation: table name -> dataclass. Each lives in the
# store attribute of the same name, keyed by id; generic CRUD below serves all.
INVESTIGATION_CHILDREN: Dict[str, type] = {
    "case_items": MemoryCaseItem,
    "case_item_versions": MemoryCaseItemVersion,
    "case_annotations": MemoryCaseAnnotation,
    "case_entities": MemoryCaseEntity,
    "investigation_events": MemoryInvestigationEvent,
}


USAGE_LOG_MAX_ENTRIES = 10_000


class InMemoryStore:
    """In-memory storage for GraphContexts and Explorations."""

    _instance: Optional["InMemoryStore"] = None

    def __init__(self):
        self.users: Dict[str, MemoryUser] = {}
        self.graph_contexts: Dict[UUID, MemoryGraphContext] = {}
        # (context id, source name) -> the row of services/source_status.py
        self.source_status: Dict[tuple, Dict[str, Any]] = {}
        self.explorations: Dict[UUID, MemoryExploration] = {}
        self.query_templates: Dict[UUID, MemoryQueryTemplate] = {}
        self.groups: Dict[UUID, MemoryGroup] = {}
        # permission_id -> "everyone" | "restricted"; absent ⇒ "everyone"
        self.permission_modes: Dict[str, str] = {}
        self.permission_rules: Dict[UUID, MemoryPermissionRule] = {}
        self.investigations: Dict[UUID, MemoryInvestigation] = {}
        self.case_items: Dict[UUID, MemoryCaseItem] = {}
        self.case_item_versions: Dict[UUID, MemoryCaseItemVersion] = {}
        self.case_annotations: Dict[UUID, MemoryCaseAnnotation] = {}
        self.case_entities: Dict[UUID, MemoryCaseEntity] = {}
        self.investigation_events: Dict[UUID, MemoryInvestigationEvent] = {}
        self.case_types: Dict[str, MemoryCaseType] = {}
        self.org_library: Dict[str, MemoryOrgLibrary] = {}
        self.agent_tokens: Dict[UUID, MemoryAgentToken] = {}
        self.oauth_clients: Dict[str, Dict[str, Any]] = {}  # client_id -> info JSON
        self.oauth_grants: Dict[str, MemoryOAuthGrant] = {}
        # token id -> monotonic timestamps of its requests in the last minute (rate limit)
        self.agent_request_times: Dict[UUID, Deque[float]] = {}
        # Audit trail, newest last. Bounded so a long-running dev server
        # cannot grow without limit; the admin area reads it newest first.
        self.usage_logs: Deque[MemoryUsageLog] = deque(maxlen=USAGE_LOG_MAX_ENTRIES)

    @classmethod
    def get_instance(cls) -> "InMemoryStore":
        """Get singleton instance of the store."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset(cls):
        """Reset the store (useful for testing)."""
        cls._instance = None

    # User operations
    def ensure_user(self, email: str) -> MemoryUser:
        """Ensure user exists, create if not."""
        if email not in self.users:
            self.users[email] = MemoryUser(
                email=email, display_name=email.split("@")[0]
            )
        return self.users[email]

    # GraphContext operations
    def create_graph_context(
        self,
        title: str,
        edge_table_name: Optional[str],
        node_table_name: Optional[str],
        owner_email: str,
        datasource_type: str = "sql_warehouse",
        datasource_name: Optional[str] = None,
        description: Optional[str] = None,
        tags: Optional[List[str]] = None,
        edge_structure: Optional[Dict[str, str]] = None,
        node_structure: Optional[Dict[str, str]] = None,
        edge_properties: Optional[List[Dict[str, Any]]] = None,
        node_properties: Optional[List[Dict[str, Any]]] = None,
        node_types: Optional[List[str]] = None,
        relationship_types: Optional[List[str]] = None,
        default_behaviors: Optional[Dict[str, Any]] = None,
        cluster_programs: Optional[List[Dict[str, Any]]] = None,
        context_menu_actions: Optional[List[Dict[str, Any]]] = None,
        metric_definitions: Optional[List[Dict[str, Any]]] = None,
        identity_keys: Optional[List[Dict[str, Any]]] = None,
        enrichment_tables: Optional[List[Dict[str, Any]]] = None,
        edge_semantics: Optional[Dict[str, Any]] = None,
    ) -> MemoryGraphContext:
        """Create a new graph context."""
        context_id = uuid4()
        context = MemoryGraphContext(
            id=context_id,
            title=title,
            edge_table_name=edge_table_name,
            node_table_name=node_table_name,
            owner_email=owner_email,
            datasource_type=datasource_type,
            datasource_name=datasource_name,
            description=description,
            tags=tags or [],
            edge_structure=edge_structure
            or {
                "edge_id_col": "edge_id",
                "src_col": "src",
                "dst_col": "dst",
                "relationship_type_col": "relationship_type",
            },
            node_structure=node_structure
            or {"node_id_col": "node_id", "node_type_col": "node_type"},
            edge_properties=edge_properties or [],
            node_properties=node_properties or [],
            node_types=node_types or [],
            relationship_types=relationship_types or [],
            default_behaviors=default_behaviors or {},
            cluster_programs=cluster_programs or [],
            context_menu_actions=context_menu_actions or [],
            metric_definitions=metric_definitions or [],
            identity_keys=identity_keys or [],
            enrichment_tables=enrichment_tables or [],
            edge_semantics=edge_semantics or {},
        )
        self.graph_contexts[context_id] = context
        return context

    def get_graph_context(self, context_id: UUID) -> Optional[MemoryGraphContext]:
        """Get a graph context by ID."""
        return self.graph_contexts.get(context_id)

    def list_graph_contexts(self, user_email: str) -> List[MemoryGraphContext]:
        """List graph contexts accessible by a user."""
        result = []
        for context in self.graph_contexts.values():
            if context.owner_email == user_email:
                result.append(context)
            elif any(
                email_matches_share(user_email, s.shared_with_email)
                for s in context.shares
            ):
                result.append(context)
        return sorted(result, key=lambda c: c.updated_at, reverse=True)

    def update_graph_context(
        self, context_id: UUID, **kwargs
    ) -> Optional[MemoryGraphContext]:
        """Update a graph context."""
        context = self.graph_contexts.get(context_id)
        if context is None:
            return None

        for key, value in kwargs.items():
            if hasattr(context, key) and value is not None:
                setattr(context, key, value)
        context.updated_at = datetime.now()
        return context

    def delete_graph_context(self, context_id: UUID) -> bool:
        """Delete a graph context and its explorations."""
        if context_id not in self.graph_contexts:
            return False

        # Collect explorations with snapshots before deleting them
        to_delete = [
            eid
            for eid, exp in self.explorations.items()
            if exp.graph_context_id == context_id
        ]
        snapshot_ids = [
            eid for eid in to_delete if self.explorations[eid].state.get("has_snapshot")
        ]
        # The user's layer (BYOD-2) lives in a file of its own beside the snapshot.
        overlay_ids = [
            eid for eid in to_delete if self.explorations[eid].state.get("has_overlay")
        ]

        for eid in to_delete:
            del self.explorations[eid]
        self.source_status = {k: v for k, v in self.source_status.items() if k[0] != context_id}
        self._null_source_explorations(set(to_delete))

        del self.graph_contexts[context_id]

        # Best-effort snapshot file cleanup (fire-and-forget via asyncio)
        if snapshot_ids or overlay_ids:
            import asyncio
            import logging

            _log = logging.getLogger(__name__)

            async def _cleanup():
                try:
                    from graphlagoon.services.snapshot import get_snapshot_service

                    svc = get_snapshot_service()
                    for eid in snapshot_ids:
                        try:
                            await svc.delete(eid)
                        except Exception as exc:
                            _log.warning("Could not delete snapshot %s: %s", eid, exc)
                    for eid in overlay_ids:
                        try:
                            await svc.delete(eid, kind="overlay")
                        except Exception as exc:
                            _log.warning("Could not delete the layer of %s: %s", eid, exc)
                except Exception as exc:
                    _log.warning("Snapshot cleanup failed: %s", exc)

            try:
                loop = asyncio.get_running_loop()
                loop.create_task(_cleanup())
            except RuntimeError:
                pass  # No running event loop (e.g. tests) — skip cleanup

        return True

    def share_graph_context(
        self, context_id: UUID, shared_with_email: str, permission: str = "read"
    ) -> Optional[MemoryGraphContextShare]:
        """Share a graph context with another user."""
        context = self.graph_contexts.get(context_id)
        if context is None:
            return None

        # Check if already shared
        for share in context.shares:
            if share.shared_with_email == shared_with_email:
                share.permission = permission
                return share

        share = MemoryGraphContextShare(
            id=uuid4(),
            graph_context_id=context_id,
            shared_with_email=shared_with_email,
            permission=permission,
        )
        context.shares.append(share)
        return share

    def unshare_graph_context(self, context_id: UUID, shared_with_email: str) -> bool:
        """Remove sharing for a graph context."""
        context = self.graph_contexts.get(context_id)
        if context is None:
            return False

        context.shares = [
            s for s in context.shares if s.shared_with_email != shared_with_email
        ]
        return True

    # Exploration operations
    def create_exploration(
        self,
        graph_context_id: UUID,
        title: str,
        owner_email: str,
        state: Dict[str, Any],
    ) -> Optional[MemoryExploration]:
        """Create a new exploration."""
        if graph_context_id not in self.graph_contexts:
            return None

        exploration_id = uuid4()
        exploration = MemoryExploration(
            id=exploration_id,
            graph_context_id=graph_context_id,
            title=title,
            owner_email=owner_email,
            state=state,
        )
        self.explorations[exploration_id] = exploration
        return exploration

    def get_exploration(self, exploration_id: UUID) -> Optional[MemoryExploration]:
        """Get an exploration by ID."""
        return self.explorations.get(exploration_id)

    def list_explorations(
        self, user_email: str, graph_context_id: Optional[UUID] = None
    ) -> List[MemoryExploration]:
        """List explorations accessible by a user."""
        result = []
        for exp in self.explorations.values():
            if graph_context_id and exp.graph_context_id != graph_context_id:
                continue
            if exp.owner_email == user_email:
                result.append(exp)
            elif any(
                email_matches_share(user_email, s.shared_with_email) for s in exp.shares
            ):
                result.append(exp)
        return sorted(result, key=lambda e: e.updated_at, reverse=True)

    def update_exploration(
        self, exploration_id: UUID, **kwargs
    ) -> Optional[MemoryExploration]:
        """Update an exploration."""
        exp = self.explorations.get(exploration_id)
        if exp is None:
            return None

        for key, value in kwargs.items():
            if hasattr(exp, key) and value is not None:
                setattr(exp, key, value)
        exp.updated_at = datetime.now()
        return exp

    def delete_exploration(self, exploration_id: UUID) -> bool:
        """Delete an exploration."""
        if exploration_id not in self.explorations:
            return False
        del self.explorations[exploration_id]
        self._null_source_explorations({exploration_id})
        return True

    def _null_source_explorations(self, exploration_ids: set) -> None:
        """Mirror case_items.exploration_id ON DELETE SET NULL."""
        for item in self.case_items.values():
            if item.exploration_id in exploration_ids:
                item.exploration_id = None

    def share_exploration(
        self, exploration_id: UUID, shared_with_email: str, permission: str = "read"
    ) -> Optional[MemoryExplorationShare]:
        """Share an exploration with another user."""
        exp = self.explorations.get(exploration_id)
        if exp is None:
            return None

        # Check if already shared
        for share in exp.shares:
            if share.shared_with_email == shared_with_email:
                share.permission = permission
                return share

        share = MemoryExplorationShare(
            id=uuid4(),
            exploration_id=exploration_id,
            shared_with_email=shared_with_email,
            permission=permission,
        )
        exp.shares.append(share)
        return share

    def unshare_exploration(self, exploration_id: UUID, shared_with_email: str) -> bool:
        """Remove sharing for an exploration."""
        exp = self.explorations.get(exploration_id)
        if exp is None:
            return False

        exp.shares = [s for s in exp.shares if s.shared_with_email != shared_with_email]
        return True

    # QueryTemplate operations
    def create_query_template(
        self,
        graph_context_id: UUID,
        owner_email: str,
        name: str,
        query_type: str,
        query: str,
        description: Optional[str] = None,
        parameters: Optional[List[Dict[str, Any]]] = None,
        options: Optional[Dict[str, Any]] = None,
        visibility: str = "shared",
    ) -> MemoryQueryTemplate:
        """Create a new query template."""
        template_id = uuid4()
        template = MemoryQueryTemplate(
            id=template_id,
            graph_context_id=graph_context_id,
            owner_email=owner_email,
            name=name,
            query_type=query_type,
            query=query,
            description=description,
            parameters=parameters or [],
            options=options or {},
            visibility=visibility,
        )
        self.query_templates[template_id] = template
        return template

    def get_query_template(self, template_id: UUID) -> Optional[MemoryQueryTemplate]:
        """Get a query template by ID."""
        return self.query_templates.get(template_id)

    def list_query_templates(self, context_id: UUID) -> List[MemoryQueryTemplate]:
        """List all query templates for a context."""
        result = [
            t for t in self.query_templates.values() if t.graph_context_id == context_id
        ]
        return sorted(result, key=lambda t: t.created_at)

    def update_query_template(
        self, template_id: UUID, **kwargs
    ) -> Optional[MemoryQueryTemplate]:
        """Update a query template."""
        template = self.query_templates.get(template_id)
        if template is None:
            return None
        for key, value in kwargs.items():
            if hasattr(template, key) and value is not None:
                setattr(template, key, value)
        template.updated_at = datetime.now()
        return template

    def delete_query_template(self, template_id: UUID) -> bool:
        """Delete a query template."""
        if template_id not in self.query_templates:
            return False
        del self.query_templates[template_id]
        return True

    # Group / permission operations (semantics live in services.groups —
    # these are thin storage methods mirroring the DB tables)
    def create_group(
        self,
        name: str,
        description: Optional[str] = None,
        members: Optional[List[Dict[str, str]]] = None,
    ) -> MemoryGroup:
        group_id = uuid4()
        group = MemoryGroup(id=group_id, name=name, description=description)
        for m in members or []:
            group.members.append(
                MemoryGroupMember(
                    id=uuid4(), group_id=group_id, kind=m["kind"], value=m["value"]
                )
            )
        self.groups[group_id] = group
        return group

    def get_group(self, group_id: UUID) -> Optional[MemoryGroup]:
        return self.groups.get(group_id)

    def get_group_by_name(self, name: str) -> Optional[MemoryGroup]:
        for group in self.groups.values():
            if group.name == name:
                return group
        return None

    def list_groups(self) -> List[MemoryGroup]:
        return sorted(self.groups.values(), key=lambda g: g.name)

    def update_group(
        self,
        group_id: UUID,
        name: Optional[str] = None,
        description: Optional[str] = None,
        members: Optional[List[Dict[str, str]]] = None,
    ) -> Optional[MemoryGroup]:
        group = self.groups.get(group_id)
        if group is None:
            return None
        if name is not None:
            group.name = name
        group.description = description
        if members is not None:  # full replacement, like the DB path
            group.members = [
                MemoryGroupMember(
                    id=uuid4(), group_id=group_id, kind=m["kind"], value=m["value"]
                )
                for m in members
            ]
        group.updated_at = datetime.now()
        return group

    def delete_group(self, group_id: UUID) -> Optional[MemoryGroup]:
        group = self.groups.pop(group_id, None)
        if group is None:
            return None
        # Mirror the DB's ON DELETE CASCADE on permission_rules.group_id
        self.permission_rules = {
            rid: rule
            for rid, rule in self.permission_rules.items()
            if rule.group_id != group_id
        }
        return group

    def remove_group_shares(self, group_id: UUID) -> int:
        """Drop every ``group:<uuid>`` share of a deleted group (contexts,
        explorations, investigations); the DB path does the same in
        ``services.groups.delete_group``. Returns how many were removed."""
        sentinel = group_share_value(group_id)
        removed = 0
        for context in self.graph_contexts.values():
            before = len(context.shares)
            context.shares = [s for s in context.shares if s.shared_with_email != sentinel]
            removed += before - len(context.shares)
        for exp in self.explorations.values():
            before = len(exp.shares)
            exp.shares = [s for s in exp.shares if s.shared_with_email != sentinel]
            removed += before - len(exp.shares)
        for inv in self.investigations.values():
            before = len(inv.shares)
            inv.shares = [s for s in inv.shares if s.email != sentinel]
            removed += before - len(inv.shares)
        return removed

    def set_permission(
        self, permission_id: str, mode: str, rules: List[Dict[str, Any]]
    ) -> None:
        """Full replacement of one permission's mode and rules."""
        self.permission_modes[permission_id] = mode
        self.permission_rules = {
            rid: rule
            for rid, rule in self.permission_rules.items()
            if rule.permission_id != permission_id
        }
        for r in rules:
            rule = MemoryPermissionRule(
                id=uuid4(),
                permission_id=permission_id,
                group_id=r["group_id"],
                effect=r["effect"],
            )
            self.permission_rules[rule.id] = rule

    def list_permission_rules(self) -> List[MemoryPermissionRule]:
        return list(self.permission_rules.values())

    # Investigation operations (rules live in services.investigations)
    def create_investigation(
        self, title: str, owner_email: str, **fields: Any
    ) -> MemoryInvestigation:
        investigation = MemoryInvestigation(
            id=uuid4(), title=title, owner_email=owner_email, **fields
        )
        self.investigations[investigation.id] = investigation
        return investigation

    def get_investigation(
        self, investigation_id: UUID
    ) -> Optional[MemoryInvestigation]:
        return self.investigations.get(investigation_id)

    def list_investigations(self) -> List[MemoryInvestigation]:
        return sorted(
            self.investigations.values(), key=lambda i: i.updated_at, reverse=True
        )

    def update_investigation(
        self, investigation_id: UUID, **fields: Any
    ) -> Optional[MemoryInvestigation]:
        """Sets every given field, None included (PATCH semantics)."""
        investigation = self.investigations.get(investigation_id)
        if investigation is None:
            return None
        for key, value in fields.items():
            setattr(investigation, key, value)
        investigation.updated_at = datetime.now()
        return investigation

    def delete_investigation(self, investigation_id: UUID) -> bool:
        if self.investigations.pop(investigation_id, None) is None:
            return False
        for table in INVESTIGATION_CHILDREN:  # ON DELETE CASCADE
            rows = getattr(self, table)
            for rid in [
                r.id for r in rows.values() if r.investigation_id == investigation_id
            ]:
                del rows[rid]
        return True

    def share_investigation(
        self, investigation_id: UUID, email: str, role: str = "reader"
    ) -> Optional[MemoryInvestigationShare]:
        investigation = self.investigations.get(investigation_id)
        if investigation is None:
            return None
        for share in investigation.shares:
            if share.email == email:
                share.role = role
                return share
        share = MemoryInvestigationShare(
            id=uuid4(), investigation_id=investigation_id, email=email, role=role
        )
        investigation.shares.append(share)
        return share

    def unshare_investigation(self, investigation_id: UUID, email: str) -> bool:
        investigation = self.investigations.get(investigation_id)
        if investigation is None:
            return False
        before = len(investigation.shares)
        investigation.shares = [s for s in investigation.shares if s.email != email]
        return len(investigation.shares) < before

    # Generic CRUD for the child tables listed in INVESTIGATION_CHILDREN
    def add_investigation_child(self, table: str, **fields: Any) -> Any:
        row = INVESTIGATION_CHILDREN[table](**{"id": uuid4(), **fields})
        getattr(self, table)[row.id] = row
        return row

    def get_investigation_child(self, table: str, row_id: UUID) -> Optional[Any]:
        return getattr(self, table).get(row_id)

    def list_investigation_children(
        self, table: str, investigation_id: UUID
    ) -> List[Any]:
        return [
            r
            for r in getattr(self, table).values()
            if r.investigation_id == investigation_id
        ]

    def update_investigation_child(
        self, table: str, row_id: UUID, **fields: Any
    ) -> Optional[Any]:
        row = getattr(self, table).get(row_id)
        if row is None:
            return None
        for key, value in fields.items():
            setattr(row, key, value)
        if hasattr(row, "updated_at"):
            row.updated_at = datetime.now()
        return row

    def delete_investigation_child(self, table: str, row_id: UUID) -> bool:
        if getattr(self, table).pop(row_id, None) is None:
            return False
        if table == "case_items":  # case_item_versions.item_id ON DELETE CASCADE
            for vid in [v.id for v in self.case_item_versions.values() if v.item_id == row_id]:
                del self.case_item_versions[vid]
        return True

    # Audit operations
    def record_usage(
        self,
        user_email: str,
        action: str,
        resource_type: Optional[str] = None,
        resource_id: Optional[UUID] = None,
        log_metadata: Optional[Dict[str, Any]] = None,
    ) -> MemoryUsageLog:
        entry = MemoryUsageLog(
            id=uuid4(),
            user_email=user_email,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            log_metadata=log_metadata,
        )
        self.usage_logs.append(entry)
        return entry

    def clear_all(self, *, keep_usage_logs: bool = True):
        """Clear all data (for dev mode).

        The audit trail is preserved by default so the "environment cleared"
        entry — and everything that led up to it — survives the clear itself,
        mirroring the DB path where usage_logs is never truncated.
        """
        self.users.clear()
        self.graph_contexts.clear()
        self.source_status.clear()
        self.explorations.clear()
        self.query_templates.clear()
        self.groups.clear()
        self.permission_modes.clear()
        self.permission_rules.clear()
        self.investigations.clear()
        for table in INVESTIGATION_CHILDREN:
            getattr(self, table).clear()
        self.agent_tokens.clear()
        self.oauth_clients.clear()
        self.oauth_grants.clear()
        self.agent_request_times.clear()
        self.case_types.clear()
        self.org_library.clear()
        if not keep_usage_logs:
            self.usage_logs.clear()


def get_memory_store() -> InMemoryStore:
    """Get the in-memory store instance."""
    return InMemoryStore.get_instance()
