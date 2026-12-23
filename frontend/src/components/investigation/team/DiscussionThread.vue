<script setup lang="ts">
/**
 * One discussion, to be read: the sides next to each other when there are any, then each
 * message under the one it answers, and the answer box always in view. An answer does not
 * close a question: whoever asked does, or a person. Words an agent relayed for someone wait
 * for that person. When it is about a suggestion the person decides here; both choices look
 * the same, the screen does not lean on one.
 */
import { computed, nextTick, ref, watch } from 'vue';
import { useAuthStore } from '@/stores/auth';
import { useCaseTeamStore } from '@/stores/caseTeam';
import { useInvestigationStore } from '@/stores/investigation';
import { useToast } from '@/composables/useToast';
import { personLabel } from '@/utils/caseAuthor';
import { getErrorMessage } from '@/utils/errorMessage';
import { formatDate, formatRelative } from '@/utils/format';
import { commentTree, positionsOn, samePerson, threadTitle, turnLabel } from '@/utils/caseTeam';
import { api } from '@/services/api';
import { downloadBlob } from '@/utils/portableExport';
import AuthorAvatar from './AuthorAvatar.vue';
import AuthorTag from './AuthorTag.vue';
import StanceTag from './StanceTag.vue';
import type { CaseMessage, CaseThread, PostMessageRequest } from '@/types/caseTeam';

const props = defineProps<{ thread: CaseThread; canWrite: boolean; about: string }>();
const emit = defineEmits<{ close: []; 'select-item': [id: string]; 'focus-entity': [id: string] }>();

const team = useCaseTeamStore();
const store = useInvestigationStore();
const auth = useAuthStore();
const toast = useToast();

const turn = computed(() => turnLabel(props.thread, auth.email));
const TONES = { you: 'ask', waiting: 'work', stale: 'old', open: '', closed: 'agree' } as const;
const comments = computed(() => commentTree(props.thread.messages));
const byId = computed(() => new Map(props.thread.messages.map((m) => [m.id, m])));

const item = computed(() => store.items.find((i) => i.id === props.thread.target) ?? null);
const note = computed(() => store.annotations.find((a) => a.id === props.thread.target) ?? null);
/** The suggestion it argues about, while nobody decided it. */
const suggestion = computed(() => (note.value?.status === 'suggested' ? note.value : null));
const isSame = computed(() => suggestion.value?.kind === 'same_as');
const entity = computed(() => {
  const id = note.value?.targets[0] ?? props.thread.target;
  return id && store.unified.nodes.some((n) => n.node_id === id) ? id : null;
});

const positions = computed(() => (props.thread.target ? positionsOn(team.threads, props.thread.target, item.value?.current_version) : []));
const agree = computed(() => positions.value.filter((p) => p.stance === 'agree'));
const disagree = computed(() => positions.value.filter((p) => p.stance === 'disagree'));
/** The sides are worth their room when there is a suggestion to decide or someone else's position to weigh: not to repeat the message right under them. */
const showSides = computed(() => !!maker.value && (!!suggestion.value || (disagree.value.length > 0 && positions.value.some((p) => p.id !== props.thread.id))));
/** Whoever wrote or suggested the thing is on its side without having to say so. */
const maker = computed(() => {
  if (note.value) return { author: note.value, says: note.value.reason ?? 'suggested it' };
  const v = item.value?.latest;
  return v ? { author: { author_kind: v.author_kind, author_email: v.created_by, agent_name: v.agent_name }, says: `wrote v${v.version}` } : null;
});

const label = (m: { author_kind: string; agent_name?: string | null; author_email: string }) => (m.author_kind === 'agent' ? m.agent_name ?? 'agent' : personLabel(m.author_email, auth.email));
const stanceText = (m: CaseMessage) => `${m.stance === 'agree' ? 'agrees' : 'disagrees'}${m.item_version ? ` with v${m.item_version}` : ''}`;

const busy = ref(false);
const text = ref('');
const to = ref('');
const replyTo = ref<string | null>(null);
const box = ref<HTMLTextAreaElement | null>(null);
const scroller = ref<HTMLElement | null>(null);
const agentNames = computed(() => [...new Set(team.summary.agents.map((a) => a.name).filter((n): n is string => !!n))]);
watch(() => props.thread.id, () => { text.value = ''; to.value = ''; replyTo.value = null; });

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
async function post(body: Omit<PostMessageRequest, 'reply_to'>) {
  const before = new Set(props.thread.messages.map((m) => m.id));
  if (!(await act(() => team.post({ ...body, reply_to: replyTo.value ?? props.thread.id }), 'Could not send the message'))) return;
  text.value = '';
  to.value = '';
  replyTo.value = null;
  await nextTick();
  const added = props.thread.messages.find((m) => !before.has(m.id));
  if (added) scroller.value?.querySelector(`[data-message="${added.id}"]`)?.scrollIntoView?.({ block: 'center', behavior: 'smooth' });
}
const send = () => text.value.trim() && post({ text: text.value.trim(), ...(to.value ? { to: to.value } : {}) });
function answer(m: CaseMessage) {
  replyTo.value = m.id === props.thread.id ? null : m.id;
  void nextTick(() => box.value?.focus());
}
const download = () =>
  act(async () => {
    const { blob, filename } = await api.downloadDiscussions(store.current!.id, 'md', props.thread.id);
    downloadBlob(filename, blob);
  }, 'Could not download the discussion');
const decide = (status: 'confirmed' | 'rejected') => act(() => store.setAnnotationStatus(suggestion.value!.id, status), 'Could not decide the suggestion');
</script>

<template>
  <div class="discussion" :data-testid="`thread-${thread.id}`">
    <header class="bar">
      <button class="ct-link" data-testid="discussion-back" @click="emit('close')">← Discussions</button>
      <span class="spacer"></span>
      <span class="ct-tag" :class="TONES[turn.tone]" data-testid="thread-turn">{{ turn.text }}</span>
      <button class="ct-link" title="Download this discussion as Markdown" data-testid="thread-download" @click="download">Download</button>
      <button v-if="turn.tone === 'stale' && canWrite" class="btn btn-outline btn-sm" :disabled="busy" data-testid="thread-pass-on" @click="post({ text: 'Can another agent take this?', to: 'agents' })">Give to another agent</button>
      <button v-if="canWrite && !suggestion" class="btn btn-outline btn-sm" :disabled="busy" data-testid="thread-state" @click="act(() => team.setState(thread, thread.state === 'open' ? 'resolved' : 'open'), 'Could not change the discussion')">
        {{ thread.state === 'open' ? 'Close discussion' : 'Open again' }}
      </button>
    </header>

    <div ref="scroller" class="scroll">
      <article class="column">
        <p class="ct-row about">
          <span class="ct-muted">About</span> <strong>{{ about }}</strong>
          <button v-if="item" class="ct-link" data-testid="thread-open-item" @click="emit('select-item', item.id)">Open it beside this</button>
          <button v-if="entity" class="ct-link" data-testid="thread-show-entity" @click="emit('focus-entity', entity)">Show on the canvas</button>
        </p>
        <h2 data-testid="discussion-title">{{ threadTitle(thread) }}</h2>

        <div v-if="maker && showSides" class="sides" data-testid="discussion-sides">
          <div class="side">
            <span class="ct-tag agree">For</span>
            <p><AuthorTag :author="maker.author" /> {{ maker.says }}</p>
            <p v-for="p in agree" :key="p.id"><AuthorTag :author="p" /> {{ p.text }}</p>
            <p v-if="samePerson([maker.author, ...agree], auth.email)" class="ct-muted">{{ samePerson([maker.author, ...agree], auth.email) }}</p>
          </div>
          <div class="side">
            <span class="ct-tag disagree">Against</span>
            <p v-for="p in disagree" :key="p.id"><AuthorTag :author="p" /> <span class="clamp">{{ p.text }}</span></p>
            <p v-if="!disagree.length" class="ct-muted">Nobody.</p>
          </div>
          <div v-if="suggestion && canWrite" class="ct-row decide" data-testid="thread-decide">
            <strong>You decide:</strong>
            <button class="btn btn-outline btn-sm" :disabled="busy" data-testid="thread-confirm" @click="decide('confirmed')">{{ isSame ? 'Same entity' : 'Confirm it' }}</button>
            <button class="btn btn-outline btn-sm" :disabled="busy" data-testid="thread-reject" @click="decide('rejected')">{{ isSame ? 'Different entities' : 'Reject it' }}</button>
          </div>
        </div>

        <ol class="ct-list">
          <li
            v-for="c in comments"
            :key="c.message.id"
            class="comment"
            :class="{ me: c.message.author_kind === 'human' && c.message.author_email === auth.email, pending: c.message.status === 'suggested', target: replyTo === c.message.id }"
            :style="{ marginLeft: `${c.depth * 24}px` }"
            :data-message="c.message.id"
            :data-testid="`message-${c.message.id}`"
          >
            <div class="ct-row">
              <AuthorAvatar :author="c.message" />
              <AuthorTag :author="c.message" :short="c.message.relayed" plain />
              <span v-if="c.message.relayed" class="ct-tag">relayed for {{ personLabel(c.message.author_email, auth.email) }}</span>
              <StanceTag v-if="c.message.stance" :stance="c.message.stance" :label="stanceText(c.message)" />
              <span v-if="c.depth === 4 && byId.get(c.message.parent ?? '')" class="ct-muted">to {{ label(byId.get(c.message.parent!)!) }}</span>
              <span v-else-if="c.message.to_kind" class="ct-muted">asks {{ c.message.to === auth.email ? 'you' : c.message.to ?? 'any agent' }}</span>
              <span class="ct-muted" :title="formatDate(c.message.at)">{{ formatRelative(c.message.at) }}</span>
              <button v-if="canWrite && c.message.status !== 'suggested'" class="ct-link reply" :aria-label="`Reply to ${label(c.message)}`" :data-testid="`reply-to-${c.message.id}`" @click="answer(c.message)">Reply</button>
            </div>
            <p class="text">{{ c.message.text }}</p>
            <div v-if="c.message.status === 'suggested'" class="ct-row">
              <template v-if="c.message.author_email === auth.email">
                <span class="ct-muted">Did you say this?</span>
                <button class="btn btn-outline btn-sm" :disabled="busy" data-testid="relay-confirm" @click="act(() => store.setAnnotationStatus(c.message.id, 'confirmed'), 'Could not confirm')">Yes</button>
                <button class="btn btn-outline btn-sm" :disabled="busy" data-testid="relay-reject" @click="act(() => store.setAnnotationStatus(c.message.id, 'rejected'), 'Could not reject')">No</button>
              </template>
              <span v-else class="ct-muted">waiting for {{ c.message.author_email }} to confirm</span>
            </div>
          </li>
        </ol>
      </article>
    </div>

    <form v-if="canWrite" class="composer" @submit.prevent="send">
      <div class="column">
        <p v-if="replyTo && byId.get(replyTo)" class="ct-muted" data-testid="replying-to">Replying to {{ label(byId.get(replyTo)!) }} <button type="button" class="ct-link" @click="replyTo = null">cancel</button></p>
        <div class="inputs">
          <textarea ref="box" v-model="text" rows="2" class="form-control" maxlength="4000" placeholder="Reply…" aria-label="Reply" data-testid="thread-reply" @keydown.ctrl.enter.prevent="send" @keydown.meta.enter.prevent="send"></textarea>
          <select v-if="agentNames.length" v-model="to" class="form-control to" aria-label="Whose turn it is next" data-testid="thread-to">
            <option value="">{{ replyTo && byId.get(replyTo) ? `to ${label(byId.get(replyTo)!)}` : 'to whoever asked' }}</option>
            <option v-for="n in agentNames" :key="n" :value="n">to {{ n }}</option>
            <option value="agents">to any agent</option>
          </select>
          <button type="submit" class="btn btn-primary" :disabled="busy || !text.trim()" data-testid="thread-send">Send</button>
        </div>
      </div>
    </form>
  </div>
</template>

<style scoped>
.discussion { display: flex; flex: 1; flex-direction: column; min-height: 0; background: var(--color-surface); }
.bar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 8px 16px; border-bottom: 1px solid var(--border-color); }
.spacer { flex: 1; }
.scroll { flex: 1; min-height: 0; overflow-y: auto; padding: 14px 20px 20px; }
.column { width: 100%; max-width: 760px; margin: 0 auto; }
.about { margin: 0; }
h2 { margin: 2px 0 10px; font-size: 20px; line-height: 1.3; overflow-wrap: anywhere; }
.sides { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 8px; }
.side { padding: 8px 12px; border: 1px solid var(--border-color); border-radius: var(--radius-md); background: var(--color-bg-subtle); min-width: 0; }
.side p { margin: 4px 0 0; font-size: 13px; }
.side :deep(.ct-author) { vertical-align: bottom; }
.clamp { display: -webkit-box; overflow: hidden; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.decide { grid-column: 1 / -1; }
.comment { margin-top: 10px; padding: 2px 8px 4px 12px; border-left: 2px solid var(--border-color); }
.comment.me { border-left-color: var(--color-primary); }
.comment.pending { border-left: 2px dashed var(--color-suggested-fg); }
.comment.target { background: var(--color-primary-subtle); }
.reply { margin-left: auto; }
.text { margin: 2px 0 0; font-size: 14px; line-height: 1.5; white-space: pre-wrap; overflow-wrap: anywhere; }
.composer { padding: 10px 20px; border-top: 1px solid var(--border-color); }
.composer .ct-muted { margin-bottom: 4px; }
.inputs { display: flex; align-items: flex-end; gap: 8px; }
.inputs textarea { flex: 1; min-width: 0; resize: vertical; }
.to { width: auto; max-width: 170px; }
@container board (max-width: 560px) { .sides { grid-template-columns: 1fr; } .inputs { flex-wrap: wrap; } .inputs textarea { flex-basis: 100%; } }
</style>
