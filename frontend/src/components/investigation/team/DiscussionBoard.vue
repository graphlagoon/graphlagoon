<script setup lang="ts">
/**
 * What agents and people discuss on the case, where the canvas is: a list of titled
 * discussions, each about an artifact, a suggestion, an entity or the case, and the one
 * being read. No votes: several agents of one person agreeing are not several opinions,
 * so it shows who holds what and why, and what waits for the reader comes first.
 */
import { computed, ref, watch } from 'vue';
import { Download, MessageSquare, Search } from 'lucide-vue-next';
import { api } from '@/services/api';
import { downloadBlob } from '@/utils/portableExport';
import { useAuthStore } from '@/stores/auth';
import { useCaseTeamStore } from '@/stores/caseTeam';
import { useInvestigationStore } from '@/stores/investigation';
import { useCaseAnalyses } from '@/composables/useCaseAnalyses';
import { useToast } from '@/composables/useToast';
import { describeAnnotation } from '@/utils/investigationEvents';
import { getErrorMessage } from '@/utils/errorMessage';
import { authorText } from '@/utils/caseAuthor';
import { formatDate, formatRelative } from '@/utils/format';
import { boardOrder, matchIn, threadTitle, turnLabel } from '@/utils/caseTeam';
import AuthorAvatar from './AuthorAvatar.vue';
import DiscussionThread from './DiscussionThread.vue';
import type { CaseMessage, CaseThread, MessageHit } from '@/types/caseTeam';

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
/** Searching looks everywhere in the case, open or closed; the tabs wait. */
const query = ref('');
const searching = computed(() => query.value.trim().length >= 2);
const matches = computed(() => new Map(searching.value ? team.threads.flatMap((t) => { const m = matchIn(t, query.value); return m ? [[t.id, m] as const] : []; }) : []));
const elsewhere = ref<{ hits: MessageHit[]; more: boolean } | null>(null);
const busy = ref(false);
watch(query, () => { elsewhere.value = null; });
async function searchAll() {
  const asked = query.value;
  busy.value = true;
  try {
    const found = await api.searchCaseMessages(asked, elsewhere.value?.hits.length ?? 0);
    if (asked === query.value) elsewhere.value = { hits: [...(elsewhere.value?.hits ?? []), ...found.hits], more: found.more };
  } catch (e) {
    toast.error(getErrorMessage(e, 'Could not search the other cases'));
  } finally {
    busy.value = false;
  }
}
const others = computed(() => (elsewhere.value?.hits ?? []).filter((h) => h.investigation_id !== store.current?.id));

async function download(format: 'md' | 'json') {
  try {
    const { blob, filename } = await api.downloadDiscussions(store.current!.id, format);
    downloadBlob(filename, blob);
  } catch (e) {
    toast.error(getErrorMessage(e, 'Could not download the discussions'));
  }
}

const shown = computed(() =>
  boardOrder(
    team.threads
      .filter((t) => (searching.value ? matches.value.has(t.id) : filter.value === 'open' ? t.state === 'open' : filter.value === 'you' ? forMe(t) : t.state === 'resolved'))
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
        <label class="find"><Search :size="13" aria-hidden="true" /><input v-model="query" type="search" placeholder="Search what was said" aria-label="Search the discussions" data-testid="discussions-search" @keydown.enter.prevent="searching && searchAll()" /></label>
        <span v-if="team.threads.length" class="ct-row down"><Download :size="13" aria-hidden="true" /><button class="ct-link" title="Download every discussion of the case, to read" data-testid="discussions-md" @click="download('md')">Markdown</button><button class="ct-link" title="Download every discussion of the case, to process" data-testid="discussions-json" @click="download('json')">JSON</button></span>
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
          <p v-if="matches.get(t.id)?.text" class="excerpt found" data-testid="discussion-match"><strong>{{ authorText(matches.get(t.id)!.by, auth.email) }}</strong>: “{{ matches.get(t.id)!.text }}”</p>
          <p v-else-if="excerpt(t)" class="excerpt">{{ excerpt(t) }}</p>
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
          {{ searching ? 'Nobody said that in this case.' : filter === 'you' ? 'Nothing waits for you.' : filter === 'closed' ? 'Nothing closed yet.' : team.threads.length ? 'Nothing open.' : 'No discussion yet. Agents start one when they have a question or disagree; you can start one too.' }}
        </p>
        <section v-if="searching" class="elsewhere" data-testid="discussions-elsewhere">
          <button v-if="!elsewhere" class="btn btn-outline btn-sm" :disabled="busy" data-testid="discussions-search-all" @click="searchAll">Search every case you can open</button>
          <template v-else>
            <h3>In other cases</h3>
            <p v-if="!others.length" class="ct-muted">Nothing in the other cases you can open{{ elsewhere.more ? ' so far' : '' }}.</p>
            <RouterLink v-for="h in others" :key="h.message_id" class="hit" :to="`/investigations/${h.investigation_id}?mode=discussions&thread=${h.thread_id}`" :data-testid="`hit-${h.message_id}`">
              <span class="ct-muted">{{ h.case_title }} · {{ authorText(h, auth.email) }} · {{ formatRelative(h.at) }}</span>
              <strong>{{ h.title }}</strong>
              <span class="excerpt">“{{ h.snippet }}”</span>
            </RouterLink>
            <button v-if="elsewhere.more" class="btn btn-outline btn-sm" :disabled="busy" @click="searchAll">Show more</button>
          </template>
        </section>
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
.find { flex: 1 1 60%; display: inline-flex; align-items: center; gap: 5px; padding: 2px 8px; border: 1px solid var(--border-color); border-radius: var(--radius-pill); color: var(--color-text-muted); }
.find:focus-within { border-color: var(--color-primary); }
.find input { flex: 1; min-width: 0; border: 0; outline: none; background: none; font: inherit; font-size: 12px; color: var(--color-text); }
.down { color: var(--color-text-muted); }
.elsewhere { display: flex; flex-direction: column; align-items: flex-start; gap: 8px; width: 100%; max-width: 820px; margin: 6px auto 0; }
.hit { display: flex; flex-direction: column; gap: 2px; width: 100%; padding: 9px 14px; border: 1px solid var(--border-color); border-radius: var(--radius-md); background: var(--color-surface); color: var(--color-text); text-decoration: none; }
.hit:hover { border-color: var(--color-primary-accent); }
.found { color: var(--color-text); }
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
