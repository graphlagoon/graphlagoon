/**
 * Pure logic behind AdminView.vue, imported from utils/adminView (the real
 * functions the view uses — not copies).
 */
import { describe, it, expect } from 'vitest';
import {
  errorText,
  canClearEnvironment,
  describeAudit,
  filterConfig,
  filterContexts,
  filterExplorations,
  flagEntries,
  formatConfigValue,
  formatRelative,
  idpClaimError,
  idpClaimsLine,
  isIdleUser,
  memberKindLabel,
  sortUsers,
} from '@/utils/adminView';
import type { AdminUser, PermissionInspection } from '@/types/admin';

const ctx = (id: string, owner: string, title: string, tags: string[] = []) =>
  ({ id, owner_email: owner, title, tags, description: '' }) as any;

describe('filterContexts / filterExplorations', () => {
  const contexts = [ctx('1', 'a@x.com', 'Fraud ring', ['fraud']), ctx('2', 'b@x.com', 'Supply chain')];

  it('filters by owner exactly (case-insensitive)', () => {
    expect(filterContexts(contexts, { owner: 'A@X.COM' }).map((c) => c.id)).toEqual(['1']);
  });

  it('fuzzy-matches title, owner and tags', () => {
    expect(filterContexts(contexts, { query: 'fraud' }).map((c) => c.id)).toEqual(['1']);
    expect(filterContexts(contexts, { query: 'b@x' }).map((c) => c.id)).toEqual(['2']);
  });

  it('returns everything without filters', () => {
    expect(filterContexts(contexts, {})).toHaveLength(2);
  });

  it('explorations can match on their context title', () => {
    const explorations = [
      { id: 'e1', owner_email: 'a@x.com', title: 'Hub', graph_context_id: '2' },
      { id: 'e2', owner_email: 'a@x.com', title: 'Ego', graph_context_id: '1' },
    ] as any;
    const titles = new Map([['2', 'Supply chain'], ['1', 'Fraud ring']]);
    expect(filterExplorations(explorations, titles, { query: 'supply' }).map((e) => e.id)).toEqual(['e1']);
    expect(filterExplorations(explorations, titles, { owner: 'nobody@x.com' })).toEqual([]);
  });
});

describe('config helpers', () => {
  const entries = [
    { key: 'dev_mode', env_var: 'GRAPH_LAGOON_DEV_MODE', value: true, kind: 'public' as const },
    { key: 'databricks_token', env_var: 'GRAPH_LAGOON_DATABRICKS_TOKEN', value: 'set', kind: 'secret' as const },
    { key: 'port', env_var: 'GRAPH_LAGOON_PORT', value: 8000, kind: 'public' as const },
  ];

  it('formats booleans, numbers, objects and empties', () => {
    expect(formatConfigValue(entries[0])).toBe('true');
    expect(formatConfigValue(entries[2])).toBe('8000');
    expect(formatConfigValue({ ...entries[2], value: null })).toBe('—');
    expect(formatConfigValue({ ...entries[2], value: { a: 1 } })).toBe('{"a":1}');
  });

  it('filters by key, env var or value', () => {
    expect(filterConfig(entries, 'TOKEN').map((e) => e.key)).toEqual(['databricks_token']);
    expect(filterConfig(entries, '8000').map((e) => e.key)).toEqual(['port']);
    expect(filterConfig(entries, '')).toHaveLength(3);
  });
});

describe('formatRelative', () => {
  const now = new Date('2026-08-28T12:00:00Z');
  it('handles never / unknown / ranges', () => {
    expect(formatRelative(null, now)).toBe('never');
    expect(formatRelative('garbage', now)).toBe('unknown');
    expect(formatRelative('2026-08-28T11:59:40Z', now)).toBe('just now');
    expect(formatRelative('2026-08-28T11:30:00Z', now)).toBe('30 min ago');
    expect(formatRelative('2026-08-27T12:00:00Z', now)).toBe('24 h ago');
    expect(formatRelative('2026-08-20T12:00:00Z', now)).toBe('8 d ago');
    expect(formatRelative('2026-01-01T12:00:00Z', now)).toBe('2026-01-01');
  });
});

describe('users', () => {
  const user = (email: string, extra: Partial<AdminUser> = {}): AdminUser => ({
    email,
    display_name: email,
    created_at: '2026-01-01T00:00:00Z',
    last_seen_at: null,
    is_superuser: false,
    contexts_owned: 0,
    explorations_owned: 0,
    ...extra,
  });

  it('sorts superusers first, then most recently seen', () => {
    const sorted = sortUsers([
      user('c@x.com', { last_seen_at: '2026-08-01T00:00:00Z' }),
      user('a@x.com', { is_superuser: true }),
      user('b@x.com', { last_seen_at: '2026-08-20T00:00:00Z' }),
    ]);
    expect(sorted.map((u) => u.email)).toEqual(['a@x.com', 'b@x.com', 'c@x.com']);
  });

  it('flags users who own nothing', () => {
    expect(isIdleUser(user('a@x.com'))).toBe(true);
    expect(isIdleUser(user('a@x.com', { contexts_owned: 1 }))).toBe(false);
  });
});

describe('describeAudit', () => {
  const entry = (action: string, metadata: Record<string, unknown>) =>
    ({ id: '1', user_email: 'u', action, resource_type: null, resource_id: 'rid', metadata, created_at: null });

  it('renders each known action', () => {
    expect(describeAudit(entry('context.transfer', { title: 'T', from: 'a', to: 'b' }))).toBe('"T" from a to b');
    expect(describeAudit(entry('context.share', { with: '*', permission: 'read' }))).toBe('with * (read)');
    expect(describeAudit(entry('enrichment.run', { query: 'tx_risk', edges: 500, rows: 12, truncated: true }))).toBe('query tx_risk: 500 edge(s) sent, 12 enriched (truncated)');
    expect(describeAudit(entry('context.share', { with: 'x', permission: 'write', updated: true }))).toContain('updated');
    expect(describeAudit(entry('exploration.unshare', { with: 'x' }))).toBe('removed x');
    expect(describeAudit(entry('context.delete', { title: 'T', owner: 'o' }))).toBe('"T" (owner o)');
    expect(describeAudit(entry('context.create', { title: 'T' }))).toBe('"T"');
    expect(describeAudit(entry('query_template.write', { name: 'Hubs', created: true, visibility: 'shared' }))).toBe('"Hubs" created (shared)');
    expect(describeAudit(entry('draft.write', { target: 'case_type', slug: 'onboarding', draft: 'draft-case-type-onboarding' }))).toBe('case type "onboarding" proposed (draft-case-type-onboarding)');
    expect(describeAudit(entry('draft.publish', { target: 'library_doc', slug: 'triage', proposed_by: { agent: 'setup' } }))).toBe('library doc "triage" published, proposed by setup');
    expect(describeAudit(entry('context.update', { title: 'T', fields: ['description', 'context_menu_actions'] }))).toBe('"T": changed description, context_menu_actions');
    expect(describeAudit(entry('precomputed.publish', { name: 'n', provider: 'volume' }))).toBe('n via volume');
    expect(describeAudit(entry('admin.clear_all', { cleared: ['users', 'graph_contexts'] }))).toBe('cleared: users, graph_contexts');
    expect(describeAudit(entry('group.create', { name: 'builders', members: 3 }))).toBe('"builders" (3 members)');
    expect(describeAudit(entry('group.update', { name: 'builders', members: 1 }))).toBe('"builders" (1 member)');
    expect(describeAudit(entry('group.delete', { name: 'builders', rules_removed: 2 }))).toBe('"builders" — 2 rule(s) removed');
    expect(describeAudit(entry('investigation.create', { title: 'T', agent: { name: 'claude' } }))).toBe(
      '"T" — via agent claude',
    );
    expect(describeAudit(entry('group.delete', { name: 'builders' }))).toBe('"builders"');
    expect(describeAudit(entry('investigation.transfer', { title: 'Pix', from: 'a', to: 'b' }))).toBe('"Pix" from a to b');
    expect(describeAudit(entry('investigation.update', { fields: ['status', 'title'] }))).toBe('changed status, title');
    expect(describeAudit(entry('investigation.delete', { title: 'Pix', owner: 'o', reason: 'dup' }))).toBe('"Pix" (owner o) — reason: dup');
    expect(describeAudit(entry('investigation.item_add', { kind: 'graph/exploration_ref', title: 'Pix', item_id: 'i1' }))).toBe('graph/exploration_ref "Pix"');
    expect(describeAudit(entry('permission.update', { permission: 'context.create', mode: 'restricted', rules: 1 }))).toBe('context.create: restricted, 1 rule(s)')
    expect(describeAudit(entry('case_type.write', { slug: 'fraud_ring', label: 'Fraud ring', outcomes: 3, fields: 2 }))).toBe('"Fraud ring" (fraud_ring): 3 outcome(s), 2 field(s)')
    expect(describeAudit(entry('case_type.delete', { slug: 'fraud_ring' }))).toBe('fraud_ring');
  });

  it('falls back to key=value for unknown actions', () => {
    expect(describeAudit(entry('future.action', { a: 1, b: 'x' }))).toBe('a=1, b=x');
    expect(describeAudit(entry('future.action', {}))).toBe('');
  });
});

describe('flagEntries / canClearEnvironment', () => {
  it('lists every boolean of the public config, sorted', () => {
    const flags = flagEntries({ public_config: { style_presets_enabled: true, dev_mode: false, version: '1' } } as any);
    expect(flags).toEqual([
      { key: 'dev_mode', value: false },
      { key: 'style_presets_enabled', value: true },
    ]);
    expect(flagEntries(null)).toEqual([]);
  });

  it('requires the exact confirmation and dev mode', () => {
    expect(canClearEnvironment('CLEAR ALL', true)).toBe(true);
    expect(canClearEnvironment('clear all', true)).toBe(false);
    expect(canClearEnvironment('CLEAR ALL', false)).toBe(false);
  });
});

describe('errorText', () => {
  const axiosError = (detail: unknown) => Object.assign(new Error('Request failed with status code 422'), { response: { data: { detail } } });
  it('names the field of each validation problem, and reads the error envelope', () => {
    expect(errorText(axiosError([
      { loc: ['body', 'outcomes', 0, 'id'], msg: "String should match pattern '^[a-z]'" },
      { loc: ['body', 'label'], msg: 'Field required' },
    ]), 'Save failed')).toBe("outcomes.0.id: String should match pattern '^[a-z]'; label: Field required");
    expect(errorText(axiosError({ error: { code: 'INVALID_LIBRARY_DOC', message: 'a mapping doc is JSON' } }), 'x')).toBe('a mapping doc is JSON');
    expect(errorText(new Error('offline'), 'x')).toBe('offline');
  });
});

describe('IdP claim members', () => {
  const now = new Date('2026-12-23T12:00:00Z');
  const report = (over: Partial<PermissionInspection>): PermissionInspection => ({
    email: 'ana@corp.com',
    is_superuser: false,
    resolved_databricks_groups: [],
    resolution: { source: 'none' },
    group_memberships: [],
    permissions: [],
    ...over,
  });

  it('labels every member kind', () => {
    expect(memberKindLabel('email')).toBe('email');
    expect(memberKindLabel('databricks_group')).toBe('databricks group');
    expect(memberKindLabel('idp_claim')).toBe('IdP claim');
  });

  it('requires claim:value', () => {
    expect(idpClaimError('roles:graph.analyst')).toBeNull();
    expect(idpClaimError('groups:a:b')).toBeNull();
    for (const bad of ['graph.analyst', 'roles:', ':x', ' : ']) {
      expect(idpClaimError(bad)).toContain('claim:value');
    }
  });

  it('describes where the claims came from', () => {
    expect(idpClaimsLine(report({ idp_claims: ['roles:a'], idp_claims_source: 'request' }), now)).toBe(
      'IdP claims: roles:a (on this request)',
    );
    expect(
      idpClaimsLine(
        report({ idp_claims: ['roles:a'], idp_claims_source: 'persisted', idp_claims_seen_at: '2026-12-23T10:00:00Z' }),
        now,
      ),
    ).toBe('IdP claims: roles:a (persisted, 2 h ago)');
    expect(
      idpClaimsLine(report({ idp_claims_source: 'expired', idp_claims_seen_at: '2026-12-20T12:00:00Z' }), now),
    ).toBe('IdP claims: expired (last seen 3 d ago), not counted');
    expect(idpClaimsLine(report({}), now)).toBe('IdP claims: none');
  });
});
