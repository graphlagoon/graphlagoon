<script setup lang="ts">
import { ref, computed, watch } from 'vue';
import { usePermissions } from '@/composables/usePermissions';
import { useContextsStore } from '@/stores/contexts';
import { api } from '@/services/api';
import { getErrorMessage } from '@/utils/errorMessage';
import {
  resolveDatasourceDescriptor,
  resolveDatasourceType,
} from '@/composables/useDatasourceCapabilities';
import type {
  EdgeSemantics,
  GraphContext,
  IdentityKey,
  IdentityNormalize,
} from '@/types/graph';
import { describeIdentityKey } from '@/utils/identityKeys';
import ContextDefaultLookField from '@/components/ContextDefaultLookField.vue';
import { storedDefaultLook, withDefaultLook } from '@/composables/useContextDefaultLook';

/**
 * Edits a context: what it is, how its tables are read, what cases use, how it opens.
 * `section` shows one part. Saving sends only what was changed: someone else, or an agent,
 * may have changed the rest since this page was read.
 *
 * Tables cannot be changed (a context pointing elsewhere would orphan its explorations),
 * property columns are the schema review's (SchemaDriftModal), and the sources have their
 * own tab (ContextSources): none of them is sent from here.
 */
export type SettingsSection = 'about' | 'graph' | 'cases' | 'look';

const props = defineProps<{
  open: boolean;
  context: GraphContext;
  /** Left out: every part. */
  section?: SettingsSection;
}>();

const emit = defineEmits<{
  close: [];
  saved: [GraphContext];
}>();

const TITLES: Record<SettingsSection, string> = {
  about: 'Name and description',
  graph: 'How the tables are read',
  cases: 'For cases',
  look: 'How it opens',
};
const shows = (section: SettingsSection) => !props.section || props.section === section;

const contextsStore = useContextsStore();
const { canCreateContexts } = usePermissions();

/** Editable identity-key row: `prop` empty means the node id is the source. */
interface IdentityKeyRow {
  node_type: string;
  entity: string;
  prop: string;
  normalize: IdentityNormalize;
  /** `regex` only. */
  pattern: string;
}

const NORMALIZERS: { value: IdentityNormalize; label: string }[] = [
  { value: 'digits', label: 'Digits only (document, tax or national id)' },
  { value: 'account', label: 'Account (bank-agency-account)' },
  { value: 'phone', label: 'Phone' },
  { value: 'email', label: 'E-mail' },
  { value: 'card', label: 'Card' },
  { value: 'device_id', label: 'Device id' },
  { value: 'terminal_id', label: 'Terminal id' },
  { value: 'ip', label: 'IP address' },
  { value: 'address', label: 'Street address' },
  { value: 'lower', label: 'Lowercase' },
  { value: 'regex', label: 'Part of the value (a pattern)' },
  { value: 'none', label: 'As is' },
];

function rowFromKey(key: IdentityKey): IdentityKeyRow {
  return {
    node_type: key.node_type,
    entity: key.entity,
    prop: key.source === 'node_id' ? '' : key.source.name,
    normalize: key.normalize,
    pattern: key.pattern ?? '',
  };
}

function keyFromRow(row: IdentityKeyRow): IdentityKey {
  const prop = row.prop.trim();
  return {
    node_type: row.node_type.trim(),
    entity: row.entity.trim(),
    source: prop ? { kind: 'prop', name: prop } : 'node_id',
    normalize: row.normalize,
    ...(row.normalize === 'regex' ? { pattern: row.pattern } : {}),
  };
}

function formFromContext(context: GraphContext) {
  return {
    title: context.title,
    description: context.description || '',
    tags: (context.tags || []).join(', '),
    datasource_type: resolveDatasourceType(context),
    datasource_name: context.datasource_name || '',
    edge_table_name: context.edge_table_name || '',
    node_table_name: context.node_table_name || '',
    noNodeTable: Boolean(context.edge_table_name && !context.node_table_name),
    edge_id_col: context.edge_structure.edge_id_col,
    src_col: context.edge_structure.src_col,
    dst_col: context.edge_structure.dst_col,
    relationship_type_col: context.edge_structure.relationship_type_col,
    node_id_col: context.node_structure.node_id_col,
    node_type_col: context.node_structure.node_type_col,
    node_types: (context.node_types || []).join(', '),
    relationship_types: (context.relationship_types || []).join(', '),
    default_behaviors: (() => {
      const { look: _look, ...behaviors } = context.default_behaviors ?? {};
      return Object.keys(behaviors).length > 0 ? JSON.stringify(behaviors, null, 2) : '';
    })(),
    default_look: storedDefaultLook(context),
    identity_keys: (context.identity_keys || []).map(rowFromKey),
    edge_semantics: {
      amount_prop: context.edge_semantics?.amount_prop ?? '',
      amount_unit: context.edge_semantics?.amount_unit ?? 'units',
      time_prop: context.edge_semantics?.time_prop ?? '',
      currency: context.edge_semantics?.currency ?? '',
    },
  };
}

const form = ref(formFromContext(props.context));
/** What saving would have sent when the form opened: only what differs from it is sent. */
let loaded: Record<string, unknown> = {};
const saveError = ref<string | null>(null);

/** The full descriptor of what the form currently points at. */
const selectedDatasource = computed(() =>
  resolveDatasourceDescriptor({
    datasource_type: form.value.datasource_type,
    datasource_name: form.value.datasource_name || null,
  }),
);
const capabilities = computed(() => selectedDatasource.value.capabilities);
/** Table/column configuration only exists for table-backed datasources. */
const showTableConfig = computed(() => capabilities.value.supportsCatalog);

/** Behaviors imported from an exploration or a preset land over what the textarea already has. */
function importBehaviors(behaviors: Record<string, unknown>) {
  let current: Record<string, unknown> = {};
  try {
    const raw = form.value.default_behaviors.trim();
    if (raw) current = JSON.parse(raw);
  } catch {
    // An unparsable textarea is replaced: the import is the newer intent.
  }
  form.value.default_behaviors = JSON.stringify({ ...current, ...behaviors }, null, 2);
}

/** Parse error for the default_behaviors textarea, or null when it's valid/empty. */
const defaultBehaviorsError = computed(() => {
  const raw = form.value.default_behaviors.trim();
  if (!raw) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return 'Not valid JSON';
  }
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
    return 'Must be a JSON object, e.g. {"viewMode": "3d"}';
  }
  return null;
});

// --- Types: read again from the context's own tables ------------------------------

const loadingSchemaDiscovery = ref(false);
const schemaDiscoveryError = ref<string | null>(null);

/**
 * Whether discovery exists at all for the selection. A REST connection only
 * has it when its spec declared a handler; offering the button otherwise
 * would promise a 400. Discovery (and the table/schema fetches) sit behind
 * context.create — the catalog endpoints share that gate, so without it the
 * button would only 403.
 */
const showDiscoverButton = computed(
  () =>
    canCreateContexts.value &&
    (selectedDatasource.value.type !== 'rest' ||
      selectedDatasource.value.restOps?.schemaDiscovery === true),
);

async function discoverTypes() {
  const edgeTable = form.value.edge_table_name;
  const nodeTable = form.value.noNodeTable ? '' : form.value.node_table_name;
  const needsTables = showTableConfig.value;

  loadingSchemaDiscovery.value = true;
  schemaDiscoveryError.value = null;

  try {
    // A native graph database reads its own label catalog; the tables and
    // column mapping below mean nothing to it.
    const result = await api.discoverSchema(
      needsTables
        ? {
            datasource_type: form.value.datasource_type,
            edge_table: edgeTable,
            ...(nodeTable ? { node_table: nodeTable } : {}),
            columns: {
              node_id_col: form.value.node_id_col,
              node_type_col: form.value.node_type_col,
              edge_id_col: form.value.edge_id_col,
              src_col: form.value.src_col,
              dst_col: form.value.dst_col,
              relationship_type_col: form.value.relationship_type_col,
            },
          }
        : {
            datasource_type: form.value.datasource_type,
            ...(form.value.datasource_name
              ? { datasource_name: form.value.datasource_name }
              : {}),
          },
    );
    form.value.node_types = result.node_types.join(', ');
    form.value.relationship_types = result.relationship_types.join(', ');
    if (!result.node_types.length && !result.relationship_types.length) {
      schemaDiscoveryError.value = needsTables
        ? 'No types found. Tables may be empty or columns may not match.'
        : 'No labels found. The graph may be empty.';
    }
  } catch (e: unknown) {
    console.error('Failed to discover schema types:', e);
    schemaDiscoveryError.value = getErrorMessage(e, 'Failed to discover types from tables');
  } finally {
    loadingSchemaDiscovery.value = false;
  }
}

// Typeless columns ("None" picked for a type column, or no node table at
// all): the backend stores the constant types regardless of what these
// fields contain, so they are disabled and annotated instead of editable.
const noNodeTypeCol = computed(
  () =>
    showTableConfig.value &&
    (form.value.noNodeTable || !form.value.node_type_col),
);
const noRelTypeCol = computed(
  () => showTableConfig.value && !form.value.relationship_type_col,
);

// --- Identity keys -------------------------------------------------------------

/** Complete rows only: a half-filled row is dropped rather than rejected by the API. */
const identityKeys = computed(() =>
  form.value.identity_keys
    .filter((r) => r.node_type.trim() && r.entity.trim())
    .map(keyFromRow),
);
const nodeTypeOptions = computed(() => splitCsv(form.value.node_types));
const nodePropertyOptions = computed(() => (props.context.node_properties || []).map((p) => p.name));

function addIdentityKey() {
  form.value.identity_keys.push({
    node_type: nodeTypeOptions.value[0] || '',
    entity: '',
    prop: '',
    normalize: 'none',
    pattern: '',
  });
}

// --- Edge semantics --------------------------------------------------------------

const edgeSemantics = computed<EdgeSemantics>(() => {
  const f = form.value.edge_semantics;
  return {
    // The weight and the timestamp of generic relations have no field here: keep them.
    ...props.context.edge_semantics,
    amount_prop: f.amount_prop.trim() || null,
    amount_unit: f.amount_unit,
    time_prop: f.time_prop.trim() || null,
    currency: f.currency.trim().toUpperCase() || null,
  };
});
const edgePropertyOptions = computed(() => (props.context.edge_properties || []).map((p) => p.name));

// --- Submit -------------------------------------------------------------------

function splitCsv(value: string): string[] {
  return value.split(',').map((t) => t.trim()).filter(Boolean);
}

/** Every field of the parts shown, as the API takes them. */
function fields(): Record<string, unknown> {
  const f = form.value;
  const behaviors = f.default_behaviors.trim() ? (JSON.parse(f.default_behaviors) as Record<string, unknown>) : undefined;
  return {
    // '' clears a description; leaving the field out would keep the old one.
    ...(shows('about') ? { title: f.title, description: f.description, tags: splitCsv(f.tags) } : {}),
    // Structure is meaningless without tables, so a table-less context sends only its types.
    ...(shows('graph') && showTableConfig.value
      ? {
          edge_structure: { edge_id_col: f.edge_id_col, src_col: f.src_col, dst_col: f.dst_col, relationship_type_col: f.relationship_type_col },
          node_structure: { node_id_col: f.node_id_col, node_type_col: f.node_type_col },
        }
      : {}),
    ...(shows('graph') ? { node_types: splitCsv(f.node_types), relationship_types: splitCsv(f.relationship_types) } : {}),
    ...(shows('cases') ? { identity_keys: identityKeys.value, edge_semantics: edgeSemantics.value } : {}),
    // The look section owns the reserved `look` key, whatever the textarea says.
    ...(shows('look') ? { default_behaviors: (behaviors || f.default_look ? withDefaultLook(behaviors, f.default_look) : undefined) ?? {} } : {}),
  };
}

async function submit() {
  // Guard: the submit button is disabled on a parse error, but don't rely on the UI —
  // a malformed dict must never reach the API.
  if (defaultBehaviorsError.value) return;
  saveError.value = null;
  const changed = Object.fromEntries(Object.entries(fields()).filter(([k, v]) => JSON.stringify(v) !== JSON.stringify(loaded[k])));
  if (!Object.keys(changed).length) return emit('close');
  try {
    emit('saved', await contextsStore.updateContext(props.context.id, changed));
  } catch (e) {
    saveError.value = getErrorMessage(e, 'The context could not be saved');
  }
}

// --- Open/close lifecycle ----------------------------------------------------

watch(
  () => props.open,
  (isOpen) => {
    if (!isOpen) return;
    schemaDiscoveryError.value = null;
    saveError.value = null;
    form.value = formFromContext(props.context);
    loaded = fields();
  },
  { immediate: true },
);
</script>

<template>
  <div
    v-if="open"
    class="modal-overlay"
    data-testid="context-settings-modal"
    @click.self="emit('close')"
  >
    <div class="modal">
      <div class="modal-header">
        <h2>{{ section ? TITLES[section] : `Edit "${context.title}"` }}</h2>
        <button class="modal-close" @click="emit('close')">&times;</button>
      </div>

      <form @submit.prevent="submit">
        <template v-if="shows('about')">
        <div class="form-group">
          <label>Title *</label>
          <input
            v-model="form.title"
            type="text"
            class="form-control"
            placeholder="My Graph Context"
            required
          />
        </div>

        <div class="form-group">
          <label>Description</label>
          <textarea
            v-model="form.description"
            class="form-control"
            rows="5"
            placeholder="What this graph is. What each node type is, what each relationship means and in which direction (HOLDS: person → account), and what to be careful with."
            data-testid="context-description"
          ></textarea>
          <p class="hint" data-testid="context-description-hint">
            People see this in the list of contexts. AI agents search it and read it first:
            say what each type and relationship means, its direction, and the data's caveats.
          </p>
        </div>
        </template>

        <template v-if="shows('graph')">
        <!-- Everything below is table-backed configuration; a native graph
             database has no tables and discovers its own structure. -->
        <template v-if="showTableConfig">
        <div class="form-group">
          <label>Edge Table</label>
          <input
            type="text"
            class="form-control"
            :value="form.edge_table_name"
            disabled
            title="The tables of a context cannot be changed. For other tables, create another context."
          />
        </div>
        <div class="form-group">
          <label>Node Table</label>
          <input
            type="text"
            class="form-control"
            :value="form.noNodeTable ? '— (derived from edges)' : form.node_table_name"
            disabled
            title="The tables of a context cannot be changed. For other tables, create another context."
          />
        </div>

        <!-- Edge Column Mapping -->
        <div class="column-config-section">
          <div class="section-header-row">
            <h4>Edge Table Columns</h4>
          </div>
          <div class="form-row">
            <div class="form-group">
              <label>Source Column *</label>
              <input
                v-model="form.src_col"
                type="text"
                class="form-control"
                placeholder="src"
                required
              />
            </div>
            <div class="form-group">
              <label>Destination Column *</label>
              <input
                v-model="form.dst_col"
                type="text"
                class="form-control"
                placeholder="dst"
                required
              />
            </div>
          </div>
          <div class="form-row">
            <div class="form-group">
              <label>Relationship Type Column</label>
              <input
                v-model="form.relationship_type_col"
                type="text"
                class="form-control"
                placeholder="relationship_type"
              />
            </div>
            <div class="form-group">
              <label>Edge ID Column</label>
              <input
                v-model="form.edge_id_col"
                type="text"
                class="form-control"
                placeholder="edge_id"
              />
            </div>
          </div>
        </div>

        <!-- Node Column Mapping — meaningless without a node table: the
             derived virtual table always exposes node_id/node_type. -->
        <div v-if="!form.noNodeTable" class="column-config-section">
          <div class="section-header-row">
            <h4>Node Table Columns</h4>
          </div>
          <div class="form-row">
            <div class="form-group">
              <label>Node ID Column *</label>
              <input
                v-model="form.node_id_col"
                type="text"
                class="form-control"
                placeholder="node_id"
                required
              />
            </div>
            <div class="form-group">
              <label>Node Type Column</label>
              <input
                v-model="form.node_type_col"
                type="text"
                class="form-control"
                placeholder="node_type"
              />
            </div>
          </div>
        </div>

        </template>

        <!-- Schema Types — every datasource has types; only how they are
             discovered differs. -->
        <div class="column-config-section">
          <div class="section-header-row">
            <h4>Schema Types</h4>
            <!-- Available in edit mode too: discovery only reads the type columns
                 (SELECT DISTINCT) and rewrites these two text fields. It never
                 touches node_properties/edge_properties, so it does not bypass the
                 schema-diff review the way a property recomputation here would. -->
            <button
              v-if="showDiscoverButton"
              type="button"
              class="btn btn-sm btn-outline"
              data-testid="discover-types-btn"
              :disabled="loadingSchemaDiscovery"
              @click="discoverTypes"
            >
              <span v-if="loadingSchemaDiscovery">Discovering...</span>
              <span v-else>Discover</span>
            </button>
          </div>
          <div v-if="schemaDiscoveryError" class="schema-error">{{ schemaDiscoveryError }}</div>
          <div class="form-row">
            <div class="form-group">
              <label>Node Types</label>
              <input
                v-model="form.node_types"
                type="text"
                class="form-control"
                :disabled="noNodeTypeCol"
                :placeholder="
                  noNodeTypeCol
                    ? 'Node (constant — no type column)'
                    : 'Person, Company, Product'
                "
              />
              <span class="hint">{{
                noNodeTypeCol
                  ? 'No node type column: every node gets the constant type "Node".'
                  : 'Comma-separated (or click Discover)'
              }}</span>
            </div>
            <div class="form-group">
              <label>Relationship Types</label>
              <input
                v-model="form.relationship_types"
                type="text"
                class="form-control"
                :disabled="noRelTypeCol"
                :placeholder="
                  noRelTypeCol
                    ? 'RELATED_TO (constant — no type column)'
                    : 'KNOWS, WORKS_AT, OWNS'
                "
              />
              <span class="hint">{{
                noRelTypeCol
                  ? 'No relationship type column: every edge gets the constant type "RELATED_TO".'
                  : 'Comma-separated (or click Discover)'
              }}</span>
            </div>
          </div>
        </div>
        </template>

        <template v-if="shows('cases')">
        <!-- Identity keys (investigations): how this context's nodes unify with
             other contexts' nodes for the same real-world entity. -->
        <div class="column-config-section" data-testid="identity-keys-section">
          <div class="section-header-row">
            <h4>Identity Keys</h4>
            <button
              type="button"
              class="btn btn-sm btn-outline"
              data-testid="identity-key-add"
              @click="addIdentityKey"
            >
              + Add key
            </button>
          </div>
          <div v-if="identityKeys.length" class="identity-key-chips" data-testid="identity-key-chips">
            <span class="hint">Keys of this context:</span>
            <span v-for="(k, i) in identityKeys" :key="i" class="identity-key-chip">
              {{ describeIdentityKey(k) }}
            </span>
          </div>
          <span v-else class="hint">
            Optional. An investigation merges nodes from different contexts that share
            the same entity and normalized value (e.g. Person by national id).
          </span>
          <div
            v-for="(row, i) in form.identity_keys"
            :key="i"
            class="form-row identity-key-row"
            data-testid="identity-key-row"
          >
            <div class="form-group">
              <label>Node type</label>
              <input
                v-model="row.node_type"
                type="text"
                class="form-control"
                list="identity-node-types"
                data-testid="identity-key-node-type"
              />
            </div>
            <div class="form-group">
              <label>Entity</label>
              <input
                v-model="row.entity"
                type="text"
                class="form-control"
                placeholder="Person"
                data-testid="identity-key-entity"
              />
            </div>
            <div class="form-group">
              <label>Property</label>
              <input
                v-model="row.prop"
                type="text"
                class="form-control"
                list="identity-node-props"
                placeholder="(node id)"
                data-testid="identity-key-prop"
              />
            </div>
            <div class="form-group">
              <label>Normalize</label>
              <select v-model="row.normalize" class="form-control" data-testid="identity-key-normalize">
                <option v-for="n in NORMALIZERS" :key="n.value" :value="n.value">{{ n.label }}</option>
              </select>
              <input v-if="row.normalize === 'regex'" v-model="row.pattern" type="text" class="form-control" placeholder="^([0-9]+)-" aria-label="Pattern" data-testid="identity-key-pattern" />
            </div>
            <button
              type="button"
              class="btn btn-sm btn-outline identity-key-remove"
              title="Remove key"
              @click="form.identity_keys.splice(i, 1)"
            >
              &times;
            </button>
          </div>
          <datalist id="identity-node-types">
            <option v-for="t in nodeTypeOptions" :key="t" :value="t" />
          </datalist>
          <datalist id="identity-node-props">
            <option v-for="p in nodePropertyOptions" :key="p" :value="p" />
          </datalist>
        </div>

        <!-- Edge semantics (investigations): which edge properties are the amount and
             the time, for sums, widths and money tracing. -->
        <div class="column-config-section" data-testid="edge-semantics-section">
          <h4>Amount and Time</h4>
          <span class="hint">
            Optional. Edge properties holding each transaction's amount and time; the
            graph sums parallel edges and scales widths by amount.
          </span>
          <div class="form-row">
            <div class="form-group">
              <label>Amount property</label>
              <input v-model="form.edge_semantics.amount_prop" type="text" class="form-control" list="edge-props" placeholder="valor" data-testid="semantics-amount" />
            </div>
            <div class="form-group">
              <label>Unit</label>
              <select v-model="form.edge_semantics.amount_unit" class="form-control" data-testid="semantics-unit">
                <option value="units">units (12.34)</option>
                <option value="cents">cents (1234)</option>
              </select>
            </div>
            <div class="form-group">
              <label>Currency</label>
              <input v-model="form.edge_semantics.currency" type="text" class="form-control" maxlength="3" data-testid="semantics-currency" />
            </div>
            <div class="form-group">
              <label>Time property</label>
              <input v-model="form.edge_semantics.time_prop" type="text" class="form-control" list="edge-props" placeholder="data" data-testid="semantics-time" />
            </div>
          </div>
          <datalist id="edge-props">
            <option v-for="p in edgePropertyOptions" :key="p" :value="p" />
          </datalist>
        </div>
        </template>

        <p v-if="shows('graph') && showTableConfig" class="hint">
          Property columns are not edited here: "Check schema" compares them with the live table.
        </p>

        <div v-if="shows('about')" class="form-group">
          <label>Tags</label>
          <input
            v-model="form.tags"
            type="text"
            class="form-control"
            placeholder="env:prod, team:data, project:analytics"
          />
          <span class="hint">Comma-separated, use name:value format (e.g., env:prod)</span>
        </div>

        <template v-if="shows('look')">
        <ContextDefaultLookField
          v-model="form.default_look"
          :context-id="context.id"
          @import-behaviors="importBehaviors"
        />

        <div class="form-group">
          <label>Default Behaviors</label>
          <textarea
            v-model="form.default_behaviors"
            class="form-control"
            rows="3"
            spellcheck="false"
            data-testid="create-context-default-behaviors"
            placeholder='{"autoLoadOnOpen": true, "viewMode": "3d"}'
          />
          <span v-if="defaultBehaviorsError" class="hint hint-error">
            {{ defaultBehaviorsError }}
          </span>
          <span v-else class="hint">
            Optional JSON. Graph settings applied when this context is opened — useful
            when a graph's size or shape needs different defaults. Users can still change
            them in the Behaviors panel, and a saved exploration takes precedence.
          </span>
        </div>
        </template>

        <p v-if="saveError" class="schema-error" role="alert" data-testid="context-settings-error">{{ saveError }}</p>
        <div class="modal-footer">
          <button type="button" class="btn btn-outline" @click="emit('close')">
            Cancel
          </button>
          <button
            type="submit"
            class="btn btn-primary"
            data-testid="context-settings-submit"
            :disabled="contextsStore.loading || !!defaultBehaviorsError"
          >
            Save
          </button>
        </div>
      </form>
    </div>
  </div>
</template>

<style scoped>
.hint {
  font-size: 12px;
  color: var(--text-muted);
  margin-top: 4px;
}

.checkbox-label {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--text-muted);
  margin-top: 6px;
  cursor: pointer;
}

.checkbox-label input {
  margin: 0;
}

.hint-error {
  color: var(--error-color);
}

.identity-key-chips {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-bottom: 8px;
}

.identity-key-chip {
  font-size: 0.75rem;
  padding: 2px 8px;
  border: 1px solid var(--border-color, #d0d7de);
  border-radius: 999px;
}

.identity-key-row {
  align-items: flex-end;
}

.identity-key-remove {
  margin-bottom: 12px;
}

.column-config-section {
  margin-top: 16px;
  padding: 12px;
  background: var(--bg-secondary);
  border-radius: 8px;
}

.column-config-section h4 {
  margin: 0 0 12px 0;
  font-size: 14px;
  color: var(--text-muted);
}

.form-row {
  display: flex;
  gap: 12px;
}

.form-row .form-group {
  flex: 1;
}

.section-header-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
}

.section-header-row h4 {
  margin: 0;
}

.schema-error {
  font-size: 12px;
  color: var(--danger-color, #f44336);
  margin-bottom: 12px;
}

.btn-sm {
  padding: 4px 8px;
  font-size: 12px;
}
</style>
