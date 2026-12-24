<script setup lang="ts">
/** What a context can ask beyond its graph: each source, what it answers and how it is doing. */
import { computed, ref } from 'vue';
import { Code2, Database, Globe, Radio } from 'lucide-vue-next';
import EnrichmentTablesTools from '@/components/EnrichmentTablesTools.vue';
import SourceEditor from '@/components/context/SourceEditor.vue';
import SourceState from '@/components/context/SourceState.vue';
import SourceTry from '@/components/context/SourceTry.vue';
import { confirmAction } from '@/composables/useConfirm';
import { resolveDatasourceType } from '@/composables/useDatasourceCapabilities';
import { usePermissions } from '@/composables/usePermissions';
import { useToast } from '@/composables/useToast';
import { useContextsStore } from '@/stores/contexts';
import type { ContextCatalog } from '@/types/contextSources';
import type { EnrichmentTable, GraphContext } from '@/types/graph';
import { actionsUsing, onlyAllowsTable, originText, whatItDoes } from '@/utils/contextSources';
import { configuredEnrichmentProviders, configuredEnrichmentSources, configuredTableProviders, removedTablesReadBy } from '@/utils/enrichmentSources';
import { getErrorMessage } from '@/utils/errorMessage';

const props = defineProps<{
  context: GraphContext;
  catalog: ContextCatalog | null;
  /** A source to open at once (from "worth your attention"). */
  open?: string | null;
}>();
const emit = defineEmits<{ changed: [GraphContext]; asked: [] }>();

const store = useContextsStore();
const toast = useToast();
const { canCreateContexts } = usePermissions();
/** Adding or changing takes both; whoever can only write may still remove. */
const canAdd = computed(() => props.context.has_write_access && canCreateContexts.value);
const entries = computed(() => props.context.enrichment_tables ?? []);
const sources = computed(() => entries.value.filter((t) => !onlyAllowsTable(t)).map((entry) => ({ entry, told: props.catalog?.sources.find((s) => s.name === entry.name) ?? null })));
const ICONS = { api: Globe, topic: Radio, database: Database, computed: Code2 };

const editing = ref<{ entry: EnrichmentTable | null; allowTable?: boolean } | null>(null);
const trying = ref<string | null>(null);
const asText = ref(false);
/** Come from "Ask an AI" while adding: its prompt opens at once. */
const askAi = ref(false);
const wanted = props.open ? entries.value.find((t) => t.name === props.open) : undefined;
if (wanted) {
  if (canAdd.value) editing.value = { entry: wanted };
  else trying.value = wanted.name;
}

function onSaved(context: GraphContext) {
  editing.value = null;
  emit('changed', context);
}

/** Every table of the graph, and every table an entry lets SQL read, once. */
const tables = computed(() => {
  const own = [
    { table: props.context.edge_table_name, why: 'the edges' },
    { table: props.context.node_table_name, why: 'the nodes' },
  ].filter((t): t is { table: string; why: string } => !!t.table);
  const seen = new Set(own.map((t) => t.table));
  const out: { table: string; why: string; entry?: EnrichmentTable }[] = [...own];
  for (const entry of entries.value) {
    if (!entry.table) continue;
    // An entry that only allows its table is always here: it is the one place to change it.
    if (onlyAllowsTable(entry)) out.push({ table: entry.table, why: entry.description || entry.label, entry });
    else if (!seen.has(entry.table)) out.push({ table: entry.table, why: `read by ${entry.label}` });
    seen.add(entry.table);
  }
  return out;
});
const closed = (table: string) => props.catalog?.tables.some((t) => t.table === table && !t.sql_queryable) ?? false;

async function remove(entry: EnrichmentTable) {
  const actions = actionsUsing(props.context, entry.name);
  const left = entries.value.filter((t) => t.name !== entry.name);
  const readers = entry.table && !left.some((t) => t.table === entry.table) ? left.filter((t) => t.query && removedTablesReadBy(t.query.sql, [entry.table!]).length) : [];
  if (readers.length) {
    toast.error(`${readers.map((t) => t.label).join(', ')} still reads ${entry.table}. Remove or change that first.`);
    return;
  }
  const ok = await confirmAction({
    title: `Remove “${entry.label}” from this context?`,
    message: [
      'People and agents can no longer ask it here.',
      actions.length ? `These right-click actions stop working: ${actions.join(', ')}.` : '',
      'Values it already saved in explorations stay.',
    ].filter(Boolean).join(' '),
    confirmLabel: 'Remove',
    danger: true,
  });
  if (!ok) return;
  try {
    emit('changed', await store.changeSources(props.context.id, (list) => list.filter((t) => t.name !== entry.name)));
    toast.success(`Removed ${entry.label}`);
  } catch (e) {
    toast.error(getErrorMessage(e, 'The source could not be removed'));
  }
}

async function importAll(imported: EnrichmentTable[]) {
  const names = new Set(imported.map((t) => t.name));
  emit('changed', await store.changeSources(props.context.id, (list) => [
    ...list.map((t) => imported.find((i) => i.name === t.name) ?? t),
    ...imported.filter((i) => names.has(i.name) && !list.some((t) => t.name === i.name)),
  ]));
}

const skill = computed(() => ({
  title: props.context.title,
  datasourceType: resolveDatasourceType(props.context),
  edgeTable: props.context.edge_table_name || null,
  nodeTable: props.context.node_table_name || null,
  edgeColumns: {
    edge_id: props.context.edge_structure.edge_id_col, src: props.context.edge_structure.src_col,
    dst: props.context.edge_structure.dst_col, relationship_type: props.context.edge_structure.relationship_type_col,
  },
  nodeColumns: { node_id: props.context.node_structure.node_id_col, node_type: props.context.node_structure.node_type_col },
  edgeProperties: (props.context.edge_properties ?? []).map((p) => p.name),
  nodeProperties: (props.context.node_properties ?? []).map((p) => p.name),
  nodeTypes: props.context.node_types ?? [],
  relationshipTypes: props.context.relationship_types ?? [],
  allowedSources: configuredEnrichmentSources(),
  providers: configuredEnrichmentProviders(),
  tableProviders: configuredTableProviders(),
}));
</script>

<template>
  <SourceEditor
    v-if="editing"
    :key="editing.entry?.name ?? 'new'"
    :context="context"
    :entry="editing.entry"
    :allow-table="editing.allowTable"
    @close="editing = null"
    @ask-ai="editing = null; asText = true; askAi = true"
    @saved="onSaved"
  />
  <div v-else class="cx-stack" data-testid="context-sources">
    <div class="cx-title">
      <p class="cx-muted lead">What this context can ask beyond its graph. People use a source from a right-click or in a case; agents find it by what it answers.</p>
      <div v-if="canAdd" class="cx-row end">
        <button type="button" class="btn btn-outline" :aria-expanded="asText" data-testid="sources-as-text" @click="asText = !asText; askAi = false">YAML or ask an AI</button>
        <button type="button" class="btn btn-primary" data-testid="source-add" @click="editing = { entry: null }">Add a source</button>
      </div>
    </div>
    <div v-if="asText" class="cx-card" data-testid="sources-text"><EnrichmentTablesTools :ask="askAi" :tables="entries" :skill="skill" :save="importAll" /></div>

    <section v-if="sources.length" class="cx-card list">
      <article v-for="{ entry, told } in sources" :key="entry.name" class="source" :data-testid="`source-${entry.name}`">
        <component :is="ICONS[told?.origin?.kind ?? 'computed']" class="icon" :size="20" aria-hidden="true" />
        <div class="what">
          <b>{{ entry.label }}</b>
          <p v-if="told?.description || entry.description" class="cx-muted">{{ entry.description || told?.description }}</p>
          <p v-else-if="told" class="missing">No description: an agent cannot tell when to ask it.</p>
          <p v-if="told?.origin" class="cx-muted from">{{ originText(told.origin) }}</p>
        </div>
        <div class="does"><b>{{ whatItDoes(entry) }}</b><p v-if="(entry.provider ?? entry.query)?.run === 'auto'" class="cx-muted">after every query</p></div>
        <div class="state"><SourceState v-if="told" :source="told" detail /></div>
        <div class="acts">
          <button type="button" class="btn btn-sm btn-outline" :aria-expanded="trying === entry.name" :aria-label="`Try ${entry.label}`" :data-testid="`source-try-${entry.name}`" @click="trying = trying === entry.name ? null : entry.name">Try it</button>
          <button v-if="canAdd" type="button" class="btn btn-sm btn-outline" :aria-label="`Edit ${entry.label}`" :data-testid="`source-edit-${entry.name}`" @click="editing = { entry }">Edit</button>
          <button v-if="context.has_write_access" type="button" class="btn btn-sm btn-outline" :aria-label="`Remove ${entry.label}`" :data-testid="`source-remove-${entry.name}`" @click="remove(entry)">Remove</button>
        </div>
        <SourceTry v-if="trying === entry.name" class="try" :context="context" :entry="entry" saved @asked="emit('asked')" />
      </article>
    </section>
    <section v-else class="cx-card empty" data-testid="sources-empty">
      <h2>Only the graph can be asked, for now</h2>
      <p class="cx-muted">A source brings in what lives outside these tables: an account’s activity from an API, the last events of a topic, a risk score.</p>
      <p v-if="!canAdd" class="cx-muted">Adding one needs write access to this context and the “Create graph contexts” permission.</p>
    </section>

    <section v-if="tables.length" class="cx-card" data-testid="context-tables">
      <div class="cx-title"><h2>Tables that SQL may read</h2>
        <button v-if="canAdd" type="button" class="btn btn-sm btn-outline end" data-testid="table-allow" @click="editing = { entry: null, allowTable: true }">Allow a table</button></div>
      <p class="cx-muted">Anyone who can read this context, and their agents, can query these. Every read by an agent is audited.</p>
      <table class="cx-table">
        <tbody>
          <tr v-for="t in tables" :key="`${t.table}:${t.entry?.name ?? ''}`">
            <td><code>{{ t.table }}</code></td>
            <td class="cx-muted">{{ t.why }}<span v-if="closed(t.table)" class="missing"> · no longer allowed by the administrator</span></td>
            <td class="right"><button v-if="t.entry && canAdd" type="button" class="cx-link edit" :aria-label="`Edit ${t.table}`" @click="editing = { entry: t.entry }">Edit</button><button v-if="t.entry && context.has_write_access" type="button" class="cx-link" :aria-label="`Remove ${t.table}`" @click="remove(t.entry)">Remove</button></td>
          </tr>
        </tbody>
      </table>
    </section>
  </div>
</template>

<style scoped>
.lead { flex: 1 1 320px; }
.list { padding-block: 4px; }
.source { display: grid; grid-template-columns: 24px minmax(0, 1fr) 170px 210px 180px; gap: 4px 14px; padding: 12px 0; border-top: 1px solid var(--color-border-subtle); }
.source:first-child { border-top: 0; }
.icon { margin-top: 1px; color: var(--color-agent); }
.does { font-size: 13px; }
.does b { font-weight: var(--font-semibold); }
.acts { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 6px; align-content: flex-start; }
.missing { margin: 0; color: var(--color-suggested-fg); font-size: 13px; }
.try { grid-column: 2 / -1; margin-top: 8px; box-shadow: none; background: var(--color-bg-subtle); }
.right { text-align: right; white-space: nowrap; }
.edit { margin-right: 12px; }
@media (max-width: 1100px) {
  .source { grid-template-columns: 24px minmax(0, 1fr) auto; }
  .does, .state { grid-column: 2; }
  .acts { grid-column: 3; grid-row: 1; }
  .try { grid-column: 1 / -1; }
}
@media (max-width: 640px) { .source { grid-template-columns: 24px minmax(0, 1fr); } .acts { grid-column: 2; grid-row: auto; justify-content: flex-start; } }
</style>
