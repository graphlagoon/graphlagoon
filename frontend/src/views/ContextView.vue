<script setup lang="ts">
/** A context's own page: what its data is, what can be asked of it, how it is set up. */
import '@/assets/context-pages.css';
import { computed, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import ContextAgents from '@/components/context/ContextAgents.vue';
import ContextSettingsModal, { type SettingsSection } from '@/components/context/ContextSettingsModal.vue';
import ContextShareModal from '@/components/context/ContextShareModal.vue';
import ContextSources from '@/components/context/ContextSources.vue';
import SourceState from '@/components/context/SourceState.vue';
import SchemaDriftBanner from '@/components/SchemaDriftBanner.vue';
import SchemaDriftModal from '@/components/SchemaDriftModal.vue';
import { capabilitiesFor, resolveDatasourceDescriptor, resolveDatasourceType } from '@/composables/useDatasourceCapabilities';
import { usePersistence } from '@/composables/usePersistence';
import { useSchemaDrift } from '@/composables/useSchemaDrift';
import { api } from '@/services/api';
import { useAuthStore } from '@/stores/auth';
import { useContextsStore } from '@/stores/contexts';
import type { ContextCatalog } from '@/types/contextSources';
import type { GraphContext } from '@/types/graph';
import { attention, onlyAllowsTable, whatItDoes } from '@/utils/contextSources';
import { getErrorMessage } from '@/utils/errorMessage';
import { plural } from '@/utils/format';
import { describeIdentityKey } from '@/utils/identityKeys';
import { storedDefaultLook } from '@/composables/useContextDefaultLook';

const props = defineProps<{ id: string }>();
const route = useRoute();
const router = useRouter();
const store = useContextsStore();
const auth = useAuthStore();
const { sharingEnabled, isSuperuser } = usePersistence();

const TABS = ['overview', 'sources', 'agents', 'settings'] as const;
type Tab = (typeof TABS)[number];
const LABELS: Record<Tab, string> = { overview: 'Overview', sources: 'Sources', agents: 'What agents see', settings: 'Settings' };
const tab = computed<Tab>(() => (TABS.includes(route.query.tab as Tab) ? (route.query.tab as Tab) : 'overview'));
const openSource = ref<string | null>(null);

function go(to: Tab, source: string | null = null) {
  openSource.value = source;
  void router.replace({ query: to === 'overview' ? {} : { tab: to } });
}

const context = ref<GraphContext | null>(null);
const catalog = ref<ContextCatalog | null>(null);
const error = ref('');
const catalogError = ref('');
const editing = ref<SettingsSection | null>(null);
const sharing = ref(false);

async function loadCatalog() {
  catalogError.value = '';
  try {
    catalog.value = await api.getContextCatalog(props.id);
  } catch (e) {
    catalogError.value = getErrorMessage(e, 'Could not read how the sources are doing');
  }
}

async function load() {
  error.value = '';
  context.value = null;
  catalog.value = null;
  try {
    context.value = await api.getGraphContext(props.id);
  } catch (e) {
    error.value = getErrorMessage(e, 'This context could not be opened');
    return;
  }
  void loadCatalog();
  // The other contexts: where a registered source is already used, and who this one is shared with.
  if (!store.contexts.length) void store.fetchContexts();
}
watch(() => props.id, load, { immediate: true });

function changed(next: GraphContext) {
  context.value = next;
  editing.value = null;
  void loadCatalog();
}

async function closeShare() {
  sharing.value = false;
  context.value = await api.getGraphContext(props.id);
}

const canManage = computed(() => context.value?.owner_email === auth.email || isSuperuser.value);
const sharedText = computed(() => {
  const n = context.value?.shared_with ?? [];
  return n.includes('*') ? 'Public' : n.length ? `Shared with ${n.length}` : 'Only you';
});
const sources = computed(() => (context.value?.enrichment_tables ?? []).filter((t) => !onlyAllowsTable(t)));
const told = (name: string) => catalog.value?.sources.find((s) => s.name === name);
const notes = computed(() => (context.value && catalog.value ? attention(context.value, catalog.value.sources) : []));
const capabilities = computed(() => capabilitiesFor(resolveDatasourceType(context.value ?? {} as GraphContext)));
const semantics = computed(() => {
  const s = context.value?.edge_semantics;
  return s?.amount_prop || s?.time_prop
    ? [s.amount_prop && `amount: ${s.amount_prop}${s.currency ? ` in ${s.currency}` : ''}${s.amount_unit === 'cents' ? ', in cents' : ''}`, s.time_prop && `time: ${s.time_prop}`].filter(Boolean).join(' · ')
    : '';
});
const behaviors = computed(() => Object.keys(context.value?.default_behaviors ?? {}).filter((k) => k !== 'look'));

const { state: driftState, check: checkDrift } = useSchemaDrift();
const reviewing = ref(false);
async function onDriftApplied() {
  reviewing.value = false;
  await load();
}
</script>

<template>
  <div class="cx-page" data-testid="context-page">
    <div v-if="error" class="cx-card" data-testid="context-error">
      <h2>This context could not be opened</h2>
      <p class="cx-muted">{{ error }}</p>
      <p><RouterLink :to="{ name: 'contexts' }" class="cx-link">Back to the contexts</RouterLink></p>
    </div>
    <div v-else-if="!context" class="loading"></div>
    <template v-else>
      <RouterLink :to="{ name: 'contexts' }" class="cx-link">← Contexts</RouterLink>
      <header class="cx-head">
        <h1 data-testid="context-title">{{ context.title }}</h1>
        <span v-if="context.owner_email === auth.email" class="cx-chip">{{ sharedText }}</span>
        <span v-else class="cx-chip">{{ context.has_write_access ? 'You can edit' : 'Read only' }} · {{ context.owner_email }}</span>
        <div class="end">
          <button v-if="sharingEnabled && canManage" type="button" class="btn btn-outline" data-testid="context-share" @click="sharing = true">Share</button>
          <RouterLink :to="`/graph/${context.id}`" class="btn btn-primary" data-testid="context-open-graph">Open graph</RouterLink>
        </div>
      </header>
      <nav class="cx-tabs" role="tablist">
        <button v-for="t in TABS" :key="t" type="button" role="tab" :aria-selected="tab === t" :data-testid="`context-tab-${t}`" @click="go(t)">{{ LABELS[t] }}{{ t === 'sources' && sources.length ? ` · ${sources.length}` : '' }}</button>
      </nav>

      <div v-if="tab === 'overview'" class="cx-cols wide" data-testid="context-overview">
        <div class="cx-stack">
          <section class="cx-card">
            <div class="cx-title"><h2>What this is</h2><button v-if="context.has_write_access" type="button" class="cx-link" data-testid="edit-about" @click="editing = 'about'">Edit</button></div>
            <p v-if="context.description" class="about" data-testid="context-description-text">{{ context.description }}</p>
            <p v-else class="cx-muted">No description yet.{{ context.has_write_access ? ' Say what the types and the relationships mean, and which way they point.' : '' }}</p>
            <div class="cx-row types">
              <span v-for="t in context.node_types" :key="t" class="cx-chip">{{ t }}</span>
              <span v-if="context.node_types?.length && context.relationship_types?.length" class="cx-muted">connected by</span>
              <span v-for="t in context.relationship_types" :key="t" class="cx-chip">{{ t }}</span>
            </div>
            <div v-if="context.tags?.length" class="cx-row"><span class="cx-muted">Tags</span><span v-for="t in context.tags" :key="t" class="cx-chip">{{ t }}</span></div>
          </section>
          <section class="cx-card">
            <h2>What you can ask it</h2>
            <table class="cx-table">
              <tbody>
                <tr><td><b>The graph</b></td><td class="cx-muted">{{ capabilities.supportsSql ? 'any question, in Cypher or SQL' : 'any question, in its query language' }}</td><td /></tr>
                <tr v-for="s in sources" :key="s.name">
                  <td><button type="button" class="cx-link" @click="go('sources', s.name)"><b>{{ s.label }}</b></button></td>
                  <td class="cx-muted">{{ whatItDoes(s) }}</td>
                  <td><SourceState v-if="told(s.name)" :source="told(s.name)!" /></td>
                </tr>
              </tbody>
            </table>
            <p v-if="!sources.length" class="cx-muted next">Data that lives outside these tables comes in as a source.
              <button v-if="context.has_write_access" type="button" class="cx-link" @click="go('sources')">See the sources</button></p>
          </section>
        </div>
        <section class="cx-card" data-testid="context-attention">
          <h2>Worth your attention{{ notes.length ? ` · ${notes.length}` : '' }}</h2>
          <p v-if="catalogError" class="cx-error">{{ catalogError }}</p>
          <p v-else-if="!notes.length" class="cx-muted">{{ catalog ? 'Nothing. Everything has a description and no source is failing.' : 'Checking…' }}</p>
          <ul v-else class="notes">
            <li v-for="n in notes" :key="n.title">
              <i class="mark" :class="n.tone" aria-hidden="true" />
              <div><b>{{ n.title }}</b><p class="cx-muted">{{ n.detail }}</p></div>
              <button v-if="n.source" type="button" class="btn btn-sm btn-outline" :aria-label="`Open: ${n.title}`" @click="go('sources', n.source)">Open</button>
              <button v-else-if="context.has_write_access" type="button" class="btn btn-sm btn-outline" @click="editing = 'about'">Write</button>
            </li>
          </ul>
        </section>
      </div>

      <template v-else-if="tab === 'sources'">
        <p v-if="catalogError" class="cx-error">{{ catalogError }}</p>
        <ContextSources :key="openSource ?? ''" :context="context" :catalog="catalog" :open="openSource" @changed="changed" @asked="loadCatalog" />
      </template>

      <ContextAgents v-else-if="tab === 'agents'" :context="context" @sources="go('sources')" />

      <div v-else class="cx-cols" data-testid="context-settings">
        <section class="cx-card">
          <div class="cx-title"><h2>How the tables are read</h2><button v-if="context.has_write_access" type="button" class="cx-link" data-testid="edit-graph" @click="editing = 'graph'">Edit</button></div>
          <template v-if="context.edge_table_name">
            <table class="cx-table">
              <tbody>
                <tr><td class="cx-muted">Edges</td><td><code>{{ context.edge_table_name }}</code></td></tr>
                <tr><td class="cx-muted">An edge goes from</td><td>{{ context.edge_structure.src_col }}</td></tr>
                <tr><td class="cx-muted">to</td><td>{{ context.edge_structure.dst_col }}</td></tr>
                <tr><td class="cx-muted">Edge type</td><td>{{ context.edge_structure.relationship_type_col || 'none' }}</td></tr>
                <tr><td class="cx-muted">Nodes</td><td><code v-if="context.node_table_name">{{ context.node_table_name }}</code><template v-else>taken from the edges</template></td></tr>
                <tr v-if="context.node_table_name"><td class="cx-muted">Node id, node type</td><td>{{ context.node_structure.node_id_col }}, {{ context.node_structure.node_type_col || 'none' }}</td></tr>
                <tr><td class="cx-muted">Properties</td><td>{{ plural(context.node_properties?.length ?? 0, 'node property', 'node properties') }}, {{ plural(context.edge_properties?.length ?? 0, 'edge property', 'edge properties') }}</td></tr>
              </tbody>
            </table>
            <p v-if="capabilities.supportsDrift" class="cx-row next">
              <button type="button" class="btn btn-sm btn-outline" data-testid="check-schema-btn" :disabled="driftState(context.id).loading" @click="checkDrift(context.id)">{{ driftState(context.id).loading ? 'Checking…' : 'Check schema' }}</button>
              <span class="cx-muted">Compares the columns kept here with the tables now.</span>
            </p>
            <SchemaDriftBanner v-if="driftState(context.id).drift" :status="driftState(context.id).drift!.status" :counts="driftState(context.id).drift!.counts" @review="reviewing = true" />
          </template>
          <p v-else class="cx-muted">{{ resolveDatasourceDescriptor(context).copy.label }} reads its own structure: there are no tables to map.</p>
        </section>
        <div class="cx-stack">
          <section class="cx-card">
            <div class="cx-title"><h2>For cases</h2><button v-if="context.has_write_access" type="button" class="cx-link" data-testid="edit-cases" @click="editing = 'cases'">Edit</button></div>
            <h3>The same person or thing in other contexts</h3>
            <p v-if="context.identity_keys?.length" class="cx-row"><span v-for="(k, i) in context.identity_keys" :key="i" class="cx-chip">{{ describeIdentityKey(k) }}</span></p>
            <p v-else class="cx-muted">Not set: a case will not join a node here with the same one in another context.</p>
            <h3>Amount and time</h3>
            <p class="cx-muted">{{ semantics || 'Not set: a case cannot sum or follow the money along these edges.' }}</p>
          </section>
          <section class="cx-card">
            <div class="cx-title"><h2>How it opens</h2><button v-if="context.has_write_access" type="button" class="cx-link" data-testid="edit-look" @click="editing = 'look'">Edit</button></div>
            <p class="cx-muted">{{ storedDefaultLook(context) ? 'With its own look (colors, icons, labels, layout).' : 'With the standard look.' }} {{ behaviors.length ? `Behaviors set: ${behaviors.join(', ')}.` : '' }}</p>
          </section>
        </div>
      </div>

      <ContextSettingsModal v-if="editing" open :context="context" :section="editing" @close="editing = null" @saved="changed" />
      <ContextShareModal v-if="sharing" :context="context" @close="closeShare" />
      <SchemaDriftModal v-if="reviewing" open :context-id="context.id" :has-write-access="context.has_write_access" @close="reviewing = false" @applied="onDriftApplied" />
    </template>
  </div>
</template>

<style scoped>
.about { margin: 0 0 10px; white-space: pre-wrap; overflow-wrap: anywhere; }
.types { margin-bottom: 8px; }
.next { margin-top: 10px; }
.notes { margin: 0; padding: 0; list-style: none; }
.notes li { display: grid; grid-template-columns: 10px minmax(0, 1fr) auto; gap: 10px; align-items: start; padding: 10px 0; border-top: 1px solid var(--color-border-subtle); font-size: 13px; }
.notes li:first-child { border-top: 0; }
.mark { width: 8px; height: 8px; margin-top: 5px; border-radius: 50%; background: var(--color-text-subtle); }
.mark.warn { background: var(--color-suggested-fg); }
.mark.bad { background: #b91c1c; }
h3 { margin: 12px 0 4px; font-size: 13px; }
</style>
