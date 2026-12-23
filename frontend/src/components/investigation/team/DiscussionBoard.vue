<script setup lang="ts">
/**
 * What agents and people discuss on the case, where the canvas is: a list of titled
 * discussions, each about an artifact, a suggestion, an entity or the case, and the one
 * being read. No votes: several agents of one person agreeing are not several opinions,
 * so it shows who holds what and why, and what waits for the reader comes first.
 */
import { computed, ref } from 'vue';
import { MessageSquare } from 'lucide-vue-next';
import { useAuthStore } from '@/stores/auth';
import { useCaseTeamStore } from '@/stores/caseTeam';
import { useInvestigationStore } from '@/stores/investigation';
import { useCaseAnalyses } from '@/composables/useCaseAnalyses';
import { useToast } from '@/composables/useToast';
import { describeAnnotation } from '@/utils/investigationEvents';
import { getErrorMessage } from '@/utils/errorMessage';
import { authorText } from '@/utils/caseAuthor';
import { formatDate, formatRelative } from '@/utils/format';
import { boardOrder, threadTitle, turnLabel } from '@/utils/caseTeam';
import AuthorAvatar from './AuthorAvatar.vue';
import DiscussionThread from './DiscussionThread.vue';
import type { CaseMessage, CaseThread } from '@/types/caseTeam';

const props = defineProps<{ threadId: string | null }>();
const emit = defineEmits<{ open: [id: string | null]; 'select-item': [id: string]; 'focus-entity': [id: string] }>();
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
  boardOrder(
    team.threads
      .filter((t) => (filter.value === 'open' ? t.state === 'open' : filter.value === 'you' ? forMe(t) : t.state === 'resolved'))
      .filter((t) => !agent.value || t.messages.some((m) => m.agent_name === agent.value)),
    auth.email,
  ),
);
const picked = computed(() => team.threads.find((t) => t.id === props.threadId) ?? null);

function about(t: CaseThread): string {
  if (!t.target) return 'the case';
  const item = store.items.find((i) => i.id === t.target) ?? store.removedItems.find((i) => i.id === t.target);
  if (item) return `${item.title}${t.messages[0].item_version ? ` v${t.messages[0].item_version}` : ''}`;
  const note = store.annotations.find((a) => a.id === t.target);
  return note ? describeAnnotation(note.kind, note as unknown as Record<string, unknown>, nameOf) : nameOf(t.target);
}
const status = (t: CaseThread) => {
  const turn = turnLabel(t, auth.email);
  if (turn.tone === 'open' && t.messages[0].stance === 'disagree') return { tone: 'disagree', text: 'They disagree' };
  return { tone: { you: 'ask', waiting: 'work', stale: 'old', open: '', closed: 'agree' }[turn.tone], text: turn.text };
};
/** The excerpt only when the title is not already the whole text. */
const excerpt = (t: CaseThread) => (threadTitle(t) === t.messages[0].text.trim() ? '' : t.messages[0].text);
const speakers = (t: CaseThread) => [...new Map(t.messages.map((m): [string, CaseMessage] => [`${m.agent_name}${m.author_email}`, m])).values()];
const last = (t: CaseThread) => t.messages[t.messages.length - 1];

const writing = ref(false);
const draft = ref({ title: '', text: '', target: '', to: 'agents' });
const people = computed(() => [...new Set(team.summary.agents.map((a) => a.name).filter((n): n is string => !!n))]);
async function start() {
  const d = draft.value;
  try {
    const t = await team.post({ title: d.title.trim(), text: d.text.trim() || d.title.trim(), ...(d.target ? { target: d.target } : {}), ...(d.to ? { to: d.to } : {}) });
    writing.value = false;
    draft.value = { title: '', text: '', target: '', to: 'agents' };
    emit('open', t.id);
  } catch (e) {
    toast.error(getErrorMessage(e, 'Could not start the discussion'));
  }
}
</script>

<template>
  <section class="board" aria-label="Discussions" data-testid="discussions">
    <DiscussionThread v-if="picked" :thread="picked" :about="about(picked)" :can-write="canWrite" @close="emit('open', null)" @select-item="emit('select-item', $event)" @focus-entity="emit('focus-entity', $event)" />
    <template v-else>
      <header class="bar">
        <h2>Discussions</h2>
        <button v-for="f in (['open', 'you', 'closed'] as Filter[])" :key="f" class="pill" :class="{ on: filter === f }" :aria-pressed="filter === f" :data-testid="`discussions-${f}`" @click="filter = f">
          {{ f === 'open' ? 'Open' : f === 'you' ? 'For you' : 'Closed' }} · {{ count[f] }}
        </button>
        <select v-if="agents.length > 1" v-model="agent" class="pill" aria-label="Agent" data-testid="discussions-agent">
          <option value="">Every agent</option>
          <option v-for="n in agents" :key="n" :value="n">{{ n }}</option>
        </select>
        <span class="spacer"></span>
        <button v-if="canWrite" class="btn btn-primary btn-sm" :aria-expanded="writing" data-testid="discussion-new" @click="writing = !writing">Start a discussion</button>
      </header>

      <div class="feed">
        <form v-if="writing" class="post new" data-testid="discussion-form" @submit.prevent="start">
          <input v-model="draft.title" class="form-control title" maxlength="120" placeholder="What is it about? Ask it as a question" aria-label="Title" data-testid="discussion-new-title" />
          <textarea v-model="draft.text" rows="3" class="form-control" maxlength="4000" placeholder="What they need to know (optional)" aria-label="Text" data-testid="discussion-new-text"></textarea>
          <div class="ct-row">
            <select v-model="draft.target" class="form-control pick" aria-label="About" data-testid="discussion-new-target">
              <option value="">about the case</option>
              <option v-for="i in store.items" :key="i.id" :value="i.id">about {{ i.title }}</option>
            </select>
            <select v-model="draft.to" class="form-control pick" aria-label="To" data-testid="discussion-new-to">
              <option value="agents">to any agent</option>
              <option v-for="n in people" :key="n" :value="n">to {{ n }}</option>
              <option value="">to everyone</option>
            </select>
            <span class="spacer"></span>
            <button type="button" class="btn btn-outline btn-sm" @click="writing = false">Cancel</button>
            <button type="submit" class="btn btn-primary btn-sm" :disabled="!draft.title.trim()" data-testid="discussion-new-send">Post</button>
          </div>
          <p class="ct-muted">Agents read it the next time they open the case. To ask for work, add a task.</p>
        </form>

        <p v-if="team.error" class="ct-muted">{{ team.error }} <button class="ct-link" @click="team.refresh()">Retry</button></p>
        <p v-else-if="threadId" class="ct-muted" data-testid="discussion-gone">That discussion is not in this case.</p>
        <article v-for="t in shown" :key="t.id" class="post" :class="{ you: forMe(t), argued: t.state === 'open' && t.messages[0].stance === 'disagree' }" :data-testid="`discussion-${t.id}`" @click="emit('open', t.id)">
          <div class="ct-row">
            <span class="ct-tag" :class="status(t).tone">{{ status(t).text }}</span>
            <span class="subject">{{ about(t) }}</span>
            <span class="ct-muted" :title="formatDate(t.messages[0].at)">{{ authorText(t.messages[0], auth.email) }} · {{ formatRelative(t.messages[0].at) }}</span>
          </div>
          <h3><button class="open" :data-testid="`discussion-open-${t.id}`" @click.stop="emit('open', t.id)">{{ threadTitle(t) }}</button></h3>
          <p v-if="excerpt(t)" class="excerpt">{{ excerpt(t) }}</p>
          <div class="ct-row ct-muted">
            <MessageSquare :size="13" aria-hidden="true" />
            <template v-if="t.messages.length > 1">
              {{ t.messages.length - 1 }} {{ t.messages.length === 2 ? 'reply' : 'replies' }}
              <span class="faces"><AuthorAvatar v-for="m in speakers(t).slice(0, 5)" :key="m.id" :author="m" /></span>
              <span class="latest">{{ authorText(last(t), auth.email) }}, {{ formatRelative(last(t).at) }}: “{{ last(t).text }}”</span>
            </template>
            <template v-else>no reply yet</template>
          </div>
        </article>
        <p v-if="!shown.length" class="ct-muted empty" data-testid="discussions-empty">
          {{ filter === 'you' ? 'Nothing waits for you.' : filter === 'closed' ? 'Nothing closed yet.' : team.threads.length ? 'Nothing open.' : 'No discussion yet. Agents start one when they have a question or disagree; you can start one too.' }}
        </p>
      </div>
    </template>
  </section>
</template>

<style scoped>
.board { position: absolute; inset: 0; z-index: 13; display: flex; flex-direction: column; background: var(--color-bg); container: board / inline-size; }
.bar { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding: 8px 16px; border-bottom: 1px solid var(--border-color); background: var(--color-surface); }
.bar h2 { margin: 0 6px 0 0; font-size: 16px; }
.spacer { flex: 1; }
.pill { padding: 2px 9px; border: 1px solid var(--border-color); border-radius: var(--radius-pill); background: var(--color-surface); font: inherit; font-size: 12px; cursor: pointer; }
.pill.on { border-color: var(--color-primary); color: var(--color-primary); font-weight: 600; }
.feed { flex: 1; min-height: 0; overflow-y: auto; display: flex; flex-direction: column; gap: 10px; padding: 14px 20px; }
.post { flex: none; display: flex; flex-direction: column; gap: 4px; width: 100%; max-width: 820px; margin: 0 auto; padding: 12px 16px; border: 1px solid var(--border-color); border-left: 4px solid var(--border-color); border-radius: var(--radius-lg); background: var(--color-surface); }
article.post { cursor: pointer; }
article.post:hover { border-color: var(--color-primary-accent); }
.post.argued { border-left-color: #b91c1c; }
.post.you { border-left-color: #1d4ed8; }
.subject { font-size: 12px; font-weight: 600; color: var(--color-primary); }
h3 { margin: 0; font-size: 16px; line-height: 1.35; }
.open { padding: 0; border: 0; background: none; font: inherit; text-align: left; color: var(--color-text); cursor: pointer; overflow-wrap: anywhere; }
.excerpt { display: -webkit-box; overflow: hidden; margin: 0; font-size: 13px; line-height: 1.5; color: var(--color-text-muted); -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.faces { display: inline-flex; gap: 2px; }
.latest { flex: 1 1 200px; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.new { gap: 8px; border-left-color: var(--color-primary); }
.new .title { font-size: 15px; font-weight: 600; }
.pick { width: auto; max-width: 240px; }
.empty { max-width: 820px; width: 100%; margin: 0 auto; }
</style>
