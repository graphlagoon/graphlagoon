<script setup lang="ts">
/** The case's threads: open first, on the left; the picked one, with its argument, on the right. */
import { computed, ref } from 'vue';
import { useAuthStore } from '@/stores/auth';
import { useCaseTeamStore } from '@/stores/caseTeam';
import { useInvestigationStore } from '@/stores/investigation';
import { useCaseAnalyses } from '@/composables/useCaseAnalyses';
import { useToast } from '@/composables/useToast';
import { describeAnnotation } from '@/utils/investigationEvents';
import { getErrorMessage } from '@/utils/errorMessage';
import { authorText } from '@/utils/caseAuthor';
import { turnLabel } from '@/utils/caseTeam';
import MessageThread from './MessageThread.vue';
import AuthorTag from './AuthorTag.vue';
import StanceTag from './StanceTag.vue';
import type { CaseThread } from '@/types/caseTeam';

const emit = defineEmits<{ 'select-item': [id: string]; 'focus-entity': [id: string] }>();
const team = useCaseTeamStore();
const store = useInvestigationStore();
const auth = useAuthStore();
const toast = useToast();
const { nameOf } = useCaseAnalyses();
const canWrite = computed(() => !!store.current?.has_write_access);

type Filter = 'open' | 'you' | 'closed';
const filter = ref<Filter>('open');
const agent = ref('');
const forMe = (t: CaseThread) => turnLabel(t, auth.email).tone === 'you' || t.messages.some((m) => m.status === 'suggested' && m.author_email === auth.email);
const count = computed(() => ({ open: team.openThreads.length, you: team.threads.filter(forMe).length, closed: team.threads.length - team.openThreads.length }));
const agents = computed(() => [...new Set(team.threads.flatMap((t) => t.messages.map((m) => m.agent_name)).filter((n): n is string => !!n))].sort());
const shown = computed(() =>
  team.threads
    .filter((t) => (filter.value === 'open' ? t.state === 'open' : filter.value === 'you' ? forMe(t) : t.state === 'resolved'))
    .filter((t) => !agent.value || t.messages.some((m) => m.agent_name === agent.value)),
);
/** A thread opened from elsewhere stays shown whatever the filter. */
const picked = computed(() => team.threads.find((t) => t.id === team.openThreadId) ?? shown.value[0] ?? null);

function about(t: CaseThread): string {
  if (!t.target) return 'the case';
  const item = store.items.find((i) => i.id === t.target) ?? store.removedItems.find((i) => i.id === t.target);
  if (item) return `${item.title}${t.messages[0].item_version ? ` v${t.messages[0].item_version}` : ''}`;
  const note = store.annotations.find((a) => a.id === t.target);
  return note ? describeAnnotation(note.kind, note as unknown as Record<string, unknown>, nameOf) : nameOf(t.target);
}
const note = computed(() => store.annotations.find((a) => a.id === picked.value?.target) ?? null);
/** What others said about the same thing in their own threads: an argument is read in one place. */
const others = computed(() => (picked.value?.target ? team.threads.filter((t) => t.id !== picked.value!.id && t.target === picked.value!.target && t.messages[0].stance) : []));
const entity = computed(() => {
  const id = note.value?.targets[0] ?? picked.value?.target;
  return id && store.unified.nodes.some((n) => n.node_id === id) ? id : null;
});
const pickedItem = computed(() => store.items.find((i) => i.id === picked.value?.target) ?? null);

const writing = ref(false);
const text = ref('');
const to = ref('agents');
async function start() {
  try {
    const t = await team.post({ text: text.value.trim(), ...(to.value ? { to: to.value } : {}) });
    writing.value = false;
    text.value = '';
    filter.value = 'open';
    team.openThreadId = t.id;
  } catch (e) {
    toast.error(getErrorMessage(e, 'Could not send the message'));
  }
}
const summaryAgents = computed(() => [...new Set(team.summary.agents.map((a) => a.name).filter((n): n is string => !!n))]);
</script>

<template>
  <div class="panel" data-testid="messages-panel">
    <div class="list">
      <div class="ct-row filters">
        <button v-for="f in (['open', 'you', 'closed'] as Filter[])" :key="f" class="pill" :class="{ on: filter === f }" :aria-pressed="filter === f" :data-testid="`messages-${f}`" @click="filter = f; team.openThreadId = null">
          {{ f === 'open' ? 'Open' : f === 'you' ? 'For you' : 'Closed' }} · {{ count[f] }}
        </button>
        <select v-if="agents.length > 1" v-model="agent" class="pill" aria-label="Agent" data-testid="messages-agent">
          <option value="">All agents</option>
          <option v-for="n in agents" :key="n" :value="n">{{ n }}</option>
        </select>
        <button v-if="canWrite" class="btn btn-outline btn-sm" data-testid="messages-new" @click="writing = !writing">New</button>
      </div>
      <ul class="ct-list">
        <li v-for="t in shown" :key="t.id">
          <button class="row" :class="{ on: picked?.id === t.id }" :data-testid="`thread-row-${t.id}`" @click="team.openThreadId = t.id; writing = false">
            <span class="ct-row"><StanceTag v-if="t.messages[0].stance" :stance="t.messages[0].stance" /><strong :title="t.messages[0].text">{{ t.messages[0].text }}</strong></span>
            <span class="ct-muted">{{ about(t) }} · {{ authorText(t.messages[0], auth.email) }} · {{ turnLabel(t, auth.email).text }}</span>
          </button>
        </li>
        <li v-if="!shown.length" class="ct-muted none">{{ filter === 'you' ? 'Nothing waits for you.' : filter === 'open' ? 'Nothing open.' : 'Nothing closed yet.' }}</li>
      </ul>
    </div>
    <div class="reader">
      <form v-if="writing" class="new" data-testid="messages-form" @submit.prevent="start">
        <textarea v-model="text" rows="3" class="form-control" maxlength="4000" placeholder="Ask something about the case…" aria-label="Message" data-testid="messages-text"></textarea>
        <div class="ct-row">
          <select v-model="to" class="form-control to" aria-label="To" data-testid="messages-to">
            <option value="agents">to any agent</option>
            <option v-for="n in summaryAgents" :key="n" :value="n">to {{ n }}</option>
            <option value="">to everyone on the case</option>
          </select>
          <button type="submit" class="btn btn-primary btn-sm" :disabled="!text.trim()" data-testid="messages-send">Send</button>
          <span class="ct-muted">Agents read it the next time they open the case. To ask for work, add a task.</span>
        </div>
      </form>
      <template v-else-if="picked">
        <div class="ct-row">
          <strong>{{ about(picked) }}</strong>
          <button v-if="pickedItem" class="ct-link" data-testid="thread-open-item" @click="emit('select-item', pickedItem.id)">Open the item</button>
          <button v-if="entity" class="ct-link" data-testid="thread-show-entity" @click="emit('focus-entity', entity)">Show on the canvas</button>
        </div>
        <p v-if="note" class="claim"><AuthorTag :author="note" /> suggested it<template v-if="note.reason">: {{ note.reason }}</template></p>
        <p v-for="o in others" :key="o.id" class="claim"><AuthorTag :author="o.messages[0]" /> <StanceTag :stance="o.messages[0].stance!" /> {{ o.messages[0].text }}</p>
        <MessageThread :key="picked.id" :thread="picked" :can-write="canWrite" />
      </template>
    </div>
  </div>
</template>

<style scoped>
.panel { display: grid; grid-template-columns: minmax(260px, 400px) minmax(0, 1fr); min-height: 230px; }
.list { border-right: 1px solid var(--border-color); }
.filters { padding: 6px 12px; }
.pill { padding: 2px 8px; border: 1px solid var(--border-color); border-radius: var(--radius-pill); background: none; font: inherit; font-size: 12px; cursor: pointer; }
.pill.on { border-color: var(--color-primary); color: var(--color-primary); font-weight: 600; }
.row { display: flex; flex-direction: column; gap: 2px; width: 100%; padding: 7px 12px; border: 0; border-top: 1px solid var(--color-border-subtle); background: none; font: inherit; text-align: left; color: inherit; cursor: pointer; }
.row strong { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.row .ct-row { flex-wrap: nowrap; width: 100%; min-width: 0; }
.row.on, .row:hover { background: var(--color-primary-subtle); }
.none { padding: 8px 12px; }
.reader { display: flex; flex-direction: column; gap: 8px; padding: 10px 16px; min-width: 0; }
.claim { margin: 0; }
.claim :deep(.ct-author) { vertical-align: bottom; }
.new { display: flex; flex-direction: column; gap: 8px; }
.to { width: auto; }
@media (max-width: 900px) { .panel { grid-template-columns: 1fr; } .list { border-right: 0; border-bottom: 1px solid var(--border-color); } }
</style>
