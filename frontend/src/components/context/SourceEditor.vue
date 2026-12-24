<script setup lang="ts">
/** Add a source (choose it by what it answers, then set it up) or change one, with a try beside it. */
import { computed, ref } from 'vue';
import { Bot, Code2, Database, Globe, Radio, Table2 } from 'lucide-vue-next';
import SourceFields from '@/components/context/SourceFields.vue';
import SourceTry from '@/components/context/SourceTry.vue';
import { useContextsStore } from '@/stores/contexts';
import { useToast } from '@/composables/useToast';
import type { EnrichmentProviderInfo, EnrichmentTable, GraphContext, TableProviderInfo } from '@/types/graph';
import { fuzzyMatch } from '@/utils/contextForm';
import { freeName, originText, requestForDeveloper, whatItDoes } from '@/utils/contextSources';
import { configuredEnrichmentProviders, configuredTableProviders, removedTablesReadBy } from '@/utils/enrichmentSources';
import { emptyRow, enrichmentFromRow, rowForProvider, rowFromEnrichment, rowProblem, type EnrichmentRow } from '@/utils/enrichmentRow';
import { getErrorMessage } from '@/utils/errorMessage';
import { plural } from '@/utils/format';

const props = defineProps<{
  context: GraphContext;
  /** The entry to change; null adds one. */
  entry: EnrichmentTable | null;
  /** Adding: straight to a table SQL may read. */
  allowTable?: boolean;
}>();
const emit = defineEmits<{ close: []; saved: [GraphContext]; 'ask-ai': [] }>();

const store = useContextsStore();
const toast = useToast();
const row = ref<EnrichmentRow | null>(props.entry ? rowFromEnrichment(props.entry) : props.allowTable ? emptyRow() : null);
const saving = ref(false);
const error = ref('');

// -- choosing ---------------------------------------------------------------------------
const q = ref('');
const kind = ref<'all' | 'table' | 'enrichment'>('all');
const asking = ref(false);
const ICONS = { api: Globe, topic: Radio, database: Database, computed: Code2 };

type Choice = { kind: 'table' | 'enrichment'; info: TableProviderInfo | EnrichmentProviderInfo; usedIn: number };
const usedIn = (field: 'table_provider' | 'provider', name: string) =>
  store.contexts.filter((c) => c.enrichment_tables?.some((t) => t[field]?.name === name)).length;
const choices = computed<Choice[]>(() => [
  ...configuredTableProviders().map((info) => ({ kind: 'table' as const, info, usedIn: usedIn('table_provider', info.name) })),
  ...configuredEnrichmentProviders().map((info) => ({ kind: 'enrichment' as const, info, usedIn: usedIn('provider', info.name) })),
]);
const shown = computed(() =>
  choices.value.filter((c) =>
    (kind.value === 'all' || c.kind === kind.value) &&
    fuzzyMatch([c.info.label, c.info.name, c.info.description, c.info.origin?.label, ...(c.info.columns ?? [])].join(' '), q.value)),
);
const request = computed(() => requestForDeveloper(q.value, props.context));

function write(part: 'query' | 'lookup') {
  row.value = emptyRow();
  if (part === 'query') row.value.query_sql = 'SELECT n.node_id, t.value\nFROM graph_nodes n\nJOIN catalog.schema.table t ON t.id = n.node_id';
  if (part === 'query') row.value.query_target = 'nodes';
  else { row.value.key_column = 'id'; row.value.match_node_types = props.context.node_types?.[0] ?? ''; }
}

async function copyRequest() {
  try {
    await navigator.clipboard.writeText(request.value);
    toast.success('Copied');
  } catch {
    toast.error('Could not copy: select the text instead');
  }
}

// -- setting it up ----------------------------------------------------------------------
const others = computed(() => (props.context.enrichment_tables ?? []).filter((t) => t.name !== props.entry?.name));
const problem = computed(() => (row.value ? rowProblem(row.value) : ''));
const built = computed<EnrichmentTable | null>(() => {
  if (!row.value) return null;
  const entry = enrichmentFromRow(row.value);
  return props.entry ? { ...entry, name: props.entry.name } : { ...entry, name: freeName(entry.name, others.value.map((t) => t.name)) };
});
const canTry = computed(() => !!built.value && !!(built.value.table_provider || built.value.provider || built.value.key_column || built.value.query));
const unchanged = computed(() => !!props.entry && JSON.stringify(built.value) === JSON.stringify(enrichmentFromRow(rowFromEnrichment(props.entry))));
/** Changing the table of an entry takes its authorization away from the queries that join it. */
const orphans = computed(() => {
  const old = props.entry?.table;
  if (!old || !built.value || built.value.table === old || others.value.some((t) => t.table === old)) return [];
  return others.value.filter((t) => t.query && removedTablesReadBy(t.query.sql, [old]).length).map((t) => t.label);
});

async function save() {
  if (!built.value || problem.value || saving.value) return;
  saving.value = true;
  error.value = '';
  try {
    const saved = await store.changeSources(props.context.id, (list) => {
      if (props.entry) {
        const now = list.find((t) => t.name === props.entry!.name);
        if (!now) throw new Error('Someone removed this source while you were editing it. Reload the page.');
        if (JSON.stringify(now) !== JSON.stringify(props.entry)) throw new Error('Someone changed this source while you were editing it. Reload the page to see their version.');
        return list.map((t) => (t === now ? built.value! : t));
      }
      return [...list, { ...built.value!, name: freeName(built.value!.name, list.map((t) => t.name)) }];
    });
    toast.success(props.entry ? `Saved ${built.value.label}` : `Added ${built.value.label}`);
    emit('saved', saved);
  } catch (e) {
    error.value = getErrorMessage(e, 'The source could not be saved');
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <section v-if="!row" class="cx-card" data-testid="source-choose">
    <div class="cx-title"><h2>Add a source</h2><span class="cx-muted end">Step 1 of 2</span></div>
    <label for="source-question" class="ask">What do you want to know about a node or an edge?</label>
    <div class="cx-row search">
      <input id="source-question" v-model="q" type="search" class="form-control" placeholder="declined payments, monthly totals, risk…" data-testid="source-question" />
      <div class="cx-row" role="group" aria-label="What it does">
        <button v-for="[k, t] in ([['all', 'All'], ['table', 'Answers with a table'], ['enrichment', 'Adds values']] as const)" :key="k" type="button" class="btn btn-sm" :class="kind === k ? 'btn-primary' : 'btn-outline'" :aria-pressed="kind === k" @click="kind = k">{{ t }}</button>
      </div>
    </div>

    <h3>Ready on this server <span v-if="choices.length" class="cx-muted">{{ shown.length }} of {{ choices.length }}</span></h3>
    <p v-if="!choices.length" class="cx-muted" data-testid="source-none-registered">No API, topic or database is ready on this server yet. A developer registers them.</p>
    <p v-else-if="!shown.length" class="cx-muted">Nothing here answers that.</p>
    <div class="picks">
      <button v-for="c in shown" :key="`${c.kind}:${c.info.name}`" type="button" class="pick" :data-testid="`source-pick-${c.info.name}`" @click="row = rowForProvider(c.info, c.kind)">
        <b><component :is="ICONS[c.info.origin?.kind ?? 'computed']" :size="15" aria-hidden="true" /> {{ c.info.label }}</b>
        <span>{{ c.info.description || 'Its developer did not say what it answers.' }}</span>
        <span class="cx-muted">{{ [c.kind === 'table' ? 'Answers with a table' : 'Adds values', originText(c.info.origin), c.info.columns?.length ? `returns ${c.info.columns.join(', ')}` : '', c.usedIn ? `used in ${plural(c.usedIn, 'context')} you see` : ''].filter(Boolean).join(' · ') }}</span>
      </button>
    </div>

    <h3>Or write one over a table</h3>
    <div class="picks">
      <button type="button" class="pick" data-testid="source-write-query" @click="write('query')"><b><Table2 :size="15" aria-hidden="true" /> A query</b><span>Adds values to the nodes or the edges with your SQL.</span></button>
      <button type="button" class="pick" data-testid="source-write-lookup" @click="write('lookup')"><b><Table2 :size="15" aria-hidden="true" /> A lookup by key</b><span>Finds the rows of a table that belong to a node.</span></button>
      <button type="button" class="pick" data-testid="source-ask-ai" @click="emit('ask-ai')"><b><Bot :size="15" aria-hidden="true" /> Ask an AI to write it</b><span>Copy a prompt that knows this context, then paste the YAML it answers.</span></button>
    </div>

    <p class="cx-row more"><span class="cx-muted">Need another API or a Kafka topic? A developer registers it, then it shows up here.</span>
      <button type="button" class="cx-link" :aria-expanded="asking" data-testid="source-request" @click="asking = !asking">What to send them</button></p>
    <div v-if="asking" class="request">
      <pre class="cx-code" data-testid="source-request-text">{{ request }}</pre>
      <button type="button" class="btn btn-sm btn-outline" @click="copyRequest">Copy</button>
    </div>
    <footer><button type="button" class="btn btn-outline" data-testid="source-cancel" @click="emit('close')">Cancel</button></footer>
  </section>

  <div v-else class="cx-cols" data-testid="source-setup">
    <form class="cx-card" @submit.prevent="save">
      <div class="cx-title"><h2>{{ entry ? entry.label : allowTable ? 'Allow a table' : 'Set it up' }}</h2><span v-if="!entry && !allowTable" class="cx-muted end">Step 2 of 2</span></div>
      <p v-if="built && !allowTable" class="cx-muted">{{ whatItDoes(built) }}</p>
      <SourceFields v-model="row" :context="context" :other-tables="others.flatMap((t) => (t.table ? [t.table] : []))" :editing="!!entry" />
      <p v-if="orphans.length" class="cx-error" data-testid="enrichment-query-orphaned">{{ orphans.join(', ') }} still reads {{ entry?.table }}: saving will be refused.</p>
      <p v-if="error" class="cx-error" role="alert" data-testid="source-error">{{ error }}</p>
      <footer>
        <button type="button" class="btn btn-outline" @click="entry || allowTable ? emit('close') : (row = null)">{{ entry || allowTable ? 'Cancel' : 'Back' }}</button>
        <span v-if="problem" class="cx-muted">{{ problem }}</span>
        <button type="submit" class="btn btn-primary" :disabled="!!problem || saving || unchanged" data-testid="source-save">{{ saving ? 'Saving…' : entry ? 'Save' : 'Add to this context' }}</button>
      </footer>
    </form>
    <SourceTry v-if="built && canTry" :context="context" :entry="built" :saved="unchanged" :problem="problem" />
    <section v-else class="cx-card"><h2>Only for SQL</h2><p class="cx-muted">A table with no lookup and no query is one people and agents may read with SQL. It has nothing to try.</p></section>
  </div>
</template>

<style scoped>
.ask { display: block; margin-bottom: 6px; font-weight: var(--font-semibold); }
.search .form-control { flex: 1 1 260px; }
.picks { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 12px; }
.pick { display: flex; flex-direction: column; gap: 4px; padding: 12px 14px; border: 1px solid var(--color-border); border-radius: var(--radius-lg); background: var(--color-surface); color: var(--color-text); font: inherit; font-size: 13px; text-align: left; cursor: pointer; }
.pick:hover { border-color: var(--color-primary); }
.pick:focus-visible { outline: none; box-shadow: var(--focus-ring); }
.pick b { display: flex; align-items: center; gap: 6px; font-size: 14px; }
.more { margin: 16px 0 8px; }
.request { display: flex; flex-direction: column; align-items: flex-start; gap: 8px; }
.request pre { width: 100%; }
footer { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-top: 16px; }
footer .btn-primary { margin-left: auto; }
</style>
