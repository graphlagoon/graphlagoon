<script setup lang="ts">
/**
 * An item's life in one line, newest first: versions and what each was made from, positions
 * and messages, pins and decisions. Above it, what to know before trusting it: who agrees
 * with this version, what is still asked about it or its sources, what is out of date.
 */
import { computed, ref, watch } from 'vue';
import { CircleHelp, Clock } from 'lucide-vue-next';
import { api } from '@/services/api';
import { useAuthStore } from '@/stores/auth';
import { useCaseTeamStore } from '@/stores/caseTeam';
import { useInvestigationStore } from '@/stores/investigation';
import { useItemViewerStore } from '@/stores/itemViewer';
import { useToast } from '@/composables/useToast';
import { getErrorMessage } from '@/utils/errorMessage';
import { formatDate } from '@/utils/format';
import { samePerson, turnLabel } from '@/utils/caseTeam';
import AuthorTag from './AuthorTag.vue';
import StanceTag from './StanceTag.vue';
import type { HistoryEntry, ItemHistory, MessageAuthor, Stance } from '@/types/caseTeam';
import type { CaseItem } from '@/types/investigation';

const props = defineProps<{ item: CaseItem; canEdit: boolean }>();
const emit = defineEmits<{ 'select-item': [id: string]; 'open-thread': [id: string] }>();

const store = useInvestigationStore();
const team = useCaseTeamStore();
const viewer = useItemViewerStore();
const auth = useAuthStore();
const toast = useToast();

const history = ref<ItemHistory | null>(null);
const failed = ref<string | null>(null);
async function load() {
  const [caseId, itemId] = [store.current?.id, props.item.id];
  if (!caseId) return;
  try {
    const found = await api.getCaseItemHistory(caseId, itemId);
    if (itemId === props.item.id) {
      history.value = found;
      failed.value = null;
    }
  } catch (e) {
    failed.value = getErrorMessage(e, 'Could not load the history');
  }
}
watch([() => props.item.id, () => team.lastEventId], load, { immediate: true });

const byStance = (s: Stance) => (history.value?.positions ?? []).filter((p) => p.stance === s);
const agree = computed(() => byStance('agree'));
const disagree = computed(() => byStance('disagree'));
const author = (e: HistoryEntry) => e as MessageAuthor;
const canWrite = computed(() => !!store.current?.has_write_access);

const text = ref('');
const busy = ref(false);
async function act(action: () => Promise<unknown>, fallback: string) {
  busy.value = true;
  try {
    await action();
    return true;
  } catch (e) {
    toast.error(getErrorMessage(e, fallback));
    return false;
  } finally {
    busy.value = false;
  }
}
async function comment(stance?: Stance) {
  if (!text.value.trim()) return;
  if (await act(() => team.post({ text: text.value.trim(), target: props.item.id, ...(stance ? { stance, ...(history.value?.current_version ? { item_version: history.value.current_version } : {}) } : {}) }), 'Could not send the message')) text.value = '';
}
const redo = () =>
  act(async () => {
    const who = props.item.latest?.agent_name;
    const moved = history.value!.outdated_sources.map((s) => `${s.title} is now v${s.current_version}`).join('; ');
    await store.addTask({ title: `Redo “${props.item.title}”: ${moved}`.slice(0, 250), assignee_kind: 'agent', ...(who ? { agent_name: who } : {}) }, [props.item.id]);
    toast.success(`Asked ${who ?? 'the agents'}: they see it the next time they open the case`);
  }, 'Could not ask an agent');
</script>

<template>
  <section class="history" data-testid="item-history">
    <p v-if="failed" class="ct-muted">{{ failed }} <button class="ct-link" @click="load">Retry</button></p>
    <template v-if="history">
      <div v-if="agree.length || disagree.length" class="ct-row" data-testid="item-positions">
        <StanceTag v-if="agree.length" stance="agree" :label="`${agree.length} agree${agree.length === 1 ? 's' : ''} with v${history.current_version}`" />
        <span v-if="samePerson(agree, auth.email)" class="ct-muted">{{ samePerson(agree, auth.email) }}</span>
        <StanceTag v-if="disagree.length" stance="disagree" :label="`${disagree.length} disagree${disagree.length === 1 ? 's' : ''} with v${history.current_version}`" />
      </div>
      <div v-for="q in history.open_questions" :key="q.thread_id" class="ct-row" data-testid="item-open-question">
        <span class="ct-tag ask"><CircleHelp :size="12" aria-hidden="true" />open question</span>
        <button class="ct-link" @click="emit('open-thread', q.thread_id)">{{ q.text }}</button>
        <span v-if="q.item_id !== item.id" class="ct-muted">on {{ q.title }}, which this uses</span>
      </div>

      <div v-if="history.outdated_sources.length" class="outdated" data-testid="item-outdated">
        <div class="ct-row"><span class="ct-tag old"><Clock :size="12" aria-hidden="true" />Out of date</span></div>
        <p v-for="s in history.outdated_sources" :key="s.item_id">
          Made from <strong>{{ s.title }} v{{ s.version }}</strong>, now at v{{ s.current_version }}.
          <button class="ct-link" data-testid="outdated-see" @click="viewer.open(s.item_id)">See {{ s.title }}</button>
        </p>
        <div v-if="canEdit" class="ct-row">
          <span v-if="team.redoTask(item.id)" class="ct-muted">An agent was asked to redo it.</span>
          <button v-else class="btn btn-outline btn-sm" :disabled="busy" data-testid="outdated-redo" @click="redo">Ask an agent to redo</button>
          <button class="btn btn-outline btn-sm" :disabled="busy" title="Records that you checked it against the newer version" data-testid="outdated-valid" @click="act(() => team.stillValid(item.id, history!.outdated_sources.map((s) => ({ item_id: s.item_id, version: s.current_version }))), 'Could not record it')">Still valid</button>
        </div>
      </div>

      <div v-if="history.based_on.length || history.used_by.length" class="links" data-testid="item-links">
        <p v-if="history.based_on.length"><span class="ct-muted">Based on</span> <template v-for="(s, i) in history.based_on" :key="s.item_id"><template v-if="i">, </template><button class="ct-link" @click="emit('select-item', s.item_id)">{{ s.title }}{{ s.version ? ` v${s.version}` : '' }}</button></template></p>
        <p v-if="history.used_by.length"><span class="ct-muted">Used by</span> <template v-for="(u, i) in history.used_by" :key="u.item_id"><template v-if="i">, </template><button class="ct-link" @click="emit('select-item', u.item_id)">{{ u.title }} v{{ u.version }}</button><span v-if="u.outdated" class="ct-muted"> (uses v{{ u.uses_version }})</span></template></p>
        <button class="ct-link" data-testid="item-see-origin" @click="viewer.close(); team.originOpen = true">See where everything came from</button>
      </div>

      <h4 class="ct-head">History</h4>
      <ol class="ct-list line">
        <li v-for="(e, i) in history.entries" :key="i" :class="{ version: e.type === 'version' }" :data-testid="`history-${e.type}`">
          <template v-if="e.type === 'version'">
            <div class="ct-row"><button class="ct-link title" title="Open this version" @click="viewer.open(item.id, e.version === history.current_version ? null : e.version)">v{{ e.version }}</button><AuthorTag :author="author(e)" /><span class="ct-muted">{{ formatDate(e.at) }}</span></div>
            <p v-if="e.based_on?.length" class="ct-muted">Based on {{ e.based_on.map((s) => (s.version ? `${s.title} v${s.version}` : s.title)).join(', ') }}</p>
          </template>
          <template v-else-if="e.type === 'thread'">
            <div class="ct-row">
              <AuthorTag :author="e.thread!.messages[0]" />
              <StanceTag v-if="e.thread!.messages[0].stance" :stance="e.thread!.messages[0].stance" :label="`${e.thread!.messages[0].stance === 'agree' ? 'agrees' : 'disagrees'}${e.thread!.messages[0].item_version ? ` with v${e.thread!.messages[0].item_version}` : ''}`" />
              <span class="ct-muted">{{ formatDate(e.at) }}</span>
            </div>
            <p class="said">{{ e.thread!.messages[0].text }}</p>
            <button class="ct-link" data-testid="history-open-thread" @click="emit('open-thread', e.thread!.id)">{{ e.thread!.messages.length > 1 ? `${e.thread!.messages.length - 1} ${e.thread!.messages.length === 2 ? 'reply' : 'replies'}` : 'Reply' }}<template v-if="turnLabel(e.thread!, auth.email).tone !== 'closed'"> · {{ turnLabel(e.thread!, auth.email).text }}</template></button>
          </template>
          <div v-else class="ct-row">
            <span>{{ e.type === 'pinned' ? `v${e.version} pinned as ${store.evidenceLabel(item.id, e.version!)}` : e.type === 'decision' ? `v${e.version} used in ${e.label}` : e.type === 'sources_checked' ? 'Checked against its newer sources: still valid' : e.type }}</span>
            <AuthorTag :author="author(e)" /><span class="ct-muted">{{ formatDate(e.at) }}</span>
          </div>
        </li>
        <li v-if="!history.entries.length" class="ct-muted">Nothing recorded yet.</li>
      </ol>

      <form v-if="canWrite" class="comment" data-testid="item-comment-form" @submit.prevent="comment()">
        <textarea v-model="text" rows="2" class="form-control" maxlength="4000" :placeholder="`Say something about ${history.current_version ? `v${history.current_version}` : 'it'}…`" :aria-label="`Message about ${item.title}`" data-testid="item-comment"></textarea>
        <div class="ct-row">
          <button type="submit" class="btn btn-outline btn-sm" :disabled="busy || !text.trim()" data-testid="item-comment-send">Send</button>
          <button type="button" class="btn btn-outline btn-sm" :disabled="busy || !text.trim()" title="Says you disagree with this version, with the text as the reason" data-testid="item-disagree" @click="comment('disagree')">Disagree</button>
        </div>
      </form>
    </template>
  </section>
</template>

<style scoped>
.history { display: flex; flex-direction: column; gap: 8px; margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--color-border-subtle); }
.outdated { padding: 8px 10px; border: 1px dashed var(--color-suggested-fg); border-radius: var(--radius-md); }
.outdated p { margin: 4px 0; }
.links p { margin: 0 0 2px; }
.line li { position: relative; margin-left: 5px; padding: 0 0 12px 16px; border-left: 2px solid var(--border-color); }
.line li:last-child { border-left-color: transparent; padding-bottom: 0; }
.line li::before { content: ''; position: absolute; left: -7px; top: 4px; width: 12px; height: 12px; box-sizing: border-box; border: 2px solid var(--color-text-muted); border-radius: 50%; background: var(--color-surface); }
.line li.version::before { border-color: var(--color-primary); background: var(--color-primary); }
.said { display: -webkit-box; overflow: hidden; margin: 2px 0; -webkit-line-clamp: 3; -webkit-box-orient: vertical; }
.comment { display: flex; flex-direction: column; gap: 6px; }
</style>
