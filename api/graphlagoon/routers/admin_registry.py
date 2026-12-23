"""Registries that decide what the admin area shows and audits.

These are the "forcing functions" of the admin area: ``tests/test_admin_registry.py``
fails the build when a new ``Settings`` field, database table or mutating
route is added without being classified here. Read the failing test's
message for what to update; the rule of thumb:

* **New setting** → add to ``CONFIG_FIELD_KINDS``. ``public`` values show in
  the Config tab; ``secret`` show only as set/not set; ``hidden`` are omitted.
* **New table** → add to ``CLEARABLE_TABLES`` (wiped by "clear environment",
  in FK-safe order) or ``PRESERVED_TABLES`` (survives it, with a reason).
* **New POST/PUT/DELETE route** → add to ``AUDITED_ROUTES`` (and call
  ``services.audit.record`` in the handler) or ``AUDIT_EXEMPT_ROUTES`` with
  the reason it needs no audit line.
"""

from __future__ import annotations

from typing import Literal

ConfigKind = Literal["public", "secret", "hidden"]

# Every field of graphlagoon.config.Settings, classified.
CONFIG_FIELD_KINDS: dict[str, ConfigKind] = {
    # URLs may embed credentials → secret.
    "sql_warehouse_url": "secret",
    "database_url": "secret",
    "database_enabled": "public",
    "database_pool_size": "public",
    "database_max_overflow": "public",
    "database_pool_timeout": "public",
    "database_pool_recycle": "public",
    "lakebase_enabled": "public",
    "lakebase_instance_name": "secret",
    "lakebase_database_name": "secret",
    "default_postgres_schema": "public",
    "allowed_share_domains": "public",
    # Shown as a list on the overview, not as a raw string here.
    "superuser_emails": "hidden",
    "auth_mode": "public",
    "auth_identity_cache_ttl_seconds": "public",
    "auth_identity_stale_max_seconds": "public",
    "auth_oauth_client_id": "public",
    "auth_oauth_client_secret": "secret",
    "auth_oauth_redirect_url": "public",
    "auth_session_secret": "secret",
    "auth_session_hours": "public",
    "auth_idp_email_must_match": "public",
    "auth_idp_claims_max_age_seconds": "public",
    "default_behaviors": "public",
    "dev_mode": "public",
    "port": "public",
    "show_error_details": "public",
    "databricks_mode": "public",
    "databricks_host": "secret",
    "databricks_token": "secret",
    "databricks_warehouse_id": "secret",
    "databricks_catalog": "public",
    "databricks_schema": "public",
    "catalog_schemas": "public",
    "enrichment_sources": "public",
    "allow_raw_sql_scripts": "public",
    "databricks_tls_verify": "public",
    "max_query_rows": "public",
    "exploration_snapshots_dir": "public",
    "databricks_volume_path": "public",
    "precomputed_graphs_enabled": "public",
    "precomputed_graphs_dir": "public",
    "precomputed_graphs_volume_path": "public",
    "precomputed_graphs_max_bytes": "public",
    "style_presets_enabled": "public",
    "style_presets_dir": "public",
    "style_presets_volume_path": "public",
    "style_presets_max_per_context": "public",
    "custom_metrics_enabled": "public",
    "custom_metrics_auto_run_enabled": "public",
    "warehouse_http_timeout": "public",
    "warehouse_wait_timeout": "public",
    "warehouse_submit_wait_timeout": "public",
    "warehouse_max_poll_time": "public",
    "warehouse_poll_interval": "public",
    "warehouse_chunk_concurrency": "public",
    "neptune_endpoint": "secret",
    "neptune_port": "public",
    "neptune_use_tls": "public",
    "neptune_use_iam": "public",
    "neptune_region": "public",
    "neptune_tls_verify": "public",
    "neptune_http_timeout": "public",
    "neptune_discovery_sample_limit": "public",
    "group_cache_ttl_seconds": "public",
    "agents_enabled": "public",
    "agent_code_needs_review": "public",
    "agent_token_max_days": "public",
    "mcp_oauth_enabled": "public",
    "mcp_oauth_issuer_url": "public",
    "mcp_oauth_cimd_enabled": "public",
    "mcp_oauth_dcr_enabled": "public",
    "mcp_oauth_redirect_hosts": "public",
    "mcp_oauth_access_token_minutes": "public",
    "mcp_oauth_refresh_days": "public",
    "agent_rate_limit_per_minute": "public",
    "agent_image_max_bytes": "public",
    "agent_upload_max_bytes": "public",
    "api_docs_enabled": "public",
    "investigations_volume_path": "public",
    "investigation_file_max_bytes": "public",
    "investigation_html_scripts": "public",
    "exploration_overlay_max_bytes": "public",
    "live_refresh_seconds": "public",
    "investigation_max_working_edges": "public",
    "investigation_retention_years": "public",
    "enrichment_max_keys": "public",
    "enrichment_max_rows": "public",
}

# Tables wiped by "clear environment", in an order that respects foreign keys
# (children first). services.environment consumes this list directly.
CLEARABLE_TABLES: tuple[str, ...] = (
    "case_item_versions",
    "case_items",
    "case_annotations",
    "case_entities",
    "investigation_events",
    "investigation_shares",
    "investigations",
    "exploration_shares",
    "explorations",
    "graph_context_shares",
    "source_status",
    "query_templates",
    "graph_contexts",
    "oauth_grants",
    "agent_tokens",
    "oauth_clients",
    "org_library",
    "case_types",
    "permission_rules",
    "group_members",
    "permission_modes",
    "groups",
    "users",
)

# Tables that survive "clear environment", each with the reason.
PRESERVED_TABLES: dict[str, str] = {
    "usage_logs": "audit trail must outlive the clear that it records",
    "alembic_version": "schema bookkeeping, owned by Alembic",
}

# (METHOD, path) of every mutating route that writes an audit entry.
AUDITED_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/api/graph-contexts"),
        ("PUT", "/api/graph-contexts/{context_id}"),
        ("DELETE", "/api/graph-contexts/{context_id}"),
        ("POST", "/api/org/drafts"),
        ("POST", "/api/admin/drafts/{slug}/publish"),
        ("POST", "/api/graph-contexts/{context_id}/share"),
        ("DELETE", "/api/graph-contexts/{context_id}/share/{email}"),
        ("DELETE", "/api/explorations/{exploration_id}"),
        ("POST", "/api/explorations/{exploration_id}/share"),
        ("DELETE", "/api/explorations/{exploration_id}/share/{email}"),
        ("PUT", "/api/graph-contexts/{context_id}/precomputed-graphs/{name}"),
        ("DELETE", "/api/graph-contexts/{context_id}/precomputed-graphs/{name}"),
        ("DELETE", "/api/graph-contexts/{context_id}/style-presets/{name}"),
        ("PUT", "/api/graph-contexts/{context_id}/style-presets/{name}"),
        ("POST", "/api/graph-contexts/{context_id}/query-templates"),
        ("PUT", "/api/graph-contexts/{context_id}/query-templates/{template_id}"),
        ("POST", "/api/admin/contexts/{context_id}/transfer"),
        ("POST", "/api/admin/explorations/{exploration_id}/transfer"),
        ("POST", "/api/admin/investigations/{investigation_id}/transfer"),
        ("POST", "/api/admin/environment/clear"),
        ("DELETE", "/api/dev/clear-all"),
        ("POST", "/api/admin/groups"),
        ("PUT", "/api/admin/groups/{group_id}"),
        ("DELETE", "/api/admin/groups/{group_id}"),
        ("PUT", "/api/admin/permissions/{permission_id}"),
        ("POST", "/api/agent-tokens"),
        ("DELETE", "/api/agent-tokens/{token_id}"),
        ("DELETE", "/api/admin/agent-tokens/{token_id}"),
        ("DELETE", "/api/admin/oauth-clients/{client_id}"),
        ("POST", "/api/oauth/requests/{request_id}/approve"),
        ("POST", "/api/admin/library"),
        ("PUT", "/api/admin/library/{slug}"),
        ("DELETE", "/api/admin/library/{slug}"),
        ("PUT", "/api/admin/case-types/{slug}"),
        ("DELETE", "/api/admin/case-types/{slug}"),
        ("POST", "/api/investigations"),
        ("PATCH", "/api/investigations/{investigation_id}"),
        ("DELETE", "/api/investigations/{investigation_id}"),
        ("POST", "/api/investigations/{investigation_id}/share"),
        ("DELETE", "/api/investigations/{investigation_id}/share/{email}"),
        ("POST", "/api/investigations/{investigation_id}/items"),
        ("POST", "/api/investigations/{investigation_id}/items/join"),
        ("POST", "/api/investigations/{investigation_id}/reports"),
        ("DELETE", "/api/investigations/{investigation_id}/items/{item_id}"),
        ("POST", "/api/investigations/{investigation_id}/items/{item_id}/restore"),
        ("POST", "/api/investigations/{investigation_id}/decisions"),
        ("POST", "/api/investigations/{investigation_id}/decisions/{decision_id}/review"),
        ("POST", "/api/investigations/{investigation_id}/reopen"),
        ("POST", "/api/graph-contexts/{context_id}/enrichment/{name}/lookup"),
        ("POST", "/api/graph-contexts/{context_id}/enrichment/{name}/run"),
    }
)

# Mutating routes that deliberately write no audit entry, with the reason.
AUDIT_EXEMPT_ROUTES: dict[tuple[str, str], str] = {
    ("POST", "/api/oauth/requests/{request_id}/deny"): "declining grants nothing; the request is dropped",
    ("POST", "/api/org/config/validate"): "dry run: nothing is written",
    ("POST", "/api/graph-contexts/{context_id}/explorations"): "owner-scoped create",
    ("PUT", "/api/explorations/{exploration_id}"): "edit by owner/writer",
    ("POST", "/api/explorations/{exploration_id}/remove"): (
        "edit by owner/writer, like PUT on the exploration; stamps last_change with who removed what"
    ),
    ("PUT", "/api/explorations/{exploration_id}/overlay"): (
        "edit by owner/writer, like the exploration; replaces the user's layer only"
    ),
    ("DELETE", "/api/graph-contexts/{context_id}/query-templates/{template_id}"): (
        "per-context artefact of a few hundred bytes; recreate is trivial"
    ),
    ("POST", "/api/graph-contexts/{context_id}/query"): (
        "read-only query execution (SELECT-only validator, BEGIN…END scripts "
        "rejected, limited to the context's tables by enforce_query_scope)"
    ),
    (
        "POST",
        "/api/graph-contexts/{context_id}/query/async",
    ): (
        "read-only query execution (SELECT-only validator, BEGIN…END scripts "
        "rejected, limited to the context's tables by enforce_query_scope)"
    ),
    ("POST", "/api/graph-contexts/{context_id}/query/table"): (
        "read-only query, limited to the context's tables by enforce_query_scope"
    ),
    ("POST", "/api/graph-contexts/{context_id}/menu-actions/{action_id}/table"): (
        "read-only query of a saved template, scoped like query/table; an agent's run is "
        "audited as agent.read (run_entity_action)"
    ),
    ("POST", "/api/graph-contexts/{context_id}/sources/{name}/table"): (
        "read-only: asks a table source the context declares (a registered table provider); "
        "an agent's call is audited as agent.read (query_source)"
    ),
    ("POST", "/api/graph-contexts/{context_id}/query/job/{job_id}/cancel"): (
        "cancels the caller's own query"
    ),
    ("POST", "/api/graph-contexts/{context_id}/query/table/{statement_id}/cancel"): (
        "cancels the caller's own query"
    ),
    ("POST", "/api/graph-contexts/{context_id}/cypher"): "read-only query execution",
    (
        "POST",
        "/api/graph-contexts/{context_id}/cypher/async",
    ): "read-only query execution",
    ("POST", "/api/graph-contexts/{context_id}/cypher/transpile"): "no side effects",
    ("POST", "/api/graph-contexts/{context_id}/subgraph"): "read-only fetch",
    ("POST", "/api/graph-contexts/{context_id}/expand"): "read-only fetch",
    ("POST", "/api/graph-contexts/{context_id}/neighbor-summary"): "read-only count",
    ("POST", "/api/graph-contexts/{context_id}/node-degrees"): "read-only count",
    ("POST", "/api/graph-contexts/{context_id}/nodes/batch"): "read-only fetch",
    (
        "POST",
        "/api/dev/random-graph",
    ): "dev-only generator; only writes throwaway tables",
    ("POST", "/api/schema-discovery"): "read-only discovery",
    ("POST", "/api/catalog/refresh"): "cache refresh; no data change",
    ("POST", "/api/catalog/graph-preview"): "read-only sample of the tables of a context being created",
    ("POST", "/api/graph-contexts/{context_id}/sources/try"): (
        "read-only: one question to a source before it is added; an agent's call is audited as agent.read"
    ),
    ("POST", "/api/admin/health/warehouse"): "read-only probe",
    ("POST", "/api/auth/logout"): (
        "ends the caller's own sign-in session (clears a cookie); nothing else changes"
    ),
    ("POST", "/api/admin/groups/resolution/refresh"): (
        "cache refresh; no data change"
    ),
    ("POST", "/api/investigations/{investigation_id}/analysis/trace"): (
        "read-only analysis; journaled as trace.run when the case is writable"
    ),
    ("POST", "/api/investigations/{investigation_id}/analysis/paths"): (
        "read-only analysis; journaled as path.run when the case is writable"
    ),
    ("POST", "/api/investigations/{investigation_id}/items/compare"): (
        "read-only diff of two tables (or two runs); nothing is written"
    ),
    ("POST", "/api/investigations/{investigation_id}/items/promote"): (
        "sets mapping on items (journaled item.updated); a materialized run is a new item the journal records"
    ),
    **{
        route: "recorded in the case's append-only journal (each decision's hash covers it)"
        for route in (
            ("POST", "/api/investigations/{investigation_id}/events"),
            ("PATCH", "/api/investigations/{investigation_id}/items/{item_id}"),
            ("POST", "/api/investigations/{investigation_id}/items/{item_id}/versions"),
            ("POST", "/api/investigations/{investigation_id}/items/{item_id}/pin"),
            ("POST", "/api/investigations/{investigation_id}/items/{item_id}/confirm"),
            ("POST", "/api/investigations/{investigation_id}/items/{item_id}/reject"),
            ("POST", "/api/investigations/{investigation_id}/items/{item_id}/reopen"),
            ("POST", "/api/investigations/{investigation_id}/items/{item_id}/run"),
            ("POST", "/api/investigations/{investigation_id}/annotations"),
            ("PATCH", "/api/investigations/{investigation_id}/annotations/{annotation_id}"),
            ("DELETE", "/api/investigations/{investigation_id}/annotations/{annotation_id}"),
            ("POST", "/api/investigations/{investigation_id}/annotations/{annotation_id}/claim"),
            ("POST", "/api/investigations/{investigation_id}/messages"),
            ("POST", "/api/investigations/{investigation_id}/messages/{message_id}/state"),
            ("POST", "/api/investigations/{investigation_id}/items/{item_id}/check-sources"),
            ("POST", "/api/investigations/{investigation_id}/annotations/{annotation_id}/confirm"),
            ("POST", "/api/investigations/{investigation_id}/annotations/{annotation_id}/reject"),
            ("POST", "/api/investigations/{investigation_id}/annotations/{annotation_id}/reopen"),
            ("POST", "/api/investigations/{investigation_id}/annotations/status"),
            ("POST", "/api/investigations/{investigation_id}/analysis/er"),
            ("PUT", "/api/investigations/{investigation_id}/brief"),
        )
    },
}
