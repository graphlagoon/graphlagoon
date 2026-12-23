<script setup lang="ts">
/**
 * What the inspector shows while nothing is picked: what needs the person, who is on the
 * case and what changed since the last visit. State before talk: nobody has to read a
 * thread to know what to do. Without agents, messages or changes it takes no room.
 */
import { computed } from 'vue';
import { CircleHelp, Clock, Cog, X } from 'lucide-vue-next';
import { useAuthStore } from '@/stores/auth';
import { useCaseTeamStore } from '@/stores/caseTeam';
import { useInvestigationStore } from '@/stores/investigation';
import { useToast } from '@/composables/useToast';
import { useCaseAnalyses } from '@/composables/useCaseAnalyses';
import { describeAnnotation } from '@/utils/investigationEvents';
import { getErrorMessage } from '@/utils/errorMessage';
import { formatDate, formatRelative } from '@/utils/format';
import { lastVisit } from '@/utils/caseVisit';
import AuthorTag from './AuthorTag.vue';
import StanceTag from './StanceTag.vue';
import type { CaseNeed } from '@/types/caseTeam';

const props = defineProps<{ canEdit: boolean }>();
const emit = defineEmits<{ 'open-thread': [id: string]; 'select-item': [id: string]; 'open-tab': [tab: 'tasks' | 'suggestions']; decide: [] }>();

const team = useCaseTeamStore();
const store = useInvestigationStore();
const auth = useAuthStore();
const toast = useToast();
const { nameOf } = useCaseAnalyses();

const visit = computed(() => lastVisit(store.current?.id));
const HEAD: Record<CaseNeed['type'], { label: string; tone: string }> = {
  disagreement: { label: 'They disagree', tone: 'disagree' },
  question: { label: 'Question for you', tone: 'ask' },
  relayed: { label: 'Did you say this?', tone: 'ask' },
  answer: { label: 'Answer for you', tone: 'ask' },
  task: { label: 'Your task', tone: 'work' },
  decision_proposal: { label: 'Decision proposed', tone: 'old' },
  outdated: { label: 'Out of date', tone: 'old' },
  suggestions: { label: 'Suggestions', tone: 'old' },
};
function about(n: CaseNeed): string {
  if (n.annotation) return describeAnnotation(n.annotation.kind, n.annotation as unknown as Record<string, unknown>, nameOf);
  return n.text ?? '';
}
const outdatedText = (n: CaseNeed) => (n.sources ?? []).map((s) => `${s.title} is now v${s.current_version} (it used v${s.version})`).join('; ');

async function redo(n: CaseNeed) {
  const item = store.items.find((i) => i.id === n.item_id);
  try {
    await store.addTask(
      { title: `Redo “${item?.title ?? 'the item'}”: ${outdatedText(n)}`.slice(0, 250), assignee_kind: 'agent', ...(item?.latest?.agent_name ? { agent_name: item.latest.agent_name } : {}) },
      [n.item_id!],
    );
    toast.success(`Asked ${item?.latest?.agent_name ?? 'the agents'}: they see it the next time they open the case`);
  } catch (e) {
    toast.error(getErrorMessage(e, 'Could not ask an agent'));
  }
}
</script>

<template>
  <div v-if="team.error" class="ct-row" data-testid="team-error">
    <span class="ct-muted">{{ team.error }}</span> <button class="ct-link" @click="team.refresh()">Retry</button>
  </div>
  <div v-else-if="team.needs.length || team.summary.agents.length || (visit && team.summary.changes.length)" class="team" data-testid="team-summary">
    <section v-if="team.needs.length" data-testid="team-needs">
      <h3 class="ct-head">Needs you <span class="ct-muted">{{ team.needs.length }}</span></h3>
      <ul class="ct-list">
        <li v-for="n in team.needs" :key="`${n.type}:${n.id}`" class="need" :data-testid="`need-${n.type}`">
          <div class="ct-row">
            <span class="ct-tag" :class="HEAD[n.type].tone">
              <X v-if="n.type === 'disagreement'" :size="12" aria-hidden="true" /><CircleHelp v-else-if="HEAD[n.type].tone === 'ask'" :size="12" aria-hidden="true" /><Clock v-else :size="12" aria-hidden="true" />
              {{ HEAD[n.type].label }}
            </span>
            <span v-if="n.overdue" class="ct-tag disagree">overdue</span>
            <span v-if="n.at" class="ct-muted" :title="formatDate(n.at)">{{ formatRelative(n.at) }}</span>
          </div>

          <template v-if="n.type === 'disagreement'">
            <strong>{{ about(n) }}</strong>
            <div v-if="n.annotation" class="position"><AuthorTag :author="n.annotation" /> suggested it<template v-if="n.annotation.reason">: {{ n.annotation.reason }}</template></div>
            <div v-for="(p, i) in n.positions" :key="i" class="position"><AuthorTag :author="p" /> <StanceTag :stance="p.stance" /> {{ p.text }}</div>
            <div class="ct-row">
              <button class="btn btn-outline btn-sm" data-testid="need-open" @click="n.item_id ? emit('select-item', n.item_id) : emit('open-thread', n.thread_id!)">{{ n.item_id ? 'Open it' : 'Compare them' }}</button>
            </div>
          </template>
          <template v-else-if="n.type === 'question' || n.type === 'answer' || n.type === 'relayed'">
            <p class="said"><strong>{{ n.from }}</strong>: “{{ n.text }}”</p>
            <p v-if="n.about" class="ct-muted">about “{{ n.about }}”</p>
            <div class="ct-row"><button class="btn btn-outline btn-sm" data-testid="need-open" @click="emit('open-thread', n.thread_id!)">{{ n.type === 'question' ? 'Reply' : 'Open' }}</button></div>
          </template>
          <template v-else-if="n.type === 'outdated'">
            <strong>{{ store.items.find((i) => i.id === n.item_id)?.title ?? n.text }}</strong>
            <p class="ct-muted">{{ outdatedText(n) }}</p>
            <div class="ct-row">
              <button class="btn btn-outline btn-sm" data-testid="need-open" @click="emit('select-item', n.item_id!)">See what changed</button>
              <span v-if="team.redoTask(n.item_id!)" class="ct-muted">an agent was asked to redo it</span>
              <button v-else-if="props.canEdit" class="btn btn-outline btn-sm" data-testid="need-redo" @click="redo(n)">Ask an agent to redo</button>
            </div>
          </template>
          <template v-else>
            <span>{{ n.text }}<span v-if="n.due_at" class="ct-muted"> · due {{ formatDate(n.due_at) }}</span></span>
            <div class="ct-row">
              <button class="btn btn-outline btn-sm" data-testid="need-open" @click="n.type === 'decision_proposal' ? emit('decide') : emit('open-tab', n.type === 'task' ? 'tasks' : 'suggestions')">{{ n.type === 'task' ? 'Tasks' : 'Review' }}</button>
            </div>
          </template>
        </li>
      </ul>
    </section>
    <p v-else-if="team.summary.agents.length" class="ct-tag agree calm" data-testid="team-calm">Nothing needs you</p>

    <section v-if="team.summary.agents.length" data-testid="team-agents">
      <h3 class="ct-head">Agents <span class="ct-muted">{{ team.summary.agents.length }}</span></h3>
      <ul class="ct-list">
        <li v-for="a in team.summary.agents" :key="`${a.name}:${a.for}`" class="agent">
          <div class="ct-row">
            <AuthorTag :author="{ author_kind: 'agent', author_email: a.for, agent_name: a.name }" />
            <span class="spacer"></span>
            <span v-if="a.working" class="ct-tag work"><Cog :size="12" aria-hidden="true" />working until {{ formatDate(a.working.until).slice(11) }}</span>
            <span v-else class="ct-muted" :title="formatDate(a.last_at)">last seen {{ formatRelative(a.last_at) }}</span>
          </div>
          <p v-if="a.working" class="ct-muted task">{{ a.working.title }}</p>
        </li>
      </ul>
    </section>

    <section v-if="visit && team.summary.changes.length" data-testid="team-changes">
      <h3 class="ct-head">Since your last visit <span class="ct-muted">{{ formatDate(visit) }}</span></h3>
      <ul class="ct-list">
        <li v-for="c in team.summary.changes.slice(0, 8)" :key="c.item_id" class="change">
          <button class="ct-link title" @click="emit('select-item', c.item_id)">{{ c.title }}</button>
          {{ c.from_version ? `v${c.from_version} → v${c.to_version}` : `new · v${c.to_version}` }}
          <div><AuthorTag :author="c" /></div>
        </li>
        <li v-if="team.summary.changes.length > 8" class="ct-muted">and {{ team.summary.changes.length - 8 }} more in the material</li>
      </ul>
    </section>
    <p v-if="auth.email && !props.canEdit && team.needs.length" class="ct-muted">You can read this case, not change it.</p>
  </div>
</template>

<style scoped>
.team { display: flex; flex-direction: column; gap: 16px; }
.need { display: flex; flex-direction: column; gap: 4px; padding: 9px 0; border-top: 1px solid var(--color-border-subtle); overflow-wrap: anywhere; }
.said { margin: 0; }
.position .ct-author { vertical-align: bottom; }
.spacer { flex: 1; }
.agent, .change { padding: 3px 0; }
.task { padding-left: 17px; }
.calm { align-self: flex-start; }
</style>
