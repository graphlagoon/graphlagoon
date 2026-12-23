<script setup lang="ts">
/**
 * One thread: what was said, by whom and for whom, whose turn it is, and the answer box.
 * An answer does not close a question: whoever asked does (or a person). Words an agent
 * relayed for someone wait for that person. When the thread is about a suggestion, the
 * person decides it here; both choices look the same, the screen does not lean on one.
 */
import { computed, ref } from 'vue';
import { useAuthStore } from '@/stores/auth';
import { useCaseTeamStore } from '@/stores/caseTeam';
import { useInvestigationStore } from '@/stores/investigation';
import { useToast } from '@/composables/useToast';
import { getErrorMessage } from '@/utils/errorMessage';
import { formatDate } from '@/utils/format';
import { turnLabel } from '@/utils/caseTeam';
import AuthorTag from './AuthorTag.vue';
import StanceTag from './StanceTag.vue';
import type { CaseThread, PostMessageRequest } from '@/types/caseTeam';

const props = defineProps<{ thread: CaseThread; canWrite: boolean; compact?: boolean }>();

const team = useCaseTeamStore();
const store = useInvestigationStore();
const auth = useAuthStore();
const toast = useToast();
const busy = ref(false);
const text = ref('');
const to = ref('');

const turn = computed(() => turnLabel(props.thread, auth.email));
const TONES = { you: 'ask', waiting: 'work', stale: 'old', open: '', closed: 'agree' } as const;
/** The suggestion the thread argues about, while nobody decided it. */
const suggestion = computed(() => store.annotations.find((a) => a.id === props.thread.target && a.status === 'suggested') ?? null);
const agentNames = computed(() => [...new Set(team.summary.agents.map((a) => a.name).filter((n): n is string => !!n))]);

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
async function reply(body: Omit<PostMessageRequest, 'reply_to'>) {
  if (await act(() => team.post({ ...body, reply_to: props.thread.id }), 'Could not send the message')) {
    text.value = '';
    to.value = '';
  }
}
const send = () => text.value.trim() && reply({ text: text.value.trim(), ...(to.value ? { to: to.value } : {}) });
const decide = (status: 'confirmed' | 'rejected') => act(() => store.setAnnotationStatus(suggestion.value!.id, status), 'Could not decide the suggestion');
const isSame = computed(() => suggestion.value?.kind === 'same_as');
</script>

<template>
  <div class="thread" :data-testid="`thread-${thread.id}`">
    <div class="ct-row">
      <span class="ct-tag" :class="TONES[turn.tone]" data-testid="thread-turn">{{ turn.text }}</span>
      <button v-if="turn.tone === 'stale' && canWrite" class="btn btn-outline btn-sm" :disabled="busy" data-testid="thread-pass-on" @click="reply({ text: 'Can another agent take this?', to: 'agents' })">Give to another agent</button>
      <span class="spacer"></span>
      <button v-if="canWrite && !suggestion" class="ct-link" :disabled="busy" data-testid="thread-state" @click="act(() => team.setState(thread, thread.state === 'open' ? 'resolved' : 'open'), 'Could not change the thread')">
        {{ thread.state === 'open' ? 'Close' : 'Open again' }}
      </button>
    </div>

    <ol class="ct-list messages">
      <li v-for="m in thread.messages" :key="m.id" class="message" :class="{ pending: m.status === 'suggested' }" :data-testid="`message-${m.id}`">
        <div class="ct-row">
          <AuthorTag :author="m" :short="m.relayed" />
          <span v-if="m.relayed" class="ct-tag">relayed for {{ m.author_email === auth.email ? 'you' : m.author_email }}</span>
          <StanceTag v-if="m.stance" :stance="m.stance" :label="`${m.stance === 'agree' ? 'agrees' : 'disagrees'}${m.item_version ? ` with v${m.item_version}` : ''}`" />
          <span v-if="m.to_kind" class="ct-muted">to {{ m.to === auth.email ? 'you' : m.to ?? 'any agent' }}</span>
          <span class="ct-muted">{{ formatDate(m.at) }}</span>
        </div>
        <p class="text">{{ m.text }}</p>
        <div v-if="m.status === 'suggested'" class="ct-row">
          <template v-if="m.author_email === auth.email">
            <span class="ct-muted">Did you say this?</span>
            <button class="btn btn-outline btn-sm" :disabled="busy" data-testid="relay-confirm" @click="act(() => store.setAnnotationStatus(m.id, 'confirmed'), 'Could not confirm')">Yes</button>
            <button class="btn btn-outline btn-sm" :disabled="busy" data-testid="relay-reject" @click="act(() => store.setAnnotationStatus(m.id, 'rejected'), 'Could not reject')">No</button>
          </template>
          <span v-else class="ct-muted">waiting for {{ m.author_email }} to confirm</span>
        </div>
      </li>
    </ol>

    <div v-if="suggestion && canWrite" class="ct-row decide" data-testid="thread-decide">
      <strong>You decide:</strong>
      <button class="btn btn-outline btn-sm" :disabled="busy" data-testid="thread-confirm" @click="decide('confirmed')">{{ isSame ? 'Same entity' : 'Confirm it' }}</button>
      <button class="btn btn-outline btn-sm" :disabled="busy" data-testid="thread-reject" @click="decide('rejected')">{{ isSame ? 'Different entities' : 'Reject it' }}</button>
    </div>

    <form v-if="canWrite" class="ct-row reply" @submit.prevent="send">
      <input v-model="text" class="form-control" maxlength="4000" placeholder="Reply…" aria-label="Reply" data-testid="thread-reply" />
      <select v-if="!compact && agentNames.length" v-model="to" class="form-control to" aria-label="To" data-testid="thread-to">
        <option value="">to whoever asked</option>
        <option v-for="n in agentNames" :key="n" :value="n">to {{ n }}</option>
        <option value="agents">to any agent</option>
      </select>
      <button type="submit" class="btn btn-outline btn-sm" :disabled="busy || !text.trim()" data-testid="thread-send">Send</button>
    </form>
  </div>
</template>

<style scoped>
.thread { display: flex; flex-direction: column; gap: 8px; }
.spacer { flex: 1; }
.messages { display: flex; flex-direction: column; gap: 8px; }
.message { padding-left: 9px; border-left: 2px solid var(--border-color); }
.message.pending { border-left-style: dashed; border-left-color: var(--color-suggested-fg); }
.text { margin: 2px 0 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.reply { flex-wrap: nowrap; }
.reply input { flex: 1; min-width: 0; }
.reply .to { width: auto; max-width: 170px; }
</style>
