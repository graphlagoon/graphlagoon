<script setup lang="ts">
/**
 * Create a context: which tables, a look at the graph they make, a name. Everything else
 * (sources, cases, look) is set later on the context's own page.
 */
import '@/assets/context-pages.css';
import { computed, onMounted, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { ArrowRight, Check, Clock } from 'lucide-vue-next';
import WarehouseTablePicker from '@/components/WarehouseTablePicker.vue';
import { useDatasourceDescriptors, type DatasourceDescriptor } from '@/composables/useDatasourceCapabilities';
import { usePermissions } from '@/composables/usePermissions';
import { usePersistence } from '@/composables/usePersistence';
import { api } from '@/services/api';
import { useContextsStore } from '@/stores/contexts';
import type { GraphPreview, PreviewColumns } from '@/types/contextSources';
import type { ColumnInfo, CreateGraphContextRequest } from '@/types/graph';
import { parseTableName } from '@/utils/contextForm';
import { getErrorMessage } from '@/utils/errorMessage';

const route = useRoute();
const router = useRouter();
const store = useContextsStore();
const { canCreateContexts } = usePermissions();
const { devMode } = usePersistence();

const datasources = useDatasourceDescriptors();
const datasource = ref<DatasourceDescriptor>(datasources.value[0]);
const hasTables = computed(() => datasource.value.capabilities.supportsCatalog);

const edgeTable = ref('');
const nodeTable = ref('');
const nodeless = ref(false);
const title = ref('');
const description = ref('');

const tables = computed(() => {
  const d = store.datasets;
  return [...new Set([...(d.tables ?? []), ...d.edge_tables, ...d.node_tables])].sort();
});
const loadingTables = ref(false);

onMounted(async () => {
  if (!canCreateContexts.value) return;
  loadingTables.value = true;
  await store.fetchDatasets();
  loadingTables.value = false;
  const known = (q: unknown) => (typeof q === 'string' ? q : '');
  edgeTable.value = known(route.query.edge_table);
  nodeTable.value = known(route.query.node_table);
  // A warehouse with no table that reads like nodes is a triple store.
  if (!nodeTable.value && tables.value.length && !store.datasets.node_tables.length) nodeless.value = true;
});
watch(nodeless, (on) => { if (on) nodeTable.value = ''; });

// -- the graph those tables make -----------------------------------------------------------
/** Only what the person chose: the rest is guessed again each time. */
const chosen = ref<PreviewColumns>({});
const preview = ref<GraphPreview | null>(null);
const looking = ref(false);
const previewError = ref('');
const sameTable = computed(() => !!edgeTable.value && edgeTable.value === nodeTable.value);
const tablesReady = computed(() => !!edgeTable.value && (nodeless.value || !!nodeTable.value) && !sameTable.value);
let turn = 0;

async function look() {
  const mine = ++turn;
  previewError.value = '';
  if (!hasTables.value || !tablesReady.value) {
    preview.value = null;
    looking.value = false;
    return;
  }
  looking.value = true;
  try {
    const seen = await api.previewGraph(edgeTable.value, nodeless.value ? null : nodeTable.value, chosen.value);
    if (mine === turn) preview.value = seen;
  } catch (e) {
    if (mine !== turn) return;
    preview.value = null;
    // The warehouse's own text can run to a page of plan: its first line says it.
    previewError.value = getErrorMessage(e, 'The tables could not be read').split('\n')[0].slice(0, 300);
  } finally {
    if (mine === turn) looking.value = false;
  }
}
watch([edgeTable, nodeTable, nodeless, datasource], () => { chosen.value = {}; void look(); });

type Field = keyof PreviewColumns;
const FIELDS: { field: Field; label: string; optional?: true; of: 'edge' | 'node' }[] = [
  { field: 'src_col', label: 'An edge goes from', of: 'edge' },
  { field: 'dst_col', label: 'to', of: 'edge' },
  { field: 'relationship_type_col', label: 'Edge type', optional: true, of: 'edge' },
  { field: 'edge_id_col', label: 'Edge id', optional: true, of: 'edge' },
  { field: 'node_id_col', label: 'Node id', of: 'node' },
  { field: 'node_type_col', label: 'Node type', optional: true, of: 'node' },
];
const fields = computed(() => FIELDS.filter((f) => f.of === 'edge' || !nodeless.value));
const columnsOf = (of: 'edge' | 'node') => (of === 'edge' ? preview.value?.edge_columns : preview.value?.node_columns) ?? [];
function value(field: Field): string {
  const p = preview.value;
  return (p ? { ...p.edge_structure, ...(p.node_structure ?? {}) }[field as 'src_col'] : '') ?? '';
}
function choose(field: Field, column: string) {
  chosen.value = { ...chosen.value, [field]: column };
  void look();
}
function swap() {
  chosen.value = { ...chosen.value, src_col: value('dst_col'), dst_col: value('src_col') };
  void look();
}

interface Note { tone: 'good' | 'warn' | 'plain'; text: string; use?: { field: Field; column: string } }
function note(field: Field): Note | null {
  const p = preview.value;
  if (!p) return null;
  if (field === 'src_col' || field === 'dst_col') {
    const share = p.match[value(field)];
    if (share === undefined) return null;
    const percent = share > 0 && share < 0.01 ? 'less than 1' : String(Math.floor(share * 100));
    const better = p.suggestions.find((s) => s.field === field);
    return share >= 0.9
      ? { tone: 'good', text: `${percent}% are nodes` }
      : { tone: 'warn', text: share ? `only ${percent}% are nodes` : 'none are nodes', ...(better ? { use: { field, column: better.column } } : {}) };
  }
  if (field === 'node_id_col' && p.node_id_unique !== null) return p.node_id_unique ? { tone: 'good', text: 'no repeats' } : { tone: 'warn', text: 'repeats: one node per row is expected' };
  if (field === 'node_type_col' && value(field)) return { tone: 'plain', text: p.node_types.slice(0, 4).join(', ') };
  if (field === 'relationship_type_col' && value(field)) return { tone: 'plain', text: p.relationship_types.slice(0, 4).join(', ') };
  return null;
}
const mapped = computed(() => !!preview.value && !!value('src_col') && !!value('dst_col') && (nodeless.value || !!value('node_id_col')));

// -- creating ------------------------------------------------------------------------------
const step = ref('');
const createError = ref('');
const blocked = computed(() => {
  if (hasTables.value) {
    if (sameTable.value) return 'One table cannot be both the edges and the nodes';
    if (!tablesReady.value) return 'Choose the tables first';
    if (looking.value) return 'Reading the tables…';
    if (!mapped.value) return 'Say which columns are the two ends of an edge';
  }
  return title.value.trim() ? '' : 'Give it a name';
});

async function columns(table: string): Promise<ColumnInfo[]> {
  const parsed = parseTableName(table);
  return parsed ? (await api.getTableSchema(parsed.table, parsed.database, parsed.catalog)).columns : [];
}

/** The types of the whole table, not only of the sample; the sample's when that fails. */
async function types(edge_structure: Record<string, string>, node_structure: Record<string, string>) {
  const known = { node_types: preview.value?.node_types ?? [], relationship_types: preview.value?.relationship_types ?? [] };
  const canDiscover = datasource.value.type !== 'rest' || datasource.value.restOps?.schemaDiscovery === true;
  if (!canDiscover) return known;
  try {
    return await api.discoverSchema(hasTables.value
      ? {
          datasource_type: datasource.value.type, edge_table: edgeTable.value,
          ...(nodeless.value ? {} : { node_table: nodeTable.value }),
          columns: { ...edge_structure, ...node_structure } as never,
        }
      : { datasource_type: datasource.value.type, ...(datasource.value.name ? { datasource_name: datasource.value.name } : {}) });
  } catch {
    return known;
  }
}

async function create() {
  if (blocked.value || step.value) return;
  createError.value = '';
  try {
    const request: CreateGraphContextRequest = {
      title: title.value.trim(),
      description: description.value.trim() || undefined,
      datasource_type: datasource.value.type,
      ...(datasource.value.name ? { datasource_name: datasource.value.name } : {}),
    };
    const edge_structure = {
      edge_id_col: value('edge_id_col'), src_col: value('src_col'), dst_col: value('dst_col'),
      relationship_type_col: value('relationship_type_col'),
    };
    // With no node table the server derives one, always with these two columns.
    const node_structure = nodeless.value || !hasTables.value
      ? { node_id_col: 'node_id', node_type_col: 'node_type' }
      : { node_id_col: value('node_id_col'), node_type_col: value('node_type_col') };
    step.value = 'Reading the types…';
    const found = await types(edge_structure, node_structure);
    if (found.relationship_types.length) request.relationship_types = found.relationship_types;
    if (found.node_types.length && !(hasTables.value && nodeless.value)) request.node_types = found.node_types;
    if (hasTables.value) {
      const rest = (cols: ColumnInfo[], used: string[]) => cols.filter((c) => !used.includes(c.name)).map((c) => ({ name: c.name, data_type: c.data_type }));
      const [edges, nodes] = await Promise.all([columns(edgeTable.value), nodeless.value ? [] : columns(nodeTable.value)]);
      Object.assign(request, {
        edge_table_name: edgeTable.value,
        ...(nodeless.value ? {} : { node_table_name: nodeTable.value, node_properties: rest(nodes, Object.values(node_structure)) }),
        edge_structure, node_structure,
        edge_properties: rest(edges, Object.values(edge_structure)),
      });
    }
    step.value = 'Creating…';
    const saved = await store.createContext(request);
    await router.push({ name: 'context', params: { id: saved.id } });
  } catch (e) {
    createError.value = getErrorMessage(e, 'The context could not be created');
  } finally {
    step.value = '';
  }
}
</script>

<template>
  <div class="cx-page" data-testid="context-new">
    <RouterLink :to="{ name: 'contexts' }" class="cx-link">← Contexts</RouterLink>
    <header class="cx-head"><h1>New context</h1><p class="cx-muted">Sources, sharing and looks are set later, on the context’s page.</p></header>

    <section v-if="!canCreateContexts" class="cx-card" data-testid="context-new-denied">
      <h2>You cannot create contexts</h2>
      <p class="cx-muted">It needs the “Create graph contexts” permission. Ask an administrator.</p>
    </section>
    <form v-else @submit.prevent="create">
      <div v-if="datasources.length > 1" class="cx-card sources" role="radiogroup" aria-label="Where is the graph?" data-testid="datasource-picker">
        <h2>Where is the graph?</h2>
        <button
          v-for="d in datasources"
          :key="d.id"
          type="button"
          class="where"
          role="radio"
          :aria-checked="datasource.id === d.id"
          :class="{ on: datasource.id === d.id }"
          :data-testid="`datasource-option-${d.id}`"
          @click="datasource = d"
        >
          <b>{{ d.copy.label }} <small>{{ d.copy.kind }}</small></b>
          <span>{{ d.copy.description }}</span>
          <span class="cx-muted">{{ d.copy.caveat }}</span>
        </button>
      </div>

      <div class="cx-cols" :class="{ single: !hasTables }">
        <section v-if="hasTables" class="cx-card">
          <h2>1 · Which tables hold the graph?</h2>
          <div v-if="loadingTables" class="loading"></div>
          <WarehouseTablePicker
            v-else
            :tables="tables"
            :empty-hint="devMode ? 'The warehouse has no tables yet: generate a sample graph from the DEV page.' : 'No tables in the catalogs and schemas this app is pointed at (GRAPH_LAGOON_CATALOG_SCHEMAS).'"
            :edge-tables="store.datasets.edge_tables"
            :node-tables="store.datasets.node_tables"
            :edge-value="edgeTable"
            :node-value="nodeTable"
            :node-disabled="nodeless"
            @update:edge-value="edgeTable = $event"
            @update:node-value="nodeTable = $event"
          />
          <label class="check"><input v-model="nodeless" type="checkbox" data-testid="no-node-table-checkbox" /> There is no node table: take the nodes from the edges</label>
          <p v-if="sameTable" class="cx-error">One table cannot be both. If its rows are edges, tick the box above.</p>
          <p v-if="previewError" class="cx-error" role="alert" data-testid="preview-error">{{ previewError }}</p>

          <template v-if="preview">
            <h2 class="second">2 · How the columns were read</h2>
            <table class="cx-table" data-testid="preview-columns">
              <tbody>
                <tr v-for="f in fields" :key="f.field">
                  <td><label :for="`col-${f.field}`">{{ f.label }}</label></td>
                  <td>
                    <select :id="`col-${f.field}`" class="form-control" :value="value(f.field)" :disabled="looking" :data-testid="`col-${f.field}`" @change="choose(f.field, ($event.target as HTMLSelectElement).value)">
                      <option value="" :disabled="!f.optional">{{ f.optional ? 'None' : 'Choose…' }}</option>
                      <option v-for="c in columnsOf(f.of)" :key="c" :value="c">{{ c }}</option>
                    </select>
                  </td>
                  <td v-if="note(f.field)" class="note" :class="note(f.field)!.tone" :data-testid="`note-${f.field}`">
                    <component :is="note(f.field)!.tone === 'good' ? Check : Clock" v-if="note(f.field)!.tone !== 'plain'" :size="12" aria-hidden="true" />
                    {{ note(f.field)!.text }}
                    <button v-if="note(f.field)!.use" type="button" class="cx-link" :data-testid="`use-${f.field}`" @click="choose(f.field, note(f.field)!.use!.column)">Use {{ note(f.field)!.use!.column }}</button>
                  </td>
                  <td v-else />
                </tr>
              </tbody>
            </table>
            <p class="cx-muted">Read from the first {{ preview.sampled.edges }} edges{{ nodeless ? '' : ` and ${preview.sampled.nodes} nodes` }}, not the whole table.</p>
          </template>
        </section>

        <section class="cx-card">
          <template v-if="hasTables">
            <div class="cx-title"><h2>3 · Is this your graph?</h2><button v-if="preview?.edges.length" type="button" class="cx-link end" :disabled="looking" data-testid="preview-swap" @click="swap">Swap the direction</button></div>
            <div aria-live="polite" :aria-busy="looking">
              <p v-if="!tablesReady" class="cx-muted">Choose the tables to see a few of its edges here.</p>
              <p v-else-if="looking && !preview" class="cx-muted">Reading a few edges…</p>
              <p v-else-if="preview && !preview.sampled.edges" class="cx-note">The edge table is empty. You can create the context all the same.</p>
              <p v-else-if="preview && !preview.edges.length" class="cx-muted">Say which columns hold the two ends of an edge.</p>
              <ul v-else-if="preview" class="edges" :class="{ stale: looking }" data-testid="preview-edges">
                <li v-for="(e, i) in preview.edges" :key="i">
                  <span class="end-of" :title="e.src.id"><b>{{ e.src.name }}</b><small>{{ e.src.found || nodeless ? e.src.type : 'not a node' }}</small></span>
                  <span class="type"><small v-if="e.type">{{ e.type }}</small><ArrowRight :size="16" aria-label="to" /></span>
                  <span class="end-of" :title="e.dst.id"><b>{{ e.dst.name }}</b><small>{{ e.dst.found || nodeless ? e.dst.type : 'not a node' }}</small></span>
                </li>
              </ul>
            </div>
          </template>
          <h2 v-else>What it is</h2>
          <div class="form-group named">
            <label for="context-name">Name</label>
            <input id="context-name" v-model="title" class="form-control" maxlength="255" placeholder="Payments 2026" data-testid="context-name" />
          </div>
          <div class="form-group">
            <label for="context-what">What is this data?</label>
            <textarea id="context-what" v-model="description" class="form-control" rows="4" placeholder="Transfers between people, companies and banks since January. An edge goes from who pays to who receives." data-testid="context-description"></textarea>
            <p class="cx-muted">People see it in the list. AI agents read it to decide whether this data answers their question.</p>
          </div>
          <p v-if="createError" class="cx-error" role="alert" data-testid="create-error">{{ createError }}</p>
          <footer class="cx-row">
            <span class="cx-muted" data-testid="create-blocked">{{ step || blocked || 'Only you see it until you share it.' }}</span>
            <RouterLink :to="{ name: 'contexts' }" class="btn btn-outline">Cancel</RouterLink>
            <button type="submit" class="btn btn-primary" :disabled="!!blocked || !!step" data-testid="create-context-submit">Create context</button>
          </footer>
        </section>
      </div>
    </form>
  </div>
</template>

<style scoped>
.sources { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 10px; margin-bottom: var(--space-4); }
.sources h2 { grid-column: 1 / -1; margin: 0; }
.where { display: flex; flex-direction: column; gap: 4px; padding: 10px 12px; border: 1px solid var(--color-border); border-radius: var(--radius-lg); background: none; color: inherit; font: inherit; font-size: 13px; text-align: left; cursor: pointer; }
.where.on { border-color: var(--color-primary); box-shadow: inset 0 0 0 1px var(--color-primary); }
.where:focus-visible { outline: none; box-shadow: var(--focus-ring); }
.where small { color: var(--color-text-muted); font-weight: var(--font-normal); }
.single { grid-template-columns: minmax(0, 720px); }
.check { display: flex; align-items: center; gap: 6px; margin-top: 10px; font-size: 13px; }
.second { margin-top: 18px; }
.cx-table label { font-size: 13px; }
.cx-table td { vertical-align: middle; }
.note { font-size: 12px; color: var(--color-text-muted); }
.note.good { color: var(--color-success-text); }
.note.warn { color: var(--color-suggested-fg); }
.note svg { vertical-align: -2px; }
.edges { margin: 0 0 4px; padding: 0; list-style: none; }
.edges.stale { opacity: 0.5; }
.edges li { display: grid; grid-template-columns: minmax(0, 1fr) 110px minmax(0, 1fr); gap: 12px; align-items: center; padding: 8px 0; border-bottom: 1px solid var(--color-border-subtle); font-size: 13px; }
.end-of { display: flex; flex-direction: column; min-width: 0; }
.end-of b { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.end-of small { color: var(--color-text-muted); }
.type { display: flex; flex-direction: column; align-items: center; min-width: 0; color: var(--color-text-muted); }
.type small { max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.named { margin-top: 16px; }
footer .cx-muted { flex: 1 1 160px; }
textarea { resize: vertical; font-family: inherit; }
</style>
