/**
 * Pure helpers behind AdminView.vue — kept out of the SFC so
 * AdminView.logic.test.ts tests the real functions (see the note at the top
 * of ContextsView.logic.test.ts about testing copies).
 */

import type {
  AdminConfigEntry,
  AdminOverview,
  AdminUser,
  AuditEntry,
  GroupMemberKind,
  PermissionInspection,
} from '@/types/admin';
import type { Exploration, GraphContext } from '@/types/graph';
import { fuzzyMatch } from '@/utils/contextForm';

export const CLEAR_CONFIRMATION = 'CLEAR ALL';

/** Contexts filtered by an owner (exact e-mail) and/or free text. */
export function filterContexts(
  contexts: GraphContext[],
  opts: { owner?: string | null; query?: string },
): GraphContext[] {
  const owner = (opts.owner || '').trim().toLowerCase();
  const query = (opts.query || '').trim();
  return contexts.filter((ctx) => {
    if (owner && ctx.owner_email.toLowerCase() !== owner) return false;
    if (!query) return true;
    const text = [ctx.title, ctx.description || '', ctx.owner_email, (ctx.tags || []).join(' ')].join(' ');
    return fuzzyMatch(text, query);
  });
}

/** Explorations filtered by owner and/or free text (title, owner, context title). */
export function filterExplorations(
  explorations: Exploration[],
  contextTitles: Map<string, string>,
  opts: { owner?: string | null; query?: string },
): Exploration[] {
  const owner = (opts.owner || '').trim().toLowerCase();
  const query = (opts.query || '').trim();
  return explorations.filter((exp) => {
    if (owner && exp.owner_email.toLowerCase() !== owner) return false;
    if (!query) return true;
    const text = [exp.title, exp.owner_email, contextTitles.get(exp.graph_context_id) || ''].join(' ');
    return fuzzyMatch(text, query);
  });
}

/** Config entries filtered by key / env var / value text. */
export function filterConfig(entries: AdminConfigEntry[], query: string): AdminConfigEntry[] {
  const q = query.trim().toLowerCase();
  if (!q) return entries;
  return entries.filter(
    (e) =>
      e.key.toLowerCase().includes(q) ||
      e.env_var.toLowerCase().includes(q) ||
      formatConfigValue(e).toLowerCase().includes(q),
  );
}

/** Human display of a config value; secrets are already redacted server-side. */
export function formatConfigValue(entry: AdminConfigEntry): string {
  const v = entry.value;
  if (v === null || v === undefined || v === '') return '—';
  if (typeof v === 'boolean') return v ? 'true' : 'false';
  if (typeof v === 'object') return JSON.stringify(v);
  return String(v);
}

/** Relative "3 min ago" / "2 d ago" for activity columns; never throws. */
export function formatRelative(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return 'never';
  const then = new Date(iso);
  if (Number.isNaN(then.getTime())) return 'unknown';
  const diff = Math.max(0, now.getTime() - then.getTime());
  const minutes = Math.floor(diff / 60_000);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return `${hours} h ago`;
  const days = Math.floor(hours / 24);
  if (days < 60) return `${days} d ago`;
  return then.toISOString().slice(0, 10);
}

/** Users sorted for the Users tab: superusers first, then by activity. */
export function sortUsers(users: AdminUser[]): AdminUser[] {
  return [...users].sort((a, b) => {
    if (a.is_superuser !== b.is_superuser) return a.is_superuser ? -1 : 1;
    const ta = a.last_seen_at || a.created_at || '';
    const tb = b.last_seen_at || b.created_at || '';
    if (ta !== tb) return ta < tb ? 1 : -1;
    return a.email.localeCompare(b.email);
  });
}

/** Whether the user owns nothing — the "left the company?" candidates. */
export function isIdleUser(user: AdminUser): boolean {
  return user.contexts_owned === 0 && user.explorations_owned === 0;
}

/** One-line human summary of an audit entry's metadata. */
export function describeAudit(entry: AuditEntry): string {
  const agent = (entry.metadata?.agent as { name?: string } | undefined)?.name;
  const body = describeAuditBody(entry);
  return agent ? `${body} — via agent ${agent}` : body;
}

function describeAuditBody(entry: AuditEntry): string {
  const { agent: _agent, ...m } = entry.metadata || {};
  switch (entry.action) {
    case 'context.transfer':
    case 'exploration.transfer':
    case 'investigation.transfer':
      return `"${m.title ?? entry.resource_id}" from ${m.from} to ${m.to}`;
    case 'context.share':
    case 'exploration.share':
    case 'investigation.share':
      return `with ${m.group_name ? `group ${m.group_name}` : m.with} (${m.permission ?? m.role})${m.updated ? ' — updated' : ''}`;
    case 'context.unshare':
    case 'exploration.unshare':
    case 'investigation.unshare':
      return `removed ${m.with}`;
    case 'context.delete':
    case 'exploration.delete':
    case 'investigation.delete':
      return `"${m.title ?? entry.resource_id}" (owner ${m.owner ?? '?'})${m.reason ? ` — reason: ${m.reason}` : ''}`;
    case 'exploration.agent_edit':
      return `"${m.title ?? entry.resource_id}" via ${m.tool ?? '?'} → revision ${m.revision ?? '?'}: +${m.added_nodes ?? 0}/−${m.removed_nodes ?? 0} nodes, +${m.added_edges ?? 0}/−${m.removed_edges ?? 0} edges, ${(Number(m.updated_nodes) || 0) + (Number(m.updated_edges) || 0)} changed`;
    case 'context.create':
    case 'investigation.create':
      return `"${m.title ?? entry.resource_id}"`;
    case 'context.update':
      return `"${m.title ?? entry.resource_id}": changed ${Array.isArray(m.fields) ? m.fields.join(', ') : '?'}`;
    case 'investigation.update':
      return `changed ${Array.isArray(m.fields) ? m.fields.join(', ') : '?'}`;
    case 'investigation.item_add':
      return `${m.kind ?? '?'} "${m.title ?? m.item_id ?? '?'}"${m.sha256 ? ` sha256 ${String(m.sha256).slice(0, 12)}` : ''}`;
    case 'investigation.item_read':
      return `item ${m.item_id ?? '?'} v${m.version ?? '?'}`;
    case 'investigation.decide':
      return `decided "${m.outcome ?? '?'}"${m.closes_case ? ' (closes the case)' : ''}${m.review === 'pending' ? ' · waiting for review' : ''} · hash ${String(m.hash ?? '?').slice(0, 12)}`;
    case 'investigation.decision_review':
      return `${m.approved ? 'approved' : 'rejected'} decision ${String(m.decision_id ?? '?').slice(0, 8)}${m.closed ? ' · case closed' : ''}`;
    case 'investigation.export':
      return `exported ${m.format ?? '?'} sha256 ${String(m.sha256 ?? '?').slice(0, 12)}`;
    case 'investigation.item_remove':
      return `removed ${m.kind ?? 'item'} "${m.title ?? m.item_id ?? '?'}"`;
    case 'investigation.item_restore':
      return `restored "${m.title ?? m.item_id ?? '?'}"`;
    case 'precomputed.publish':
    case 'precomputed.delete':
    case 'preset.delete':
      return `${m.name ?? '?'}${m.provider ? ` via ${m.provider}` : ''}`;
    case 'agent_token.create':
      return `"${m.name ?? entry.resource_id}" (${m.scope ?? 'user'})`;
    case 'agent.read':
      return `MCP ${m.tool ?? '?'}`;
    case 'enrichment.read':
      return `${m.table ?? '?'}: ${m.keys ?? 0} key(s), ${m.rows ?? 0} row(s)`;
    case 'enrichment.run':
      return `query ${m.query ?? '?'}: ${m.edges ?? 0} edge(s) sent, ${m.rows ?? 0} enriched${m.truncated ? ' (truncated)' : ''}`;
    case 'agent_token.revoke':
      return `token ${entry.resource_id}${m.by_admin ? ' — by an admin' : ''}`;
    case 'admin.clear_all':
      return `cleared: ${Array.isArray(m.cleared) ? m.cleared.join(', ') : '?'}`;
    case 'group.create':
    case 'group.update':
      return `"${m.name ?? entry.resource_id}" (${m.members ?? 0} member${m.members === 1 ? '' : 's'})`;
    case 'group.delete':
      return `"${m.name ?? entry.resource_id}"${m.rules_removed ? ` — ${m.rules_removed} rule(s) removed` : ''}`;
    case 'permission.update':
      return `${m.permission ?? '?'}: ${m.mode ?? '?'}, ${m.rules ?? 0} rule(s)`;
    case 'case_type.write':
      return `"${m.label ?? m.slug}" (${m.slug}): ${m.outcomes ?? 0} outcome(s), ${m.fields ?? 0} field(s)`;
    case 'case_type.delete':
      return `${m.slug ?? '?'}`;
    case 'query_template.write':
      return `"${m.name ?? entry.resource_id}"${m.created ? ' created' : ' edited'} (${m.visibility ?? '?'})`;
    case 'preset.write':
      return `"${m.name ?? '?'}"`;
    case 'draft.write':
      return `${String(m.target ?? '?').replace('_', ' ')} "${m.slug ?? '?'}" proposed (${m.draft ?? '?'})`;
    case 'draft.publish': {
      const by = (m.proposed_by ?? {}) as { agent?: string };
      return `${String(m.target ?? '?').replace('_', ' ')} "${m.slug ?? '?'}" published${by.agent ? `, proposed by ${by.agent}` : ''}`;
    }
    case 'library.write':
    case 'library.delete':
      return `${m.slug ?? '?'}${m.kind ? ` (${m.kind})` : ''}`;
    default: {
      const keys = Object.keys(m);
      return keys.length ? keys.map((k) => `${k}=${String(m[k])}`).join(', ') : '';
    }
  }
}

/** Feature flags worth a card: every boolean in the public config. */
export function flagEntries(overview: AdminOverview | null): Array<{ key: string; value: boolean }> {
  if (!overview) return [];
  return Object.entries(overview.public_config)
    .filter(([, v]) => typeof v === 'boolean')
    .map(([key, value]) => ({ key, value: value as boolean }))
    .sort((a, b) => a.key.localeCompare(b.key));
}

/** The confirmation input enables the destructive button only on exact match. */
export function canClearEnvironment(input: string, devMode: boolean): boolean {
  return devMode && input === CLEAR_CONFIRMATION;
}

/** The server's reason for a failed admin write: an error envelope's message, or a
 * pydantic 422 with the path of each problem (so JSON pasted from an AI says what to fix). */
export function errorText(e: unknown, fallback: string): string {
  const detail = (e as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
  if (detail && typeof detail === 'object' && 'error' in detail) return String((detail as { error: { message?: string } }).error.message ?? fallback);
  // A pydantic 422: say where (outcomes.0.id) as well as what, for JSON pasted from an AI.
  if (Array.isArray(detail)) {
    return (
      detail
        .map((d: { msg?: string; loc?: (string | number)[] }) => {
          const where = (d.loc ?? []).filter((p) => p !== 'body').join('.');
          return d.msg ? (where ? `${where}: ${d.msg}` : d.msg) : '';
        })
        .filter(Boolean)
        .join('; ') || fallback
    );
  }
  return (e as Error).message || fallback;
}

/** How a group member kind reads in the admin UI. */
export function memberKindLabel(kind: GroupMemberKind): string {
  if (kind === 'email') return 'email';
  if (kind === 'idp_claim') return 'IdP claim';
  return 'databricks group';
}

/** An idp_claim member must be "claim:value" (the server re-validates). */
export function idpClaimError(value: string): string | null {
  const [name, ...rest] = value.split(':');
  if (!rest.length || !name.trim() || !rest.join(':').trim()) {
    return `"${value}" must be claim:value, e.g. roles:graph.analyst`;
  }
  return null;
}

/** "IdP claims: roles:a (persisted, 2 h ago)" for the inspector. */
export function idpClaimsLine(report: PermissionInspection, now: Date = new Date()): string {
  const source = report.idp_claims_source ?? 'none';
  const claims = report.idp_claims ?? [];
  const list = claims.length ? claims.join(', ') : 'none';
  if (source === 'none') return `IdP claims: ${list}`;
  if (source === 'request') return `IdP claims: ${list} (on this request)`;
  const when = formatRelative(report.idp_claims_seen_at, now);
  return source === 'expired'
    ? `IdP claims: expired (last seen ${when}), not counted`
    : `IdP claims: ${list} (persisted, ${when})`;
}
