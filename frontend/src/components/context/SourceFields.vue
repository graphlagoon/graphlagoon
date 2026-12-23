<script setup lang="ts">
/**
 * The settings of one source: one a developer registered (its parameters, and who sets each)
 * or one written here over a table (a lookup by key, a query). Edits the row in place.
 */
import { computed } from 'vue';
import EnrichmentQueryField from '@/components/EnrichmentQueryField.vue';
import type { EnrichmentProviderInfo, GraphContext, ProviderParamInfo } from '@/types/graph';
import { configuredEnrichmentProviders, configuredEnrichmentSources, configuredTableProviders, isAllowedEnrichmentSource } from '@/utils/enrichmentSources';
import { lookupIncomplete, providerInfo, rowParamProblem, type EnrichmentRow } from '@/utils/enrichmentRow';
import { paramHint, paramText } from '@/utils/providerParams';

const props = defineProps<{
  context: GraphContext;
  /** Tables the context's other sources authorize: a query may join them. */
  otherTables: string[];
  /** Changing one the context has: what it reads from may be replaced, keeping its name. */
  editing?: boolean;
}>();
const row = defineModel<EnrichmentRow>({ required: true });

const info = computed(() => providerInfo(row.value));
const isTable = computed(() => row.value.provider_kind === 'table');
const targets = computed<('edges' | 'nodes')[]>(() => (info.value as EnrichmentProviderInfo | undefined)?.targets ?? ['edges', 'nodes']);
const allowed = configuredEnrichmentSources();
const ownTables = computed(() => [props.context.edge_table_name, props.context.node_table_name].filter((t): t is string => !!t));
const outside = computed(() => !!row.value.table.trim() && !isAllowedEnrichmentSource(row.value.table, allowed, ownTables.value));
const queryTables = computed(() => [...new Set([row.value.table.trim(), ...props.otherTables].filter(Boolean))]);
const about = computed(() => (info.value && 'about' in info.value ? info.value.about : null));

const providers = computed(() => (isTable.value ? configuredTableProviders() : configuredEnrichmentProviders()));
/** Another provider under the same name: actions and agents keep asking for it as before. */
function replaceProvider(name: string) {
  const known = new Set((info.value?.params ?? []).map((p) => p.name));
  row.value.provider = name;
  const next = info.value?.params ?? [];
  if (isTable.value) {
    row.value.provider_runtime = next.filter((p) => !known.has(p.name) || row.value.provider_runtime.includes(p.name)).map((p) => p.name);
  } else if (!targets.value.includes(row.value.query_target)) {
    row.value.query_target = targets.value[0];
  }
}

const setBy = (name: string) => (row.value.provider_runtime.includes(name) ? 'asker' : 'context');
function setSetBy(name: string, who: string) {
  const others = row.value.provider_runtime.filter((n) => n !== name);
  row.value.provider_runtime = who === 'asker' ? [...others, name] : others;
}
const placeholder = (p: ProviderParamInfo) =>
  p.name === about.value && setBy(p.name) === 'asker'
    ? 'the item asked about'
    : p.default === null || p.default === undefined ? (p.required ? 'required' : '') : `Default: ${paramText(p.default)}`;
</script>

<template>
  <div class="fields">
    <p v-if="row.provider !== null && !info" class="cx-error" data-testid="enrichment-provider-missing">
      “{{ row.provider }}” is not registered on this server: this source cannot be asked until a developer registers it again.
    </p>
    <div class="form-group">
      <label for="source-label">Name</label>
      <input id="source-label" v-model="row.label" type="text" class="form-control" maxlength="100" data-testid="enrichment-label" />
    </div>
    <div v-if="editing && row.provider !== null && providers.length" class="form-group">
      <label for="source-provider">Reads from</label>
      <select id="source-provider" class="form-control" :value="row.provider" data-testid="enrichment-provider" @change="replaceProvider(($event.target as HTMLSelectElement).value)">
        <option v-for="p in providers" :key="p.name" :value="p.name">{{ p.label }}</option>
        <option v-if="!info" :value="row.provider">{{ row.provider }} (not on this server)</option>
      </select>
    </div>
    <div v-if="row.provider === null" class="form-group">
      <label for="source-table">Table</label>
      <input id="source-table" v-model="row.table" type="text" class="form-control" placeholder="catalog.schema.table" data-testid="enrichment-table" />
      <p v-if="outside" class="cx-error" data-testid="enrichment-outside-sources">
        Not an allowed table: saving will be refused. Allowed: {{ allowed!.join(', ') }}. An administrator can add it to
        GRAPH_LAGOON_ENRICHMENT_SOURCES.
      </p>
      <p v-else class="cx-muted">Adding it also lets anyone who reads this context query this table with SQL.</p>
    </div>
    <div class="form-group">
      <label for="source-description">What it answers, and when to ask</label>
      <textarea
        id="source-description"
        v-model="row.description"
        class="form-control"
        rows="3"
        maxlength="1000"
        :placeholder="info?.description || 'The last declined payments of one account, with the reason. Ask it when an account has many failed payments.'"
        data-testid="enrichment-description"
      ></textarea>
      <p class="cx-muted">
        AI agents search this text.{{ info?.description && !row.description.trim() ? ' Left empty, they read the developer’s description, shown in grey.' : '' }}
      </p>
    </div>

    <template v-if="row.provider !== null">
      <template v-if="!isTable">
        <div class="pair">
          <div class="form-group">
            <label for="source-target">Adds values to</label>
            <select id="source-target" v-model="row.query_target" class="form-control" data-testid="enrichment-provider-target">
              <option v-for="t in targets" :key="t" :value="t">the {{ t }}</option>
            </select>
          </div>
          <div class="form-group">
            <label for="source-run">Runs</label>
            <select id="source-run" v-model="row.query_run" class="form-control" data-testid="enrichment-provider-run">
              <option value="manual">when someone asks</option>
              <option value="auto">after every query and expand</option>
            </select>
          </div>
        </div>
        <label class="check"><input v-model="row.query_overwrite" type="checkbox" /> Replace values the {{ row.query_target === 'nodes' ? 'node' : 'edge' }} already has</label>
        <label class="check"><input v-model="row.query_node_props" type="checkbox" /> Send it the properties of the nodes, not only id and type</label>
        <label class="check"><input v-model="row.provider_edge_props" type="checkbox" data-testid="enrichment-provider-edge-props" /> Send it the properties of the edges, not only ids and type</label>
      </template>
      <table v-if="info?.params?.length" class="cx-table params" data-testid="enrichment-provider-params">
        <thead><tr><th>Parameter</th><th>Value</th><th>Who sets it</th></tr></thead>
        <tbody>
          <tr v-for="p in info.params" :key="p.name" data-testid="enrichment-provider-param">
            <td><b>{{ p.name }}</b><p v-if="paramHint(p)" class="cx-muted">{{ paramHint(p) }}</p></td>
            <td>
              <select
                v-if="p.choices?.length || p.type === 'bool'"
                class="form-control"
                :value="row.provider_params[p.name] ?? ''"
                :aria-label="`Value of ${p.name}`"
                :data-testid="`enrichment-provider-param-${p.name}`"
                @change="row.provider_params[p.name] = ($event.target as HTMLSelectElement).value"
              >
                <option value="">{{ p.default === null || p.default === undefined ? '(not set)' : `Default (${paramText(p.default)})` }}</option>
                <option v-for="c in p.type === 'bool' ? ['true', 'false'] : p.choices!" :key="c" :value="c">{{ c }}</option>
              </select>
              <input
                v-else
                v-model="row.provider_params[p.name]"
                type="text"
                class="form-control"
                :inputmode="p.type === 'str' ? undefined : 'decimal'"
                :placeholder="placeholder(p)"
                :aria-label="`Value of ${p.name}`"
                :data-testid="`enrichment-provider-param-${p.name}`"
              />
              <p v-if="rowParamProblem(row, p.name)" class="cx-error" data-testid="enrichment-provider-param-problem">{{ p.name }} {{ rowParamProblem(row, p.name) }}</p>
            </td>
            <td>
              <select class="form-control" :value="setBy(p.name)" :aria-label="`Who sets ${p.name}`" :data-testid="`enrichment-provider-runtime-${p.name}`" @change="setSetBy(p.name, ($event.target as HTMLSelectElement).value)">
                <option value="asker">Whoever asks</option>
                <option value="context">Nobody: always this value</option>
              </select>
            </td>
          </tr>
        </tbody>
      </table>
    </template>

    <template v-else>
      <details class="block" :open="!!row.key_column" data-testid="enrichment-lookup">
        <summary>Look up a node’s rows by a key <span class="cx-muted">{{ row.key_column.trim() ? `· by ${row.key_column.trim()}` : '(optional)' }}</span></summary>
        <div class="trio">
          <div class="form-group"><label>Key column</label><input v-model="row.key_column" type="text" class="form-control" data-testid="enrichment-key" /></div>
          <div class="form-group"><label>Node types</label><input v-model="row.match_node_types" type="text" class="form-control" list="source-node-types" :placeholder="context.node_types?.[0] || ''" data-testid="enrichment-node-types" /></div>
          <div class="form-group"><label>Matches node property</label><input v-model="row.prop" type="text" class="form-control" list="source-node-props" placeholder="(node id)" /></div>
          <div class="form-group"><label>Columns that may leave</label><input v-model="row.columns" type="text" class="form-control" placeholder="device_id, ip, seen_at" data-testid="enrichment-columns" /></div>
          <div class="form-group"><label>Rows per node</label>
            <select v-model="row.cardinality" class="form-control" data-testid="enrichment-cardinality">
              <option value="one">one (columns become node properties)</option>
              <option value="many">many (a table in the inspector)</option>
            </select>
          </div>
        </div>
        <div class="trio">
          <div class="form-group"><label>Turn into nodes of type</label><input v-model="row.promote_node_type" type="text" class="form-control" placeholder="(optional) Device" /></div>
          <div class="form-group"><label>by column</label><input v-model="row.promote_id_column" type="text" class="form-control" placeholder="device_id" /></div>
          <div class="form-group"><label>linked by</label><input v-model="row.promote_edge_type" type="text" class="form-control" placeholder="USED" /></div>
        </div>
        <p v-if="lookupIncomplete(row)" class="cx-error" data-testid="enrichment-lookup-incomplete">A lookup needs node types and at least one column.</p>
      </details>
      <details class="block" :open="!!row.query_sql" data-testid="enrichment-query-block">
        <summary>Add values with a query <span class="cx-muted" data-testid="enrichment-query-state">{{ row.query_sql.trim() ? `· ${row.query_target} · ${row.query_run === 'auto' ? 'runs after every query' : 'when someone asks'}` : '(optional)' }}</span></summary>
        <EnrichmentQueryField
          v-model:sql="row.query_sql"
          v-model:target="row.query_target"
          v-model:run="row.query_run"
          v-model:overwrite="row.query_overwrite"
          v-model:node-props="row.query_node_props"
          :tables="queryTables"
        />
      </details>
      <datalist id="source-node-types"><option v-for="t in context.node_types ?? []" :key="t" :value="t" /></datalist>
      <datalist id="source-node-props"><option v-for="p in context.node_properties ?? []" :key="p.name" :value="p.name" /></datalist>
    </template>
  </div>
</template>

<style scoped>
.pair, .trio { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 0 12px; }
.check { display: flex; align-items: center; gap: 6px; margin-bottom: 6px; font-size: 13px; }
.params { margin-top: 8px; }
.params .form-control { min-width: 130px; }
.block { margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--color-border-subtle); }
.block > summary { margin-bottom: 8px; font-weight: var(--font-semibold); cursor: pointer; }
.block > summary .cx-muted { font-weight: var(--font-normal); }
textarea { resize: vertical; font-family: inherit; }
</style>
