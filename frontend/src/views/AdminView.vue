<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import { useAdminStore } from '@/stores/admin';
import { usePersistence } from '@/composables/usePersistence';
import { useToast } from '@/composables/useToast';
import TransferOwnershipModal from '@/components/admin/TransferOwnershipModal.vue';
import AdminSources from '@/components/admin/AdminSources.vue';
import GroupsPanel from '@/components/admin/GroupsPanel.vue';
import PermissionsMatrix from '@/components/admin/PermissionsMatrix.vue';
import PermissionInspector from '@/components/admin/PermissionInspector.vue';
import {
  CLEAR_CONFIRMATION,
  canClearEnvironment,
  describeAudit,
  filterConfig,
  filterContexts,
  filterExplorations,
  flagEntries,
  formatConfigValue,
  formatRelative,
  isIdleUser,
  sortUsers,
  errorText,
} from '@/utils/adminView';
import type { AdminTab, AgentToken, OAuthClient, OrgAuthoring, OrgLibraryDoc } from '@/types/admin';
import type { CaseType, CaseTypeSpec } from '@/types/investigation';
import CaseTypeEditor from '@/components/admin/CaseTypeEditor.vue';
import LibraryDocEditor, { type LibraryDraft } from '@/components/admin/LibraryDocEditor.vue';
import { api } from '@/services/api';
import type { Exploration, GraphContext } from '@/types/graph';
import type { Investigation } from '@/types/investigation';
import { STATUS_LABELS } from '@/utils/investigationStatus';
import { confirmAction } from '@/composables/useConfirm';

/**
 * Admin area — superuser only. The router guard hides it from everyone else;
 * the backend rejects every /api/admin/* call from a non-superuser regardless.
 * Shows the environment and fixes ownership; it does not edit settings.
 */

const router = useRouter();
const admin = useAdminStore();
const toast = useToast();
const { devMode } = usePersistence();

const TABS: Array<{ id: AdminTab; label: string }> = [
  { id: 'overview', label: 'Overview' },
  { id: 'config', label: 'Config' },
  { id: 'users', label: 'Users' },
  { id: 'contexts', label: 'Contexts' },
  { id: 'explorations', label: 'Explorations' },
  { id: 'investigations', label: 'Investigations' },
  { id: 'agents', label: 'Agent tokens' },
  { id: 'library', label: 'Library' },
  { id: 'case-types', label: 'Case types' },
  { id: 'sources', label: 'Sources' },
  { id: 'groups', label: 'Groups & permissions' },
  { id: 'audit', label: 'Audit' },
  { id: 'danger', label: 'Danger zone' },
];
const agentsEnabled = computed(() => !!admin.overview?.public_config?.agents_enabled);
const visibleTabs = computed(() =>
  TABS.filter((t) => (t.id !== 'danger' || devMode.value) && (t.id !== 'agents' || agentsEnabled.value)),
);

const tab = ref<AdminTab>('overview');
const loaded = ref<Set<AdminTab>>(new Set());

async function loadTab(id: AdminTab, force = false) {
  if (!force && loaded.value.has(id)) return;
  loaded.value.add(id);
  switch (id) {
    case 'overview':
      await admin.fetchOverview();
      break;
    case 'config':
      await admin.fetchConfig();
      break;
    case 'users':
      await admin.fetchUsers({ q: userQuery.value || undefined, page_size: 200 });
      break;
    case 'contexts':
      await Promise.all([admin.fetchContexts(), admin.fetchUsers({ page_size: 200 })]);
      break;
    case 'explorations':
      await Promise.all([admin.fetchExplorations(), admin.fetchContexts(), admin.fetchUsers({ page_size: 200 })]);
      break;
    case 'investigations':
      await Promise.all([admin.fetchInvestigations(), admin.fetchUsers({ page_size: 200 })]);
      break;
    case 'agents':
      await Promise.all([admin.fetchAgentTokens(), oauthEnabled ? admin.fetchOAuthClients() : Promise.resolve()]);
      break;
    case 'library':
      await Promise.all([loadLibrary(), loadAuthoring(), caseTypes.value.length ? Promise.resolve() : loadCaseTypes()]);
      break;
    case 'case-types':
      await Promise.all([loadCaseTypes(), loadAuthoring(), loadTypeContexts(), library.value.length ? Promise.resolve() : loadLibrary()]);
      break;
    case 'groups':
      // Users feed the member/inspector datalists; permissions feed the
      // matrix and the per-group rule counts.
      await Promise.all([
        admin.fetchGroups(),
        admin.fetchPermissions(),
        admin.fetchUsers({ page_size: 200 }),
      ]);
      break;
    case 'audit':
      await admin.fetchAudit({ page: auditPage.value, page_size: AUDIT_PAGE_SIZE, ...auditFilters.value });
      break;
    default:
      break;
  }
}

function selectTab(id: AdminTab) {
  tab.value = id;
  void loadTab(id);
}

onMounted(() => loadTab('overview'));

// --- Library and case types (05 §6, 06 §1) -----------------------------------
// Local state on purpose: two small editors over /api/admin/library and
// /api/admin/case-types; agents read the same data as org:// resources.

const library = ref<OrgLibraryDoc[]>([]);
const libraryError = ref<string | null>(null);
const libraryDraft = ref<LibraryDraft | null>(null);
/** What the help and the "Ask an AI" prompts of both editors are built from (06). */
const authoring = ref<OrgAuthoring | null>(null);
async function loadAuthoring() {
  if (authoring.value) return;
  try {
    authoring.value = await api.getOrgAuthoring();
  } catch {
    /* older server: the editors work without the help */
  }
}
/** The contexts this admin reads, for a case type's "Data" picker (the editor takes ids without them). */
const typeContexts = ref<{ id: string; title: string }[]>([]);
async function loadTypeContexts() {
  if (typeContexts.value.length) return;
  try {
    typeContexts.value = (await api.getGraphContexts()).map((c) => ({ id: c.id, title: c.title }));
  } catch {
    /* the picker falls back to typing the id */
  }
}
const caseTypes = ref<CaseType[]>([]);
/** The type being edited: null = none, 'new' = a new one. */
const caseTypeDraft = ref<CaseType | 'new' | null>(null);
const caseTypeBusy = ref(false);

async function loadLibrary() {
  libraryError.value = null;
  try {
    // Drafts are listed only when asked for: they are proposals, not guidance.
    const [docs, drafts] = await Promise.all([api.getOrgLibrary(), api.getOrgLibrary('draft')]);
    library.value = [...docs, ...drafts];
  } catch (e) {
    libraryError.value = (e as Error).message || 'Failed to load the library';
  }
}
function editDoc(doc: OrgLibraryDoc) {
  if (doc.kind === 'draft') return; // drafts are reviewed and published whole, in their own list
  libraryDraft.value = { slug: doc.slug, title: doc.title, kind: doc.kind, body: doc.body, isNew: false };
}
function newDoc() {
  libraryDraft.value = { slug: '', title: '', kind: 'playbook', body: '', isNew: true };
}
async function saveDoc(d: LibraryDraft) {
  try {
    const payload = { title: d.title.trim(), kind: d.kind, body: d.body };
    const saved = d.isNew ? await api.createAdminLibraryDoc({ slug: d.slug.trim(), ...payload }) : await api.putAdminLibraryDoc(d.slug, payload);
    library.value = [...library.value.filter((x) => x.slug !== saved.slug), saved].sort((a, b) => a.slug.localeCompare(b.slug));
    libraryDraft.value = null;
    toast.success(`Saved ${saved.slug}`);
  } catch (e) {
    toast.error(errorText(e, 'Save failed'));
  }
}
/** Agents' proposals (phase 3): a draft is JSON {target, slug, spec, proposed_by}; publishing is a superuser's act. */
interface DraftBody { target: 'case_type' | 'library_doc'; slug: string; spec: Record<string, unknown>; proposed_by?: { agent?: string; for?: string; at?: string } }
const drafts = computed(() =>
  library.value
    .filter((d) => d.kind === 'draft')
    .map((doc) => {
      let body: DraftBody | null = null;
      try {
        body = JSON.parse(doc.body) as DraftBody;
      } catch {
        /* shown with the raw body */
      }
      return { doc, body };
    }),
);
const libraryDocs = computed(() => library.value.filter((d) => d.kind !== 'draft'));
const openDraft = ref<string | null>(null);
async function publishDraft(doc: OrgLibraryDoc, body: DraftBody | null) {
  const what = body ? `${body.target === 'case_type' ? 'case type' : 'library doc'} "${body.slug}"` : doc.slug;
  const replaces = body && (body.target === 'case_type' ? caseTypes.value.some((t) => t.slug === body.slug) : library.value.some((d) => d.slug === body.slug));
  const ok = await confirmAction({
    title: 'Publish draft',
    message: `Publish the ${what}${replaces ? ', replacing the one in use' : ''}? Everyone sees it from now on.`,
    confirmLabel: 'Publish',
  });
  if (!ok) return;
  try {
    await api.publishAdminDraft(doc.slug);
    toast.success(`Published ${what}`);
    await Promise.all([loadLibrary(), loadCaseTypes()]);
  } catch (e) {
    toast.error(errorText(e, 'Publish failed'));
  }
}
async function discardDraft(doc: OrgLibraryDoc) {
  if (!(await confirmAction({ title: 'Discard draft', message: 'Discard this draft? Nothing it proposes is applied.', confirmLabel: 'Discard', danger: true }))) return;
  try {
    await api.deleteAdminLibraryDoc(doc.slug);
    await loadLibrary();
  } catch (e) {
    toast.error(errorText(e, 'Discard failed'));
  }
}

async function deleteDoc(doc: OrgLibraryDoc) {
  const what = doc.seeded ? null : 'Delete this doc? A built-in playbook with the same slug shows again.';
  if (what && !(await confirmAction({ title: 'Delete library doc', message: what, confirmLabel: 'Delete', danger: true }))) return;
  try {
    await api.deleteAdminLibraryDoc(doc.slug);
    await loadLibrary();
    if (libraryDraft.value?.slug === doc.slug) libraryDraft.value = null;
  } catch (e) {
    toast.error((e as Error).message || 'Delete failed');
  }
}

async function loadCaseTypes() {
  try {
    caseTypes.value = await api.getCaseTypes();
  } catch (e) {
    toast.error((e as Error).message || 'Failed to load the case types');
  }
}
async function saveCaseType(slug: string, spec: CaseTypeSpec) {
  caseTypeBusy.value = true;
  try {
    const saved = await api.putAdminCaseType(slug, spec);
    caseTypes.value = [...caseTypes.value.filter((t) => t.slug !== saved.slug), saved].sort((a, b) =>
      a.builtin === b.builtin ? a.label.localeCompare(b.label) : a.builtin ? -1 : 1,
    );
    caseTypeDraft.value = null;
    toast.success(`Saved ${saved.label}`);
  } catch (e) {
    toast.error(errorText(e, 'Save failed'));
  } finally {
    caseTypeBusy.value = false;
  }
}
async function deleteCaseType(t: CaseType) {
  if (!(await confirmAction({ title: 'Delete case type', message: `Delete “${t.label}”? Only a type no case uses can go.`, confirmLabel: 'Delete', danger: true }))) return;
  try {
    await api.deleteAdminCaseType(t.slug);
    caseTypes.value = caseTypes.value.filter((x) => x.slug !== t.slug);
  } catch (e) {
    toast.error(errorText(e, 'Delete failed'));
  }
}
/** The `{error: {message}}` of the API, else the generic message. */

// --- Overview ---------------------------------------------------------------

const flags = computed(() => flagEntries(admin.overview));
const datasourceTypes = computed(() => {
  const ds = admin.overview?.public_config?.datasources as Record<string, boolean> | undefined;
  return ds ? Object.entries(ds) : [];
});
const connections = computed(
  () => (admin.overview?.public_config?.datasource_connections as Array<{ name: string; label?: string }>) || [],
);
const shareDomains = computed(() => (admin.overview?.public_config?.allowed_share_domains as string[]) || []);

// --- Config -----------------------------------------------------------------

const configQuery = ref('');
const filteredConfig = computed(() => filterConfig(admin.config, configQuery.value));

// --- Users ------------------------------------------------------------------

const userQuery = ref('');
const sortedUsers = computed(() => sortUsers(admin.users));
let userSearchTimer: ReturnType<typeof setTimeout> | undefined;
watch(userQuery, () => {
  clearTimeout(userSearchTimer);
  userSearchTimer = setTimeout(() => loadTab('users', true), 250);
});
const knownEmails = computed(() => admin.users.map((u) => u.email));

/** Clicking a user drills into their contexts / explorations. */
const ownerFilter = ref<string | null>(null);
function showResourcesOf(email: string, target: 'contexts' | 'explorations') {
  ownerFilter.value = email;
  selectTab(target);
}

// --- Contexts / explorations ------------------------------------------------

const resourceQuery = ref('');
const contextTitles = computed(() => new Map(admin.contexts.map((c) => [c.id, c.title])));
const filteredContexts = computed(() =>
  filterContexts(admin.contexts, { owner: ownerFilter.value, query: resourceQuery.value }),
);
const filteredExplorations = computed(() =>
  filterExplorations(admin.explorations, contextTitles.value, {
    owner: ownerFilter.value,
    query: resourceQuery.value,
  }),
);

const filteredInvestigations = computed(() => {
  const owner = (ownerFilter.value || '').toLowerCase();
  const q = resourceQuery.value.trim().toLowerCase();
  return admin.investigations.filter(
    (i) =>
      (!owner || i.owner_email.toLowerCase() === owner) &&
      (!q || [i.title, i.owner_email, i.assignee_email ?? '', i.case_type ?? ''].join(' ').toLowerCase().includes(q)),
  );
});

/** MCP over OAuth: DCR clients are listed (and removable) only when the flow is on. */
const oauthEnabled = window.__GRAPH_LAGOON_CONFIG__?.mcp_oauth_enabled === true;

async function removeOAuthClient(client: OAuthClient) {
  const name = client.client_name || client.client_id;
  const ok = await confirmAction({
    title: `Remove OAuth client “${name}”?`,
    message: 'Every connection it holds is revoked. It can register again, and people would have to approve it again.',
    confirmLabel: 'Remove',
    danger: true,
  });
  if (!ok) return;
  if (await admin.deleteOAuthClient(client.client_id)) toast.success(`Removed "${name}"`);
  else toast.error(admin.error || 'Remove failed');
}

async function revokeAgentToken(token: AgentToken) {
  const ok = await confirmAction({
    title: `Revoke agent token “${token.name}”?`,
    message: `Owned by ${token.owner_email}. The agent loses access at once.`,
    confirmLabel: 'Revoke',
    danger: true,
  });
  if (!ok) return;
  if (await admin.revokeAgentToken(token.id)) toast.success(`Revoked "${token.name}"`);
  else toast.error(admin.error || 'Revoke failed');
}

async function removeContext(ctx: GraphContext) {
  const ok = await confirmAction({
    title: `Delete context “${ctx.title}”?`,
    message: `Owned by ${ctx.owner_email}. This also deletes its explorations.`,
    confirmLabel: 'Delete',
    danger: true,
  });
  if (!ok) return;
  if (await admin.deleteContext(ctx.id)) toast.success(`Deleted "${ctx.title}"`);
  else toast.error(admin.error || 'Delete failed');
}

async function removeExploration(exp: Exploration) {
  const ok = await confirmAction({
    title: `Delete exploration “${exp.title}”?`,
    message: `Owned by ${exp.owner_email}.`,
    confirmLabel: 'Delete',
    danger: true,
  });
  if (!ok) return;
  if (await admin.deleteExploration(exp.id)) toast.success(`Deleted "${exp.title}"`);
  else toast.error(admin.error || 'Delete failed');
}

// --- Transfer ---------------------------------------------------------------

type TransferKind = 'context' | 'exploration' | 'investigation';
const transferTarget = ref<{ kind: TransferKind; id: string; title: string; owner: string } | null>(null);

function openTransfer(kind: TransferKind, item: GraphContext | Exploration | Investigation) {
  transferTarget.value = { kind, id: item.id, title: item.title, owner: item.owner_email };
}

async function confirmTransfer(newOwner: string) {
  const target = transferTarget.value;
  if (!target) return;
  const transfer = {
    context: admin.transferContext,
    exploration: admin.transferExploration,
    investigation: admin.transferInvestigation,
  }[target.kind];
  const ok = await transfer(target.id, newOwner);
  if (ok) {
    toast.success(`"${target.title}" now belongs to ${newOwner}`);
    transferTarget.value = null;
    loaded.value.delete('users');
    loaded.value.delete('audit');
  } else {
    toast.error(admin.error || 'Transfer failed');
  }
}

// --- Audit ------------------------------------------------------------------

const AUDIT_PAGE_SIZE = 50;
const auditPage = ref(1);
const auditFilters = ref<{ user?: string; action?: string }>({});
const auditUser = ref('');
const auditAction = ref('');
const auditPages = computed(() => Math.max(1, Math.ceil(admin.auditTotal / AUDIT_PAGE_SIZE)));

function applyAuditFilters() {
  auditFilters.value = {
    user: auditUser.value.trim() || undefined,
    action: auditAction.value || undefined,
  };
  auditPage.value = 1;
  void loadTab('audit', true);
}
function goAuditPage(delta: number) {
  auditPage.value = Math.min(auditPages.value, Math.max(1, auditPage.value + delta));
  void loadTab('audit', true);
}

// --- Danger zone ------------------------------------------------------------

const clearInput = ref('');
const clearBusy = ref(false);
const canClear = computed(() => canClearEnvironment(clearInput.value, devMode.value) && !clearBusy.value);

async function clearEnvironment() {
  if (!canClear.value) return;
  clearBusy.value = true;
  try {
    if (await admin.clearEnvironment(clearInput.value)) {
      toast.success('Environment cleared');
      clearInput.value = '';
      loaded.value.clear();
      tab.value = 'overview';
      await loadTab('overview', true);
    } else {
      toast.error(admin.error || 'Clear failed');
    }
  } finally {
    clearBusy.value = false;
  }
}

function openGraph(id: string) {
  router.push(`/graph/${id}`);
}
</script>

<template>
  <div class="container admin-view" data-testid="admin-view">
    <div class="page-header">
      <h1>Admin</h1>
      <span class="admin-subtitle">Environment, users, ownership and audit — superusers only</span>
    </div>

    <div v-if="devMode" class="dev-banner" data-testid="admin-dev-banner">
      <strong>Dev mode.</strong> Identity is chosen by the client (login page), so this area is
      not a security boundary here. In production the proxy supplies the identity and only
      <code>GRAPH_LAGOON_SUPERUSER_EMAILS</code> reach it.
    </div>

    <nav class="admin-tabs" role="tablist">
      <button
        v-for="t in visibleTabs"
        :key="t.id"
        type="button"
        role="tab"
        class="admin-tab"
        :class="{ active: tab === t.id, danger: t.id === 'danger' }"
        :aria-selected="tab === t.id"
        :data-testid="`admin-tab-${t.id}`"
        @click="selectTab(t.id)"
      >
        {{ t.label }}
      </button>
    </nav>

    <div v-if="admin.error" class="error-message" data-testid="admin-error">{{ admin.error }}</div>

    <!-- Overview -->
    <section v-if="tab === 'overview'" class="tab-panel" data-testid="admin-overview">
      <div v-if="admin.loading.overview && !admin.overview" class="loading"></div>
      <template v-else-if="admin.overview">
        <div class="cards-grid">
          <div class="card stat-card">
            <h3>Environment</h3>
            <dl>
              <dt>Version</dt><dd>{{ admin.overview.version }}</dd>
              <dt>Mode</dt>
              <dd>
                <span class="badge" :class="admin.overview.dev_mode ? 'badge-warning' : 'badge-primary'">
                  {{ admin.overview.dev_mode ? 'dev' : 'production' }}
                </span>
                <span v-if="admin.overview.databricks_mode" class="badge badge-secondary">databricks</span>
              </dd>
              <template v-if="admin.overview.auth">
                <dt>Identity</dt>
                <dd data-testid="admin-auth">
                  <span
                    class="badge"
                    :class="admin.overview.auth.mode === 'databricks' ? 'badge-primary' : 'badge-warning'"
                    :title="admin.overview.auth.mode === 'databricks'
                      ? 'Every identity is verified with the workspace'
                      : 'X-Forwarded-Email is trusted as the proxy set it (GRAPH_LAGOON_AUTH_MODE)'"
                  >
                    {{ admin.overview.auth.mode === 'databricks' ? 'verified (databricks)' : 'header' }}
                  </span>
                  <span class="muted"> · this request carried:</span>
                  <code
                    v-for="(present, name) in admin.overview.auth.forwarded_headers"
                    :key="name"
                    class="header-flag"
                    :data-present="present"
                    :title="present ? 'present' : 'absent'"
                  >{{ present ? '✓' : '✗' }} {{ name }}</code>
                </dd>
              </template>
              <dt>Persistence</dt>
              <dd>
                <code data-testid="admin-persistence">{{ admin.overview.persistence_backend }}</code>
                <span v-if="admin.overview.alembic_version" class="muted"> · migration {{ admin.overview.alembic_version }}</span>
              </dd>
              <dt>Database</dt>
              <dd>
                <span class="health" :data-status="admin.overview.health.database?.status">
                  {{ admin.overview.health.database?.status }}
                </span>
                <span v-if="admin.overview.health.database?.latency_ms != null" class="muted">
                  {{ admin.overview.health.database?.latency_ms }} ms
                </span>
              </dd>
              <dt>Warehouse</dt>
              <dd>
                <span v-if="admin.warehouseHealth" class="health" :data-status="admin.warehouseHealth.status">
                  {{ admin.warehouseHealth.status }}
                  <span v-if="admin.warehouseHealth.latency_ms != null" class="muted">{{ admin.warehouseHealth.latency_ms }} ms</span>
                  <span v-if="admin.warehouseHealth.detail" class="muted"> · {{ admin.warehouseHealth.detail }}</span>
                </span>
                <button
                  type="button"
                  class="btn btn-outline btn-sm"
                  data-testid="admin-probe-warehouse"
                  :disabled="admin.loading.warehouse"
                  title="On demand: probing can wake a stopped SQL warehouse"
                  @click="admin.probeWarehouse()"
                >
                  {{ admin.loading.warehouse ? 'Probing…' : 'Probe warehouse' }}
                </button>
              </dd>
            </dl>
          </div>

          <div class="card stat-card">
            <h3>Counts</h3>
            <div class="counts" data-testid="admin-counts">
              <div><span class="count">{{ admin.overview.counts.users }}</span><span>users</span></div>
              <div><span class="count">{{ admin.overview.counts.contexts }}</span><span>contexts</span></div>
              <div><span class="count">{{ admin.overview.counts.explorations }}</span><span>explorations</span></div>
              <div><span class="count">{{ admin.overview.counts.investigations ?? 0 }}</span><span>investigations</span></div>
              <div><span class="count">{{ admin.overview.counts.query_templates }}</span><span>templates</span></div>
              <div><span class="count">{{ admin.overview.counts.audit_entries }}</span><span>audit entries</span></div>
            </div>
          </div>

          <div class="card stat-card">
            <h3>Superusers</h3>
            <ul class="plain-list" data-testid="admin-superusers">
              <li v-for="email in admin.overview.superusers" :key="email"><code>{{ email }}</code></li>
              <li v-if="admin.overview.superusers.length === 0" class="muted">none configured</li>
            </ul>
            <p class="hint">Set by <code>GRAPH_LAGOON_SUPERUSER_EMAILS</code>; restart to apply changes.</p>
            <h4>Share domains</h4>
            <p v-if="shareDomains.length === 0" class="muted">no wildcard domains allowed</p>
            <p v-else><code v-for="d in shareDomains" :key="d" class="chip">*@{{ d }}</code></p>
          </div>

          <div class="card stat-card">
            <h3>Storage</h3>
            <dl>
              <dt>Snapshots</dt><dd><code>{{ admin.overview.storage.exploration_snapshots }}</code></dd>
              <dt>Precomputed graphs</dt><dd><code>{{ admin.overview.storage.precomputed_graphs }}</code></dd>
              <dt>Style presets</dt><dd><code>{{ admin.overview.storage.style_presets }}</code></dd>
            </dl>
          </div>

          <div class="card stat-card">
            <h3>Feature flags</h3>
            <ul class="plain-list" data-testid="admin-flags">
              <li v-for="f in flags" :key="f.key">
                <span class="flag-dot" :class="{ on: f.value }"></span><code>{{ f.key }}</code>
              </li>
            </ul>
          </div>

          <div class="card stat-card">
            <h3>Datasources</h3>
            <ul class="plain-list">
              <li v-for="[name, on] in datasourceTypes" :key="name">
                <span class="flag-dot" :class="{ on }"></span><code>{{ name }}</code>
              </li>
            </ul>
            <template v-if="connections.length">
              <h4>REST connections</h4>
              <ul class="plain-list">
                <li v-for="c in connections" :key="c.name"><code>{{ c.name }}</code> <span class="muted">{{ c.label }}</span></li>
              </ul>
            </template>
          </div>
        </div>
      </template>
    </section>

    <!-- Config -->
    <section v-else-if="tab === 'config'" class="tab-panel" data-testid="admin-config">
      <div class="search-bar card">
        <input v-model="configQuery" type="text" class="form-control" placeholder="Filter settings…" data-testid="admin-config-search" />
        <span class="muted">{{ filteredConfig.length }} of {{ admin.config.length }}</span>
      </div>
      <div v-if="admin.loading.config && admin.config.length === 0" class="loading"></div>
      <div v-else class="card table-card">
        <table class="admin-table">
          <thead><tr><th>Setting</th><th>Env var</th><th>Value</th></tr></thead>
          <tbody>
            <tr v-for="e in filteredConfig" :key="e.key" :data-kind="e.kind">
              <td><code>{{ e.key }}</code></td>
              <td class="muted"><code>{{ e.env_var }}</code></td>
              <td>
                <span v-if="e.kind === 'secret'" class="badge" :class="e.value === 'set' ? 'badge-primary' : 'badge-secondary'">
                  {{ e.value }}
                </span>
                <span v-else class="value">{{ formatConfigValue(e) }}</span>
              </td>
            </tr>
          </tbody>
        </table>
        <p class="hint">Settings are read at start-up; secrets are shown only as set / not set. Edit the environment and restart to change them.</p>
      </div>
    </section>

    <!-- Users -->
    <section v-else-if="tab === 'users'" class="tab-panel" data-testid="admin-users">
      <div class="search-bar card">
        <input v-model="userQuery" type="text" class="form-control" placeholder="Search users…" data-testid="admin-users-search" />
        <span class="muted">{{ admin.usersTotal }} users</span>
      </div>
      <div v-if="admin.loading.users && admin.users.length === 0" class="loading"></div>
      <div v-else-if="sortedUsers.length === 0" class="empty-state card"><h3>No users</h3><p>Users appear after their first request.</p></div>
      <div v-else class="card" data-testid="admin-users-list">
        <div v-for="u in sortedUsers" :key="u.email" class="list-item" :data-email="u.email">
          <div class="list-item-content">
            <div class="list-item-title">
              {{ u.email }}
              <span v-if="u.is_superuser" class="badge badge-warning" data-testid="admin-superuser-badge">superuser</span>
              <span v-else-if="isIdleUser(u)" class="badge badge-secondary">owns nothing</span>
            </div>
            <div class="list-item-subtitle">
              {{ u.display_name }} · last seen {{ formatRelative(u.last_seen_at) }} · joined {{ formatRelative(u.created_at) }}
            </div>
          </div>
          <div class="list-item-actions">
            <button type="button" class="btn btn-outline btn-sm" @click="showResourcesOf(u.email, 'contexts')">
              {{ u.contexts_owned }} contexts
            </button>
            <button type="button" class="btn btn-outline btn-sm" @click="showResourcesOf(u.email, 'explorations')">
              {{ u.explorations_owned }} explorations
            </button>
          </div>
        </div>
      </div>
    </section>

    <!-- Contexts -->
    <section v-else-if="tab === 'contexts'" class="tab-panel" data-testid="admin-contexts">
      <div class="search-bar card">
        <input v-model="resourceQuery" type="text" class="form-control" placeholder="Search contexts…" data-testid="admin-contexts-search" />
        <span v-if="ownerFilter" class="chip owner-chip">
          owner: {{ ownerFilter }} <button type="button" class="chip-close" aria-label="Clear owner filter" @click="ownerFilter = null">&times;</button>
        </span>
        <span class="muted">{{ filteredContexts.length }} of {{ admin.contexts.length }}</span>
      </div>
      <div v-if="admin.loading.contexts && admin.contexts.length === 0" class="loading"></div>
      <div v-else-if="filteredContexts.length === 0" class="empty-state card"><h3>No contexts</h3></div>
      <div v-else class="card" data-testid="admin-contexts-list">
        <div v-for="ctx in filteredContexts" :key="ctx.id" class="list-item" :data-context-id="ctx.id">
          <div class="list-item-content">
            <div class="list-item-title">{{ ctx.title }}</div>
            <div class="list-item-subtitle">
              owner <code>{{ ctx.owner_email }}</code>
              · {{ ctx.datasource_type || 'sql_warehouse' }}
              · {{ ctx.shared_with?.length || 0 }} shares
              · updated {{ formatRelative(ctx.updated_at) }}
            </div>
          </div>
          <div class="list-item-actions">
            <button type="button" class="btn btn-outline btn-sm" @click="openGraph(ctx.id)">Open</button>
            <button type="button" class="btn btn-secondary btn-sm" data-testid="admin-transfer-btn" @click="openTransfer('context', ctx)">Transfer</button>
            <button type="button" class="btn btn-danger btn-sm" data-testid="admin-delete-context-btn" @click="removeContext(ctx)">Delete</button>
          </div>
        </div>
      </div>
    </section>

    <!-- Explorations -->
    <section v-else-if="tab === 'explorations'" class="tab-panel" data-testid="admin-explorations">
      <div class="search-bar card">
        <input v-model="resourceQuery" type="text" class="form-control" placeholder="Search explorations…" data-testid="admin-explorations-search" />
        <span v-if="ownerFilter" class="chip owner-chip">
          owner: {{ ownerFilter }} <button type="button" class="chip-close" aria-label="Clear owner filter" @click="ownerFilter = null">&times;</button>
        </span>
        <span class="muted">{{ filteredExplorations.length }} of {{ admin.explorations.length }}</span>
      </div>
      <div v-if="admin.loading.explorations && admin.explorations.length === 0" class="loading"></div>
      <div v-else-if="filteredExplorations.length === 0" class="empty-state card"><h3>No explorations</h3></div>
      <div v-else class="card" data-testid="admin-explorations-list">
        <div v-for="exp in filteredExplorations" :key="exp.id" class="list-item" :data-exploration-id="exp.id">
          <div class="list-item-content">
            <div class="list-item-title">{{ exp.title }}</div>
            <div class="list-item-subtitle">
              in {{ contextTitles.get(exp.graph_context_id) || exp.graph_context_id }}
              · owner <code>{{ exp.owner_email }}</code>
              · {{ exp.shared_with?.length || 0 }} shares
              · updated {{ formatRelative(exp.updated_at) }}
            </div>
          </div>
          <div class="list-item-actions">
            <button type="button" class="btn btn-secondary btn-sm" data-testid="admin-transfer-exploration-btn" @click="openTransfer('exploration', exp)">Transfer</button>
            <button type="button" class="btn btn-danger btn-sm" @click="removeExploration(exp)">Delete</button>
          </div>
        </div>
      </div>
    </section>

    <!-- Investigations: a superuser sees every case and its owner -->
    <section v-else-if="tab === 'investigations'" class="tab-panel" data-testid="admin-investigations">
      <div class="search-bar card">
        <input v-model="resourceQuery" type="text" class="form-control" placeholder="Search investigations…" />
        <span v-if="ownerFilter" class="chip owner-chip">
          owner: {{ ownerFilter }} <button type="button" class="chip-close" aria-label="Clear owner filter" @click="ownerFilter = null">&times;</button>
        </span>
        <span class="muted">{{ filteredInvestigations.length }} of {{ admin.investigations.length }}</span>
      </div>
      <div v-if="admin.loading.investigations && admin.investigations.length === 0" class="loading"></div>
      <div v-else-if="filteredInvestigations.length === 0" class="empty-state card"><h3>No investigations</h3></div>
      <div v-else class="card" data-testid="admin-investigations-list">
        <div v-for="inv in filteredInvestigations" :key="inv.id" class="list-item" :data-investigation-id="inv.id">
          <div class="list-item-content">
            <div class="list-item-title">{{ inv.title }}</div>
            <div class="list-item-subtitle">
              owner <code>{{ inv.owner_email }}</code>
              <template v-if="inv.assignee_email"> · assignee <code>{{ inv.assignee_email }}</code></template>
              · {{ STATUS_LABELS[inv.status] ?? inv.status }}
              · {{ inv.item_count ?? 0 }} items
              · {{ inv.shared_with?.length || 0 }} shares
              · updated {{ formatRelative(inv.updated_at) }}
            </div>
          </div>
          <div class="list-item-actions">
            <button type="button" class="btn btn-outline btn-sm" @click="router.push(`/investigations/${inv.id}`)">Open</button>
            <button type="button" class="btn btn-secondary btn-sm" data-testid="admin-transfer-investigation-btn" @click="openTransfer('investigation', inv)">Transfer</button>
          </div>
        </div>
      </div>
    </section>

    <!-- Agent tokens (03-arquitetura §8.2): every user's, revocable -->
    <AdminSources v-else-if="tab === 'sources'" class="tab-panel" />

    <section v-else-if="tab === 'agents'" class="tab-panel" data-testid="admin-agents">
      <div v-if="admin.loading.agents && admin.agentTokens.length === 0" class="loading"></div>
      <div v-else-if="admin.agentTokens.length === 0" class="empty-state card"><h3>No agent tokens</h3></div>
      <div v-else class="card" data-testid="admin-agent-tokens-list">
        <div v-for="t in admin.agentTokens" :key="t.id" class="list-item" :data-agent-token-id="t.id">
          <div class="list-item-content">
            <div class="list-item-title">
              {{ t.name }}
              <span v-if="t.kind === 'oauth'" class="badge badge-secondary" :data-testid="`admin-token-oauth-${t.id}`">via OAuth{{ t.program && t.program !== t.name ? ` · ${t.program}` : '' }}</span>
            </div>
            <div class="list-item-subtitle">
              owner <code>{{ t.owner_email }}</code>
              · {{ t.scope === 'case' ? `${(t.investigation_ids ?? []).length} case(s)` : 'every case' }}
              · created {{ formatRelative(t.created_at) }}
              · {{ t.revoked_at ? 'revoked' : t.active ? `expires ${t.expires_at.slice(0, 10)}` : 'expired' }}
            </div>
          </div>
          <div class="list-item-actions">
            <button
              v-if="t.active"
              type="button"
              class="btn btn-secondary btn-sm"
              data-testid="admin-revoke-agent-token-btn"
              @click="revokeAgentToken(t)"
            >
              Revoke
            </button>
          </div>
        </div>
      </div>
      <template v-if="oauthEnabled">
        <h3 class="section-heading">OAuth clients (DCR)</h3>
        <p class="admin-subtitle">
          MCP clients that registered themselves. Clients identified by a metadata URL (CIMD) are fetched when used and
          never stored, so they are not listed. Removing a client revokes its connections.
        </p>
        <div v-if="admin.oauthClients.length === 0" class="empty-state card" data-testid="admin-oauth-clients-empty">
          <h3>No registered clients</h3>
        </div>
        <div v-else class="card" data-testid="admin-oauth-clients">
          <div v-for="c in admin.oauthClients" :key="c.client_id" class="list-item" :data-oauth-client-id="c.client_id">
            <div class="list-item-content">
              <div class="list-item-title">{{ c.client_name || 'Unnamed client' }}</div>
              <div class="list-item-subtitle">
                <code>{{ c.client_id }}</code>
                · redirects to {{ c.redirect_uris.join(', ') || '—' }}
                <template v-if="c.created_at"> · registered {{ formatRelative(c.created_at) }}</template>
              </div>
            </div>
            <div class="list-item-actions">
              <button
                type="button"
                class="btn btn-secondary btn-sm"
                data-testid="admin-remove-oauth-client-btn"
                @click="removeOAuthClient(c)"
              >
                Remove
              </button>
            </div>
          </div>
        </div>
      </template>
    </section>

    <!-- Org library (05 §6): playbooks agents read as org://playbooks/{slug} and MCP prompts -->
    <section v-else-if="tab === 'library'" class="tab-panel" data-testid="admin-library">
      <p class="admin-subtitle">
        Playbooks (steps an AI agent follows; agents get them as prompts), report templates (markdown with
        placeholders, drafted over a case from the dossier) and file mappings (JSON the import wizard starts from).
        Built-in playbooks are marked <em>seeded</em>; editing one stores your version, deleting your version restores
        it. Each editor has a <b>?</b> reference and <b>Ask an AI</b>.
      </p>
      <div v-if="libraryError" class="error">{{ libraryError }}</div>
      <div v-if="drafts.length" class="card drafts" data-testid="admin-drafts">
        <h3>Drafts from agents <span class="muted">· {{ drafts.length }} waiting</span></h3>
        <p class="muted">An agent with an author token proposed these. Nothing changes until you publish one.</p>
        <div v-for="{ doc, body } in drafts" :key="doc.slug" class="list-item draft" :data-draft-slug="doc.slug">
          <div class="list-item-content">
            <div class="list-item-title">
              {{ body ? (body.target === 'case_type' ? 'Case type' : 'Library doc') : 'Draft' }} <code>{{ body?.slug ?? doc.slug }}</code>
              <template v-if="body?.spec?.label || body?.spec?.title"> · {{ body.spec.label ?? body.spec.title }}</template>
            </div>
            <div class="list-item-subtitle">
              <template v-if="body?.proposed_by">by {{ body.proposed_by.agent ?? 'an agent' }} for {{ body.proposed_by.for }}</template>
              <template v-if="doc.updated_at"> · {{ formatRelative(doc.updated_at) }}</template>
              <template v-if="body && (body.target === 'case_type' ? caseTypes.some((t) => t.slug === body!.slug) : libraryDocs.some((d) => d.slug === body!.slug))"> · replaces the one in use</template>
            </div>
            <pre v-if="openDraft === doc.slug" class="draft-body" data-testid="admin-draft-body">{{ body ? JSON.stringify(body.spec, null, 2) : doc.body }}</pre>
          </div>
          <div class="list-item-actions">
            <button type="button" class="btn btn-secondary btn-sm" :data-testid="`admin-draft-review-${doc.slug}`" @click="openDraft = openDraft === doc.slug ? null : doc.slug">{{ openDraft === doc.slug ? 'Hide' : 'Review' }}</button>
            <button type="button" class="btn btn-primary btn-sm" :disabled="!body" :data-testid="`admin-draft-publish-${doc.slug}`" @click="publishDraft(doc, body)">Publish</button>
            <button type="button" class="btn btn-outline btn-sm" :data-testid="`admin-draft-discard-${doc.slug}`" @click="discardDraft(doc)">Discard</button>
          </div>
        </div>
      </div>
      <div class="two-cols">
        <div class="card" data-testid="admin-library-list">
          <div v-for="doc in libraryDocs" :key="doc.slug" class="list-item" :data-library-slug="doc.slug">
            <div class="list-item-content">
              <div class="list-item-title">{{ doc.title }} <code>{{ doc.slug }}</code></div>
              <div class="list-item-subtitle">{{ doc.kind }}<template v-if="doc.seeded"> · seeded</template><template v-else-if="doc.updated_at"> · edited {{ formatRelative(doc.updated_at) }}</template></div>
            </div>
            <div class="list-item-actions">
              <button type="button" class="btn btn-secondary btn-sm" @click="editDoc(doc)">Edit</button>
              <button v-if="!doc.seeded" type="button" class="btn btn-outline btn-sm" @click="deleteDoc(doc)">Delete</button>
            </div>
          </div>
          <div class="list-item">
            <button type="button" class="btn btn-primary btn-sm" data-testid="admin-library-new" @click="newDoc">New doc</button>
          </div>
        </div>
        <LibraryDocEditor
          v-if="libraryDraft"
          :key="libraryDraft.isNew ? 'new' : libraryDraft.slug"
          :draft="libraryDraft"
          :authoring="authoring"
          :case-types="caseTypes"
          @save="saveDoc"
          @cancel="libraryDraft = null"
        />
      </div>
    </section>

    <!-- Case types (06 §1): what the org investigates, as data -->
    <section v-else-if="tab === 'case-types'" class="tab-panel" data-testid="admin-case-types">
      <p class="admin-subtitle">
        Each case type is a vocabulary, a decision catalog (outcomes, actions that become tasks, four eyes), the case's
        fields, an SLA and a notice. A new case copies the defaults; agents read them with <code>get_case_type</code>.
        <em>General</em> is built in and has no rules.
      </p>
      <CaseTypeEditor
        v-if="caseTypeDraft"
        :key="caseTypeDraft === 'new' ? 'new' : caseTypeDraft.slug"
        :case-type="caseTypeDraft === 'new' ? null : caseTypeDraft"
        :library="library"
        :authoring="authoring"
        :case-types="caseTypes.map((t) => ({ slug: t.slug, label: t.label }))"
        :contexts="typeContexts"
        :busy="caseTypeBusy"
        @save="saveCaseType"
        @cancel="caseTypeDraft = null"
      />
      <div v-else class="card">
        <div class="form-row">
          <button type="button" class="btn btn-primary btn-sm" data-testid="admin-case-type-new" @click="caseTypeDraft = 'new'">+ New case type</button>
        </div>
        <table class="admin-table" data-testid="admin-case-types-table">
          <thead><tr><th>Type</th><th>Slug</th><th>Outcomes</th><th>Actions</th><th>Fields</th><th>SLA (h)</th><th></th></tr></thead>
          <tbody>
            <tr v-for="t in caseTypes" :key="t.slug" :data-testid="`admin-case-type-${t.slug}`">
              <td><strong>{{ t.label }}</strong><div v-if="t.description" class="muted">{{ t.description }}</div></td>
              <td><code>{{ t.slug }}</code></td>
              <td>{{ t.outcomes.length || 'free text' }}</td>
              <td>{{ t.actions.length }}</td>
              <td>{{ t.fields.length }}</td>
              <td>{{ t.sla_hours.open || t.sla_hours.analysis ? `${t.sla_hours.open ?? '—'} + ${t.sla_hours.analysis ?? '—'}` : '—' }}</td>
              <td>
                <template v-if="!t.builtin">
                  <button type="button" class="btn btn-outline btn-sm" :data-testid="`admin-case-type-edit-${t.slug}`" @click="caseTypeDraft = t">Edit</button>
                  <button type="button" class="btn btn-outline btn-sm" :data-testid="`admin-case-type-delete-${t.slug}`" @click="deleteCaseType(t)">Delete</button>
                </template>
                <span v-else class="muted">built in</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- Groups & permissions -->
    <section v-else-if="tab === 'groups'" class="tab-panel" data-testid="admin-groups">
      <GroupsPanel />
      <PermissionsMatrix />
      <PermissionInspector />
    </section>

    <!-- Audit -->
    <section v-else-if="tab === 'audit'" class="tab-panel" data-testid="admin-audit">
      <div class="search-bar card audit-filters">
        <input v-model="auditUser" type="text" class="form-control" placeholder="Filter by user e-mail" data-testid="admin-audit-user" @keyup.enter="applyAuditFilters" />
        <select v-model="auditAction" class="form-control" data-testid="admin-audit-action" @change="applyAuditFilters">
          <option value="">All actions</option>
          <option v-for="a in admin.auditActions" :key="a" :value="a">{{ a }}</option>
        </select>
        <button type="button" class="btn btn-outline" @click="applyAuditFilters">Apply</button>
        <span class="muted">{{ admin.auditTotal }} entries</span>
      </div>
      <div v-if="admin.loading.audit && admin.audit.length === 0" class="loading"></div>
      <div v-else-if="admin.audit.length === 0" class="empty-state card"><h3>No audit entries</h3><p>Deletes, shares, transfers and publishes land here.</p></div>
      <div v-else class="card table-card">
        <table class="admin-table" data-testid="admin-audit-table">
          <thead><tr><th>When</th><th>User</th><th>Action</th><th>Details</th></tr></thead>
          <tbody>
            <tr v-for="e in admin.audit" :key="e.id">
              <td class="muted nowrap" :title="e.created_at || ''">{{ formatRelative(e.created_at) }}</td>
              <td><code>{{ e.user_email }}</code></td>
              <td><span class="badge badge-secondary">{{ e.action }}</span></td>
              <td>{{ describeAudit(e) }}</td>
            </tr>
          </tbody>
        </table>
        <div class="pager">
          <button type="button" class="btn btn-outline btn-sm" :disabled="auditPage <= 1" @click="goAuditPage(-1)">‹ Newer</button>
          <span class="muted">page {{ auditPage }} / {{ auditPages }}</span>
          <button type="button" class="btn btn-outline btn-sm" :disabled="auditPage >= auditPages" @click="goAuditPage(1)">Older ›</button>
        </div>
      </div>
    </section>

    <!-- Danger zone -->
    <section v-else-if="tab === 'danger' && devMode" class="tab-panel" data-testid="admin-danger">
      <div class="card danger-zone">
        <h2>Clear environment</h2>
        <p class="hint">
          Deletes every context, exploration, share, query template and user, plus the generated
          warehouse tables. The audit trail is kept. Dev mode only; irreversible.
        </p>
        <div class="form-group">
          <label for="admin-clear-confirm">Type <code>{{ CLEAR_CONFIRMATION }}</code> to enable the button</label>
          <input id="admin-clear-confirm" v-model="clearInput" type="text" class="form-control" data-testid="admin-clear-input" autocomplete="off" />
        </div>
        <button type="button" class="btn btn-danger" data-testid="admin-clear-env" :disabled="!canClear" @click="clearEnvironment">
          {{ clearBusy ? 'Clearing…' : 'Clear environment' }}
        </button>
      </div>
    </section>

    <TransferOwnershipModal
      :open="transferTarget !== null"
      :kind="transferTarget?.kind || 'context'"
      :title="transferTarget?.title || ''"
      :current-owner="transferTarget?.owner || ''"
      :busy="admin.loading.transfer"
      :suggestions="knownEmails"
      @close="transferTarget = null"
      @confirm="confirmTransfer"
    />
  </div>
</template>

<style scoped>
.admin-subtitle { color: var(--text-secondary); font-size: var(--text-sm, 0.875rem); }
.two-cols { display: grid; grid-template-columns: minmax(280px, 1fr) minmax(320px, 2fr); gap: var(--space-4, 16px); align-items: start; }
.form-row { display: flex; flex-wrap: wrap; gap: var(--space-2, 8px); align-items: end; margin: var(--space-2, 8px) 0; }
.form-row label { display: flex; flex-direction: column; gap: 2px; font-size: var(--text-sm, 0.875rem); }
.error { color: var(--color-error, #b91c1c); margin-bottom: var(--space-2, 8px); }
.dev-banner {
  background: #fef3c7; color: #78350f; border: 1px solid #fcd34d;
  border-radius: var(--radius-md, 6px); padding: var(--space-3, 12px) var(--space-4, 16px);
  margin-bottom: var(--space-4, 16px); font-size: var(--text-sm, 0.875rem);
}
.admin-tabs { display: flex; gap: var(--space-1, 4px); border-bottom: 1px solid var(--border-color, #e5e7eb); margin-bottom: var(--space-4, 16px); flex-wrap: wrap; }
.admin-tab {
  background: none; border: none; border-bottom: 2px solid transparent; padding: var(--space-2, 8px) var(--space-3, 12px);
  cursor: pointer; color: var(--text-secondary); font-weight: var(--font-medium, 500);
}
.admin-tab.active { color: var(--color-primary); border-bottom-color: var(--color-primary); }
.admin-tab.danger { color: var(--color-danger, #b91c1c); }
.cards-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: var(--space-4, 16px); }
.stat-card h3 { margin: 0 0 var(--space-3, 12px); font-size: var(--text-base, 1rem); }
.stat-card h4 { margin: var(--space-3, 12px) 0 var(--space-2, 8px); font-size: var(--text-sm, 0.875rem); color: var(--text-secondary); }
.stat-card dl { display: grid; grid-template-columns: max-content 1fr; gap: var(--space-2, 8px) var(--space-3, 12px); margin: 0; }
.stat-card dt { color: var(--text-secondary); font-size: var(--text-sm, 0.875rem); }
.stat-card dd { margin: 0; display: flex; gap: var(--space-2, 8px); align-items: center; flex-wrap: wrap; overflow-wrap: anywhere; }
.counts { display: grid; grid-template-columns: repeat(auto-fit, minmax(90px, 1fr)); gap: var(--space-3, 12px); }
.counts > div { display: flex; flex-direction: column; align-items: center; }
.count { font-size: 1.6rem; font-weight: var(--font-semibold, 600); color: var(--color-primary); }
.plain-list { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: var(--space-1, 4px); }
.flag-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: #d1d5db; margin-right: var(--space-2, 8px); }
.flag-dot.on { background: #16a34a; }
.health { font-weight: var(--font-medium, 500); }
.health[data-status='ok'] { color: #16a34a; }
.health[data-status='memory'] { color: var(--text-secondary); }
.health[data-status='error'], .health[data-status='timeout'], .health[data-status='misconfigured'] { color: var(--color-danger, #b91c1c); }
.muted { color: var(--text-secondary); font-size: var(--text-sm, 0.875rem); }
.hint { color: var(--text-secondary); font-size: var(--text-sm, 0.875rem); margin: var(--space-3, 12px) 0 0; }
.chip { display: inline-flex; align-items: center; gap: var(--space-1, 4px); background: var(--bg-tertiary, #f3f4f6); border-radius: 999px; padding: 2px 10px; margin-right: var(--space-1, 4px); font-size: var(--text-sm, 0.875rem); }
.chip-close { background: none; border: none; cursor: pointer; color: var(--text-secondary); font-size: 1rem; line-height: 1; }
.search-bar { display: flex; align-items: center; gap: var(--space-3, 12px); margin-bottom: var(--space-4, 16px); }
.search-bar .form-control { flex: 1; }
.audit-filters select { max-width: 240px; }
.table-card { overflow-x: auto; }
.admin-table { width: 100%; border-collapse: collapse; font-size: var(--text-sm, 0.875rem); }
.admin-table th, .admin-table td { text-align: left; padding: var(--space-2, 8px); border-bottom: 1px solid var(--border-color, #e5e7eb); vertical-align: top; }
.admin-table th { color: var(--text-secondary); font-weight: var(--font-medium, 500); }
.admin-table .value { overflow-wrap: anywhere; }
.nowrap { white-space: nowrap; }
.pager { display: flex; align-items: center; justify-content: center; gap: var(--space-3, 12px); padding-top: var(--space-3, 12px); }
.badge-warning { background: #fef3c7; color: #92400e; }
.section-heading { margin: var(--space-5, 20px) 0 var(--space-2, 8px); font-size: var(--text-base, 1rem); }
.danger-zone { border: 1px solid var(--color-danger, #b91c1c); }
.danger-zone h2 { color: var(--color-danger, #b91c1c); margin-top: 0; }
.header-flag {
  margin-left: 6px;
  font-size: 11px;
  opacity: 0.55;
}

.header-flag[data-present="true"] {
  opacity: 1;
}
.drafts {
  margin-bottom: 1rem;
  border-left: 3px solid var(--warning-color, #f59e0b);
}
.drafts h3 {
  margin: 0 0 0.25rem;
  font-size: 0.95rem;
}
.draft-body {
  max-height: 18rem;
  overflow: auto;
  font-size: 0.75rem;
  background: var(--bg-secondary, #f6f6f6);
  padding: 0.5rem;
  border-radius: 4px;
  white-space: pre-wrap;
}
</style>
