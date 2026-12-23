<script setup lang="ts">
import { ref, computed, onMounted } from 'vue';
import { useContextsStore } from '@/stores/contexts';
import { useAuthStore } from '@/stores/auth';
import { usePersistence } from '@/composables/usePersistence';
import { usePermissions } from '@/composables/usePermissions';
import { useToast } from '@/composables/useToast';
import { fuzzyMatch, parseTag } from '@/utils/contextForm';
import { sourceText } from '@/utils/contextSources';
import { getErrorMessage } from '@/utils/errorMessage';
import { useSchemaDrift } from '@/composables/useSchemaDrift';
import {
  capabilitiesFor,
  resolveDatasourceDescriptor,
  resolveDatasourceType,
} from '@/composables/useDatasourceCapabilities';
import ContextShareModal from '@/components/context/ContextShareModal.vue';
import SchemaDriftBanner from '@/components/SchemaDriftBanner.vue';
import SchemaDriftModal from '@/components/SchemaDriftModal.vue';
import type { GraphContext } from '@/types/graph';
import { confirmAction } from '@/composables/useConfirm';

const contextsStore = useContextsStore();
const authStore = useAuthStore();
const { sharingEnabled, isSuperuser } = usePersistence();
const { canCreateContexts } = usePermissions();
const toast = useToast();

// Check if current user is the owner of a context
function isOwner(context: GraphContext): boolean {
  return context.owner_email === authStore.email;
}

// Owner-level actions (share/delete): owner or superuser
function canManage(context: GraphContext): boolean {
  return isOwner(context) || isSuperuser.value;
}

// Search state
// TODO: For large datasets, search should be done via API for better performance
const searchQuery = ref('');

// Filtered contexts based on search
const filteredContexts = computed(() => {
  if (!searchQuery.value.trim()) {
    return contextsStore.contexts;
  }
  const query = searchQuery.value.trim();
  return contextsStore.contexts.filter(ctx => {
    // Title, description, tags, datasource, tables, and what the sources are called and answer
    const searchableText = [
      ctx.title,
      ctx.description || '',
      ctx.tags?.join(' ') || '',
      resolveDatasourceDescriptor(ctx).copy.label,
      ctx.edge_table_name || '',
      ctx.node_table_name || '',
      ...(ctx.enrichment_tables ?? []).map(sourceText),
    ].join(' ');
    return fuzzyMatch(searchableText, query);
  });
});

const sharing = ref<GraphContext | null>(null);

onMounted(() => contextsStore.fetchContexts());

// --- Schema drift check (on-demand per row — never on mount, that would fire
// 2N warehouse statements for N contexts) --------------------------------------

const { state: schemaDriftState, check: checkSchemaDrift } = useSchemaDrift();
const driftModalContextId = ref<string | null>(null);
const driftModalHasWriteAccess = ref(false);

function checkContextSchema(context: GraphContext) {
  void checkSchemaDrift(context.id);
}

function openDriftModal(context: GraphContext) {
  driftModalContextId.value = context.id;
  driftModalHasWriteAccess.value = context.has_write_access;
}

function closeDriftModal() {
  driftModalContextId.value = null;
}

function onDriftApplied() {
  driftModalContextId.value = null;
  void contextsStore.fetchContexts();
}

async function deleteContext(context: GraphContext) {
  const ok = await confirmAction({
    title: `Delete context “${context.title}”?`,
    message: 'Its explorations, templates and presets go with it. This cannot be undone.',
    confirmLabel: 'Delete',
    danger: true,
  });
  if (!ok) return;

  try {
    await contextsStore.deleteContext(context.id);
  } catch (e) {
    console.error(e);
    toast.error(getErrorMessage(e, 'Failed to delete context'));
  }
}

const isPublic = (context: GraphContext) => context.shared_with?.includes('*') ?? false;
</script>

<template>
  <div class="container">
    <div class="page-header">
      <h1>Graph Contexts</h1>
      <RouterLink
        v-if="canCreateContexts"
        :to="{ name: 'context-new' }"
        class="btn btn-primary"
        data-testid="create-context-btn"
      >
        New context
      </RouterLink>
    </div>

    <!-- Search input -->
    <div v-if="contextsStore.contexts.length > 0" class="search-bar card">
      <input
        v-model="searchQuery"
        type="text"
        class="form-control"
        data-testid="contexts-search"
        placeholder="Search by name, description, tag or what a source answers…"
      />
      <span v-if="searchQuery" class="search-results-count">
        {{ filteredContexts.length }} of {{ contextsStore.contexts.length }} contexts
      </span>
    </div>

    <div v-if="contextsStore.loading" class="loading"></div>

    <div v-else-if="contextsStore.error" class="error-message">
      {{ contextsStore.error }}
    </div>

    <div v-else-if="contextsStore.contexts.length === 0" class="empty-state card">
      <h3>No Graph Contexts</h3>
      <template v-if="canCreateContexts">
        <p>Create your first graph context or generate a graph in DEV mode</p>
        <RouterLink :to="{ name: 'context-new' }" class="btn btn-primary">New context</RouterLink>
      </template>
      <!-- An empty state must always say what to do next — without the
           permission the next step is asking, not a hidden button. -->
      <p v-else data-testid="contexts-empty-no-permission">
        Contexts are created by users with the create permission — ask an
        administrator for access.
      </p>
    </div>

    <div v-else-if="filteredContexts.length === 0" class="empty-state card">
      <h3>No Results</h3>
      <p>No contexts match "{{ searchQuery }}"</p>
      <button class="btn btn-outline" @click="searchQuery = ''">
        Clear Search
      </button>
    </div>

    <div v-else class="card" data-testid="contexts-list">
      <div
        v-for="context in filteredContexts"
        :key="context.id"
        class="list-item"
      >
        <div class="list-item-content">
          <RouterLink :to="{ name: 'context', params: { id: context.id } }" class="list-item-title" data-testid="context-link">{{ context.title }}</RouterLink>
          <p v-if="context.description" class="description" data-testid="context-card-description">{{ context.description }}</p>
          <div class="list-item-subtitle">
            <span class="datasource-badge" :data-datasource="resolveDatasourceType(context)">
              {{ resolveDatasourceDescriptor(context).copy.label }}
            </span>
            <template v-if="context.edge_table_name">
              <code>{{ context.edge_table_name }}</code> /
              <code>{{ context.node_table_name || 'derived from edges' }}</code>
            </template>
            <span v-else class="subtitle-note">
              {{ resolveDatasourceDescriptor(context).copy.tagline }}
            </span>
          </div>
          <div class="list-item-meta">
            Created by {{ context.owner_email }}
            <span v-if="!isOwner(context)" class="badge" :class="context.has_write_access ? 'badge-write' : 'badge-readonly'">
              {{ context.has_write_access ? 'Read & Write' : 'Read only' }}
            </span>
            <span v-if="isPublic(context)" class="badge badge-public">Public</span>
          </div>
          <div v-if="context.tags?.length" class="tags">
            <span v-for="tag in context.tags" :key="tag" class="tag">
              <template v-if="parseTag(tag)">
                <span class="tag-name">{{ parseTag(tag)!.name }}</span>
                <span class="tag-value">{{ parseTag(tag)!.value }}</span>
              </template>
              <template v-else>{{ tag }}</template>
            </span>
          </div>
          <SchemaDriftBanner
            v-if="schemaDriftState(context.id).drift"
            :status="schemaDriftState(context.id).drift!.status"
            :counts="schemaDriftState(context.id).drift!.counts"
            class="drift-banner-slot"
            @review="openDriftModal(context)"
          />
        </div>
        <div class="list-item-actions">
          <RouterLink :to="`/graph/${context.id}`" class="btn btn-outline">
            Open graph
          </RouterLink>
          <button
            v-if="capabilitiesFor(resolveDatasourceType(context)).supportsDrift"
            class="btn btn-outline"
            data-testid="check-schema-btn"
            :disabled="schemaDriftState(context.id).loading"
            title="Checking is read-only and available to anyone with access to this context"
            @click="checkContextSchema(context)"
          >
            {{ schemaDriftState(context.id).loading ? 'Checking…' : 'Check schema' }}
          </button>
          <RouterLink
            :to="{ name: 'context', params: { id: context.id } }"
            class="btn btn-outline"
            data-testid="edit-context-btn"
          >
            {{ context.has_write_access ? 'Set up' : 'Details' }}
          </RouterLink>
          <button
            v-if="sharingEnabled && canManage(context)"
            class="btn btn-outline"
            @click="sharing = context"
          >
            Share
          </button>
          <button v-if="canManage(context)" class="btn btn-danger" @click="deleteContext(context)">
            Delete
          </button>
        </div>
      </div>
    </div>

    <ContextShareModal v-if="sharing" :context="sharing" @close="sharing = null" />

    <SchemaDriftModal
      v-if="driftModalContextId"
      :open="!!driftModalContextId"
      :context-id="driftModalContextId"
      :has-write-access="driftModalHasWriteAccess"
      @close="closeDriftModal"
      @applied="onDriftApplied"
    />
  </div>
</template>

<style scoped>
a.list-item-title {
  color: inherit;
  text-decoration: none;
}

a.list-item-title:hover {
  text-decoration: underline;
}

.description {
  display: -webkit-box;
  margin: 2px 0 6px;
  max-width: 80ch;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  font-size: var(--text-sm);
  color: var(--text-muted);
}

.datasource-badge {
  display: inline-block;
  padding: 1px 6px;
  margin-right: 6px;
  border-radius: 4px;
  font-size: 0.7rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.03em;
  background: var(--badge-bg, rgba(125, 125, 125, 0.16));
}

.datasource-badge[data-datasource='neptune'] {
  background: rgba(56, 139, 253, 0.18);
  color: var(--accent-color, #0969da);
}

.datasource-badge[data-datasource='rest'] {
  background: rgba(163, 113, 247, 0.18);
  color: var(--purple-color, #8250df);
}

.subtitle-note {
  opacity: 0.7;
}

.search-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 16px;
  padding: 12px 16px;
}

.search-bar .form-control {
  flex: 1;
}

.search-results-count {
  font-size: 12px;
  color: var(--text-muted);
  white-space: nowrap;
}

.list-item-content {
  flex: 1;
}

.list-item-meta {
  font-size: 12px;
  color: var(--text-muted);
  margin-top: 4px;
}

code {
  background: var(--bg-secondary);
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 12px;
}

.tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}

.drift-banner-slot {
  margin-top: 8px;
  max-width: 480px;
}

.tag {
  display: inline-flex;
  font-size: 11px;
  border-radius: 4px;
  overflow: hidden;
  background: var(--bg-secondary);
}

.tag-name {
  padding: 2px 6px;
  background: var(--primary-color, #2196f3);
  color: white;
  font-weight: 500;
}

.tag-value {
  padding: 2px 6px;
  color: var(--text-color);
}

.badge {
  display: inline-block;
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 11px;
  margin-left: 8px;
}

.badge-readonly {
  background: var(--bg-secondary);
  color: var(--text-muted);
}

.badge-write {
  background: #e8f5e9;
  color: #2e7d32;
}

.badge-public {
  background: #2e7d32;
  color: white;
  margin-right: 4px;
}

</style>
