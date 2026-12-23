<script setup lang="ts">
/** Who may see a context, and giving it to a person, a group, a domain or everyone. */
import { computed, onMounted, ref } from 'vue';
import { useContextsStore } from '@/stores/contexts';
import { useAuthStore } from '@/stores/auth';
import { useToast } from '@/composables/useToast';
import { useShareableGroups } from '@/composables/useShareableGroups';
import { groupShareValue, shareKind, shareLabel } from '@/utils/shareTargets';
import { getErrorMessage } from '@/utils/errorMessage';
import { api } from '@/services/api';
import type { GraphContext } from '@/types/graph';

const props = defineProps<{ context: GraphContext }>();
const emit = defineEmits<{ close: [] }>();
const contextsStore = useContextsStore();
const authStore = useAuthStore();
const toast = useToast();
/** The list is refetched after each change; what was opened is the first version of it. */
const shared = computed(() => contextsStore.contexts.find((c) => c.id === props.context.id) ?? props.context);
onMounted(() => void loadShareableGroups());

const EMPTY_SHARE_FORM = { email: '', permission: 'read' as 'read' | 'write', kind: 'person' as 'person' | 'group', groupId: '' };
const shareForm = ref({ ...EMPTY_SHARE_FORM });
const { groups: shareableGroups, state: shareableGroupsState, load: loadShareableGroups, nameOf } = useShareableGroups();

const allowedShareDomains = computed<string[]>(
  () => window.__GRAPH_LAGOON_CONFIG__?.allowed_share_domains ?? []
);

/** The value to send: a group's canonical `group:<uuid>` or the typed e-mail. */
function shareTarget(): string {
  const form = shareForm.value;
  return form.kind === 'group' ? (form.groupId ? groupShareValue(form.groupId) : '') : form.email.trim();
}

async function share() {
  const target = shareTarget();
  if (!target) return;

  try {
    await contextsStore.shareContext(shared.value.id, target, shareForm.value.permission);
    emit('close');
    toast.success(`Shared with ${shareLabel(target, nameOf)} (${shareForm.value.permission === 'write' ? 'read & write' : 'read only'})`);
    shareForm.value = { ...EMPTY_SHARE_FORM };
  } catch (e) {
    console.error('Failed to share context:', e);
    toast.error(getErrorMessage(e, 'Failed to share context'));
  }
}

async function unshare(contextId: string, email: string) {
  try {
    await api.unshareGraphContext(contextId, email);
    await contextsStore.fetchContexts();
  } catch (e) {
    console.error('Failed to unshare context:', e);
    toast.error(getErrorMessage(e, 'Failed to unshare context'));
  }
}

const PUBLIC_SHARE_EMAIL = '*';

const myDomain = computed(() => {
  const email = authStore.email ?? '';
  return email.includes('@') ? email.split('@')[1].toLowerCase() : '';
});

const canShareWithMyDomain = computed(
  () =>
    !!myDomain.value &&
    allowedShareDomains.value.some(d => d.toLowerCase() === myDomain.value)
);

function isPublic(context: GraphContext): boolean {
  return context.shared_with?.includes(PUBLIC_SHARE_EMAIL) ?? false;
}

function isDomainShared(context: GraphContext): boolean {
  return context.shared_with?.includes(`*@${myDomain.value}`) ?? false;
}

async function quickShare(email: string) {
  const contextId = shared.value.id;

  try {
    // Keep the modal open so the new entry shows in the shared list
    await contextsStore.shareContext(contextId, email, 'read');
  } catch (e) {
    console.error('Failed to share context:', e);
    toast.error(getErrorMessage(e, 'Failed to share context'));
  }
}
</script>

<template>
  <div class="modal-overlay" @click.self="emit('close')">
    <div class="modal share-modal">
      <div class="modal-header">
        <h2>Share "{{ context.title }}"</h2>
        <button class="modal-close" @click="emit('close')">&times;</button>
      </div>

      <div v-if="shared.shared_with?.length" class="shared-list">
        <h4>Currently shared with:</h4>
        <ul>
          <li v-for="email in shared.shared_with" :key="email">
            <span class="shared-email">
              <span v-if="shareKind(email) === 'public'" class="badge badge-public">Public</span>
              <span v-else-if="shareKind(email) === 'domain'" class="badge badge-domain">Domain</span>
              <span v-else-if="shareKind(email) === 'group'" class="badge badge-group">Group</span>
              {{ shareLabel(email, nameOf, shareableGroupsState) }}
            </span>
            <button class="btn-remove" @click="unshare(shared.id, email)">&times;</button>
          </li>
        </ul>
      </div>

      <div class="quick-share">
        <button
          v-if="!isPublic(shared)"
          type="button"
          class="btn btn-outline"
          data-testid="make-public-btn"
          @click="quickShare(PUBLIC_SHARE_EMAIL)"
        >
          Make public (read-only for everyone)
        </button>
        <p v-else class="form-hint">
          This context is public — anyone can view it. Remove "Everyone (public)" above to unpublish.
        </p>
        <template v-if="canShareWithMyDomain">
          <button
            v-if="!isDomainShared(shared)"
            type="button"
            class="btn btn-outline"
            data-testid="share-domain-btn"
            @click="quickShare(`*@${myDomain}`)"
          >
            Share with my domain (*@{{ myDomain }})
          </button>
          <p v-else class="form-hint">
            Shared with everyone at @{{ myDomain }}.
          </p>
        </template>
      </div>

      <form @submit.prevent="share">
        <fieldset v-if="shareableGroups.length" class="form-group share-kind" data-testid="share-kind">
          <legend>Share with</legend>
          <label><input v-model="shareForm.kind" type="radio" value="person" /> A person</label>
          <label><input v-model="shareForm.kind" type="radio" value="group" /> A group</label>
        </fieldset>
        <p v-else-if="shareableGroupsState === 'failed'" class="form-hint">
          Groups could not be loaded; you can still share with a person.
        </p>

        <div v-if="shareForm.kind === 'group'" class="form-group">
          <label>Group</label>
          <select v-model="shareForm.groupId" class="form-control" data-testid="share-group" required>
            <option value="" disabled>Choose a group…</option>
            <option v-for="g in shareableGroups" :key="g.id" :value="g.id" :title="g.description ?? ''">{{ g.name }}</option>
          </select>
          <p class="form-hint">Everyone in the group gets this access; membership is managed by an admin.</p>
        </div>

        <div v-else class="form-group">
          <label>Email</label>
          <input
            v-model="shareForm.email"
            type="text"
            class="form-control"
            :placeholder="allowedShareDomains.length ? 'user@example.com or *@domain.com' : 'user@example.com'"
            required
          />
          <p v-if="allowedShareDomains.length" class="form-hint">
            Wildcard sharing available for: {{ allowedShareDomains.map(d => `*@${d}`).join(', ') }}
          </p>
        </div>

        <div class="form-group">
          <label>Permission</label>
          <select v-model="shareForm.permission" class="form-control" data-testid="share-permission">
            <option value="read">Read only</option>
            <option value="write">Read & Write</option>
          </select>
        </div>

        <div class="modal-footer">
          <button type="button" class="btn btn-outline" @click="emit('close')">
            Cancel
          </button>
          <button type="submit" class="btn btn-primary">
            Share
          </button>
        </div>
      </form>
    </div>
  </div>
</template>

<style scoped>
.badge {
  display: inline-block;
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 11px;
  margin-left: 8px;
}

.badge-domain {
  background: var(--primary-color, #4a90d9);
  color: white;
  margin-right: 4px;
}

.badge-public {
  background: #2e7d32;
  color: white;
  margin-right: 4px;
}

.badge-group {
  background: #6a1b9a;
  color: white;
  margin-right: 4px;
}

.share-kind {
  display: flex;
  gap: 16px;
  margin: 0;
  padding: 0;
  border: none;
}

.share-kind legend {
  padding: 0;
  margin-bottom: 6px;
  font-weight: 600;
}

.share-kind label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-weight: normal;
  cursor: pointer;
}

.share-modal {
  max-width: 400px;
}

.quick-share {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 16px;
}

.shared-list {
  margin-bottom: 16px;
  padding: 12px;
  background: var(--bg-secondary, #f5f5f5);
  border-radius: 4px;
}

.shared-list h4 {
  margin: 0 0 8px 0;
  font-size: 14px;
}

.shared-list ul {
  list-style: none;
  padding: 0;
  margin: 0;
}

.shared-list li {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 13px;
  color: var(--text-muted);
  padding: 4px 0;
}

.shared-email {
  display: flex;
  align-items: center;
}

.btn-remove {
  background: none;
  border: none;
  font-size: 18px;
  cursor: pointer;
  color: var(--text-muted);
  padding: 0 4px;
}

.btn-remove:hover {
  color: var(--danger-color, #f44336);
}

.form-hint {
  margin-top: 4px;
  font-size: 12px;
  color: var(--text-muted);
}
</style>
