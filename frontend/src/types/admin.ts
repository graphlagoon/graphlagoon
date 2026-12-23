/**
 * Admin area (superuser only) — mirrors api/graphlagoon/models/schemas.py
 * "Admin area" section. Everything here is served by /api/admin/*, which
 * rejects non-superusers server-side; the frontend flag only hides the UI.
 */

export interface AdminHealth {
  status: string;
  latency_ms: number | null;
  detail: string | null;
}

export interface AdminCounts {
  users: number;
  contexts: number;
  explorations: number;
  query_templates: number;
  audit_entries: number;
  groups: number;
  investigations?: number;
}

export interface AdminStorage {
  exploration_snapshots: string;
  precomputed_graphs: string;
  style_presets: string;
}

/**
 * How people are identified and which forwarded headers THIS request carried
 * (names only, never values): lets an operator confirm the proxy forwards the
 * access token before switching to auth_mode=databricks.
 */
export interface AdminAuth {
  mode: 'header' | 'databricks' | string;
  forwarded_headers: Record<string, boolean>;
  verification: Record<string, unknown>;
}

export interface AdminOverview {
  version: string;
  dev_mode: boolean;
  databricks_mode: boolean;
  auth?: AdminAuth;
  persistence_backend: 'memory' | 'postgres' | 'lakebase' | string;
  alembic_version: string | null;
  counts: AdminCounts;
  superusers: string[];
  storage: AdminStorage;
  /** Same payload as GET /api/config (flags, datasources, share domains…). */
  public_config: Record<string, unknown>;
  health: Record<string, AdminHealth>;
}

export interface AdminConfigEntry {
  key: string;
  env_var: string;
  value: unknown;
  kind: 'public' | 'secret';
}

export interface AdminUser {
  email: string;
  display_name: string | null;
  created_at: string | null;
  last_seen_at: string | null;
  is_superuser: boolean;
  contexts_owned: number;
  explorations_owned: number;
}

export interface AdminUserPage {
  items: AdminUser[];
  total: number;
  page: number;
  page_size: number;
}

export interface TransferOwnershipResponse {
  id: string;
  previous_owner_email: string;
  owner_email: string;
}

export interface AuditEntry {
  id: string;
  user_email: string;
  action: string;
  resource_type: string | null;
  resource_id: string | null;
  metadata: Record<string, unknown>;
  created_at: string | null;
}

export interface AuditPage {
  items: AuditEntry[];
  total: number;
  page: number;
  page_size: number;
  /** Every known action name, for the filter dropdown. */
  actions: string[];
}

export interface ClearEnvironmentResponse {
  status: string;
  cleared: string[];
  warehouse: unknown;
}

export type AdminTab =
  | 'overview'
  | 'config'
  | 'users'
  | 'contexts'
  | 'explorations'
  | 'investigations'
  | 'agents'
  | 'library'
  | 'case-types'
  | 'groups'
  | 'sources'
  | 'audit'
  | 'danger';

// --- Groups & permissions (mirrors the schemas.py block of the same name) ---

export type GroupMemberKind = 'email' | 'databricks_group' | 'idp_claim';

export interface AdminGroupMember {
  id?: string;
  kind: GroupMemberKind;
  value: string;
}

export interface AdminGroup {
  id: string;
  name: string;
  description?: string | null;
  members: AdminGroupMember[];
  created_at?: string | null;
  updated_at?: string | null;
}

/** A group as a share target (`GET /api/groups`): the label, never its members. */
export interface ShareableGroup {
  id: string;
  name: string;
  description?: string | null;
}

export interface ShareableGroupsResponse {
  items: ShareableGroup[];
}

export interface AdminGroupPayload {
  name: string;
  description?: string | null;
  members: Array<{ kind: GroupMemberKind; value: string }>;
}

/** Health of the Databricks SCIM membership resolver (drives the banner). */
export interface ResolverStatus {
  mode: 'databricks' | 'stub';
  ttl_seconds: number;
  cached_users: number;
  errors: Array<{ email?: string; error?: string; at?: number }>;
}

export interface AdminGroupsResponse {
  items: AdminGroup[];
  resolver: ResolverStatus;
}

export type PermissionEffect = 'allow' | 'deny';
export type PermissionMode = 'everyone' | 'restricted';

export interface AdminPermissionRule {
  group_id: string;
  group_name: string;
  effect: PermissionEffect;
}

export interface AdminPermission {
  id: string;
  label: string;
  description: string;
  mode: PermissionMode;
  rules: AdminPermissionRule[];
  /** The mode with no rule written (agent.author starts restricted). */
  default_mode?: PermissionMode;
  /** False: being a superuser does not grant it; only a group rule does. */
  superuser_holds?: boolean;
}

export interface AdminPermissionsResponse {
  items: AdminPermission[];
  resolver: ResolverStatus;
}

export interface AdminPermissionUpdate {
  mode: PermissionMode;
  rules: Array<{ group_id: string; effect: PermissionEffect }>;
}

export interface PermissionInspection {
  email: string;
  is_superuser: boolean;
  resolved_databricks_groups: string[];
  resolution: { source: string; error?: string | null };
  /** Claims from the identity layer in front of graphlagoon ("roles:graph.analyst"). */
  idp_claims?: string[];
  idp_claims_source?: 'request' | 'persisted' | 'expired' | 'none';
  idp_claims_seen_at?: string | null;
  group_memberships: Array<{ group_id: string; name: string; via: string }>;
  permissions: Array<{
    id: string;
    label: string;
    mode: PermissionMode;
    allowed: boolean;
    reason: string;
    matched?: { effect: PermissionEffect; group_id: string; group_name: string } | null;
  }>;
}

/** Personal agent token (03-arquitetura §8.2); the secret is never listed. */
export interface AgentToken {
  id: string;
  owner_email: string;
  name: string;
  /** "user" (every case the owner reads) or "case" (only investigation_ids). */
  scope?: 'user' | 'case' | 'author';
  investigation_ids?: string[];
  created_at: string;
  expires_at: string;
  revoked_at?: string | null;
  /** Last request with the token (bumped at most once a minute). */
  last_used_at?: string | null;
  active: boolean;
  /** "manual" (minted on the Agents page) or "oauth" (a client approved on the consent page). */
  kind?: 'manual' | 'oauth';
  client_id?: string | null;
  /** The program behind an OAuth connection, whatever the person named the agent. */
  program?: string | null;
}

/** A pending MCP-over-OAuth request, as the consent page shows it. */
export interface OAuthConsentRequest {
  client_label: string;
  client_id: string;
  /** "cimd": identified by metadata it publishes at an HTTPS URL; "dcr": registered itself, unverified. */
  registration: 'cimd' | 'dcr';
  /** Where the answer is sent (host:port of the client's redirect URI). */
  redirect_host: string;
  expires_at: string;
  /** What to call the agent: the name it had when the person is reconnecting it, and those already taken. */
  agent_names?: { suggested: string; in_use: string[] };
}

/** An MCP client that registered itself through DCR (admin area). */
export interface OAuthClient {
  client_id: string;
  client_name: string | null;
  redirect_uris: string[];
  created_at: string | null;
}

// --- Org library (05 §6; superusers write, everyone reads) ---

/**
 * `GET /api/org/authoring` (06): what writing case types and library docs needs.
 * The admin area's help and its "Ask an AI" prompts are built from it, so they
 * follow the code.
 */
export interface OrgAuthoring {
  /** JSON Schema of `CaseTypeSpec` (pydantic). */
  case_type_schema: Record<string, unknown>;
  report_placeholders: { key: string; description: string }[];
  mapping: {
    converters: string[];
    normalizers: string[];
    when_ops: string[];
    /** JSON Schema of an enrichment mapping's `spec`. */
    enrichment_schema: Record<string, unknown>;
  };
  suggest_kinds: { all: string[]; default: string[] };
  agent_tools: { name: string; summary: string }[];
}

export interface OrgLibraryDoc {
  slug: string;
  title: string;
  /** template: a report with {{placeholders}}; mapping: a file mapping as JSON ({as, spec});
   * draft: an agent's proposed case type or library doc (JSON), published by a superuser. */
  kind: 'playbook' | 'template' | 'mapping' | 'draft';
  body: string;
  updated_at?: string | null;
  /** The built-in playbook, not edited yet (deleting a stored one restores it). */
  seeded: boolean;
}

