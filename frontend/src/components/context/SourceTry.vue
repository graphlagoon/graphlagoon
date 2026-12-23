<script setup lang="ts">
/** Ask a source a real question before trusting it: the same one an agent would ask. */
import { computed, ref, watch } from 'vue';
import { Bot, Play } from 'lucide-vue-next';
import { api } from '@/services/api';
import { usePermissions } from '@/composables/usePermissions';
import type { SourceTryResult, TryTarget } from '@/types/contextSources';
import type { EnrichmentTable, GraphContext } from '@/types/graph';
import { callText } from '@/utils/contextSources';
import { configuredEnrichmentProviders, configuredTableProviders } from '@/utils/enrichmentSources';
import { formatDate, plural } from '@/utils/format';
import { getErrorMessage } from '@/utils/errorMessage';
import { paramHint, paramText, paramValue } from '@/utils/providerParams';

const props = defineProps<{
  context: GraphContext;
  entry: EnrichmentTable;
  /** The context has it as shown: asked by its name, and its state is kept. */
  saved?: boolean;
  /** Why it cannot be asked as it is, or ''. */
  problem?: string;
}>();
const emit = defineEmits<{ asked: [] }>();

const { canCreateContexts } = usePermissions();
const ident = ref('');
const src = ref('');
const dst = ref('');
const values = ref<Record<string, string>>({});
const busy = ref(false);
const picking = ref(false);
const result = ref<SourceTryResult | null>(null);
const error = ref('');

const provider = computed(() =>
  props.entry.table_provider
    ? configuredTableProviders().find((p) => p.name === props.entry.table_provider!.name)
    : configuredEnrichmentProviders().find((p) => p.name === props.entry.provider?.name),
);
const about = computed(() => (provider.value && 'about' in provider.value ? provider.value.about : null));
const ref_ = computed(() => props.entry.table_provider ?? props.entry.provider);
/** An entry may be both a lookup and a query: which one to ask. */
const both = computed(() => !!props.entry.key_column && !!props.entry.query);
const half = ref<'lookup' | 'run'>('lookup');
const how = computed(() => (both.value ? half.value : undefined));
/** Values for an edge need its two ends as well as its id. */
const onEdges = computed(() => (props.entry.provider ?? props.entry.query)?.target === 'edges' && (!props.entry.key_column || half.value === 'run'));
/** The item's id goes into a parameter, unless the context fixed that parameter. */
const aboutOpen = computed(() => !!about.value && !!ref_.value?.runtime_params?.includes(about.value));
const isEdge = computed(() => onEdges.value || (!!props.entry.table_provider && !!provider.value && !provider.value.targets.some((t) => t === 'node')));
const open = computed(() =>
  (provider.value?.params ?? []).filter((p) => ref_.value?.runtime_params?.includes(p.name) && p.name !== about.value),
);
/** A table source with no open "about" takes everything from its parameters. */
const needsItem = computed(() => !props.entry.table_provider || aboutOpen.value);
const keyName = computed(() => {
  const source = props.entry.match_source;
  if (isEdge.value) return 'Edge id';
  return props.entry.key_column && how.value !== 'run' && source && source !== 'node_id' ? `Value of ${source.name}` : 'Node id';
});
const ready = computed(() => !props.problem && (!needsItem.value || (!!ident.value.trim() && (!onEdges.value || (!!src.value.trim() && !!dst.value.trim())))));

const agentCall = computed(() => {
  const given: Record<string, unknown> = {};
  for (const p of open.value) {
    const text = values.value[p.name] || paramText(ref_.value?.params?.[p.name] ?? p.default);
    if (text) given[p.name] = paramValue(p, text);
  }
  if (aboutOpen.value) given[about.value!] = ident.value || '<id>';
  const args: Record<string, unknown> = { context_id: props.context.id, name: props.entry.name };
  if (props.entry.table_provider) args.params = given;
  else {
    if (onEdges.value) args.items = [{ edge_id: ident.value || '<edge id>', src: src.value || '<node id>', dst: dst.value || '<node id>' }];
    else args.ids = [ident.value || '<id>'];
    if (how.value === 'run') args.how = 'run';
    if (Object.keys(given).length) args.params = given;
  }
  return callText('query_source', args);
});

// An answer to other settings is not an answer to these.
watch(() => JSON.stringify(props.entry), () => { result.value = null; error.value = ''; });

/** A node of this graph, so that nobody has to know an id by heart. */
async function pick() {
  if (!props.context.edge_table_name) return;
  picking.value = true;
  error.value = '';
  try {
    const e = props.context.edge_structure;
    const n = props.context.node_structure;
    const seen = await api.previewGraph(props.context.edge_table_name, props.context.node_table_name || null, {
      src_col: e.src_col, dst_col: e.dst_col, edge_id_col: e.edge_id_col, relationship_type_col: e.relationship_type_col,
      ...(props.context.node_table_name ? { node_id_col: n.node_id_col, node_type_col: n.node_type_col } : {}),
    });
    if (seen.edges.length) ident.value = seen.edges[0].src.id;
    else error.value = 'This graph has no edges to pick a node from.';
  } catch (e) {
    error.value = getErrorMessage(e, 'Could not read an example');
  } finally {
    picking.value = false;
  }
}

async function ask() {
  if (!ready.value || busy.value) return;
  busy.value = true;
  error.value = '';
  result.value = null;
  const target: TryTarget | undefined = needsItem.value
    ? { type: isEdge.value ? 'edge' : 'node', id: ident.value.trim(), ...(onEdges.value ? { src: src.value.trim(), dst: dst.value.trim() } : {}) }
    : undefined;
  try {
    const given = Object.fromEntries(Object.entries(values.value).filter(([k, v]) => v && open.value.some((p) => p.name === k)));
    result.value = await api.trySource(props.context.id, props.saved ? props.entry.name : props.entry, given, target, how.value);
    if (props.saved) emit('asked');
  } catch (e) {
    error.value = getErrorMessage(e, 'The question could not be sent');
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section class="cx-card" data-testid="source-try">
    <div class="cx-title"><h2>Try it</h2><span class="cx-muted end">A real question. Nothing is saved.</span></div>
    <form class="ask" @submit.prevent="ask">
      <label v-if="both">Ask it for
        <select v-model="half" class="form-control" data-testid="source-try-how"><option value="lookup">the rows of a node</option><option value="run">the values its query adds</option></select>
      </label>
      <template v-if="needsItem">
        <label>{{ keyName }}<input v-model="ident" class="form-control" data-testid="source-try-id" /></label>
        <template v-if="onEdges">
          <label>From node<input v-model="src" class="form-control" /></label>
          <label>To node<input v-model="dst" class="form-control" /></label>
        </template>
      </template>
      <label v-for="p in open" :key="p.name" :title="paramHint(p)">
        {{ p.name }}
        <select v-if="p.choices?.length" v-model="values[p.name]" class="form-control">
          <option :value="undefined">{{ paramText(ref_?.params?.[p.name] ?? p.default) || '(not set)' }}</option>
          <option v-for="c in p.choices" :key="c" :value="c">{{ c }}</option>
        </select>
        <input v-else v-model="values[p.name]" class="form-control" :placeholder="paramText(ref_?.params?.[p.name] ?? p.default)" :data-testid="`source-try-param-${p.name}`" />
      </label>
      <div class="cx-row">
        <button class="btn btn-primary" :disabled="!ready || busy" data-testid="source-try-ask"><Play :size="13" aria-hidden="true" /> {{ busy ? 'Asking…' : 'Ask' }}</button>
        <button v-if="needsItem && !isEdge && canCreateContexts && context.edge_table_name && keyName === 'Node id'" type="button" class="cx-link" :disabled="picking" data-testid="source-try-pick" @click="pick">
          {{ picking ? 'Reading the graph…' : 'Use one from this graph' }}
        </button>
      </div>
    </form>
    <p v-if="problem" class="cx-muted">{{ problem }}.</p>
    <p v-if="error" class="cx-error" role="alert" data-testid="source-try-error">{{ error }}</p>

    <div v-if="result" class="answer" aria-live="polite" data-testid="source-try-result">
      <template v-if="result.status === 'succeeded'">
        <p class="cx-row">
          <span class="cx-state" :class="result.rows.length ? 'good' : 'none'">{{ result.rows.length ? `${plural(result.rows.length, 'row')}${result.truncated ? ' shown, there are more' : ''}` : 'It answered: nothing about this one' }}</span>
          <span class="cx-muted">{{ result.duration_ms != null ? `${Math.max(1, Math.round(result.duration_ms))} ms` : '' }}{{ result.data_until ? ` · data until ${formatDate(result.data_until, { time: true })}` : '' }}</span>
        </p>
        <div v-if="result.rows.length" class="cx-scroll">
          <table class="cx-table">
            <thead><tr><th v-for="c in result.columns" :key="c">{{ c }}</th></tr></thead>
            <tbody><tr v-for="(r, i) in result.rows" :key="i"><td v-for="(v, j) in r" :key="j">{{ v ?? '' }}</td></tr></tbody>
          </table>
        </div>
      </template>
      <p v-else-if="result.status === 'failed'" class="cx-error">
        <b>It did not answer.</b> {{ result.error?.message }}
        <span v-if="!saved" class="cx-muted">You can still add it: people and agents will see that its last question failed.</span>
      </p>
      <p v-else class="cx-error">{{ Object.entries(result.problems).map(([k, v]) => `${k} ${v}`).join('; ') }}</p>
    </div>

    <h3><Bot :size="14" aria-hidden="true" /> The same question, asked by an agent</h3>
    <pre class="cx-code" data-testid="source-try-call">{{ agentCall }}</pre>
  </section>
</template>

<style scoped>
.ask { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; align-items: end; }
.ask label { font-size: 13px; }
.ask .cx-row { grid-column: 1 / -1; }
.ask .btn { display: inline-flex; align-items: center; gap: 5px; }
.answer { margin-top: 12px; }
h3 svg { vertical-align: -2px; }
</style>
