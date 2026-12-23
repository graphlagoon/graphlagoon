<script setup lang="ts">
/**
 * How a decision was reached, from it back: what it rests on, who made that and from what,
 * who disagreed, what was asked and answered; and what can be checked. What nobody recorded
 * is said, never shown as fine.
 */
import { computed, ref, watch } from 'vue';
import { Check, Clock, X } from 'lucide-vue-next';
import { api } from '@/services/api';
import { useInvestigationStore } from '@/stores/investigation';
import { useCaseAnalyses } from '@/composables/useCaseAnalyses';
import { describeAnnotation } from '@/utils/investigationEvents';
import { getErrorMessage } from '@/utils/errorMessage';
import { formatDate } from '@/utils/format';
import AuthorTag from './AuthorTag.vue';
import StanceTag from './StanceTag.vue';
import type { CaseThread, DecisionStory } from '@/types/caseTeam';

const props = defineProps<{ caseId: string; decisionId: string }>();
const emit = defineEmits<{ close: [] }>();
const store = useInvestigationStore();
const { nameOf } = useCaseAnalyses();
const story = ref<DecisionStory | null>(null);
const error = ref<string | null>(null);
async function load() {
  story.value = null;
  error.value = null;
  try {
    story.value = await api.getDecisionStory(props.caseId, props.decisionId);
  } catch (e) {
    error.value = getErrorMessage(e, 'Could not load how it was decided');
  }
}
watch(() => props.decisionId, load, { immediate: true });

function subject(target: string): string {
  const item = [...store.items, ...store.removedItems].find((i) => i.id === target);
  if (item) return item.title;
  const note = store.annotations.find((a) => a.id === target);
  return note ? describeAnnotation(note.kind, note as unknown as Record<string, unknown>, nameOf) : nameOf(target);
}
const titles = (rows: { title: string }[]) => rows.map((r) => r.title).join(', ');
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const checks = computed(() => {
  const c = story.value?.checks;
  if (!c) return [];
  return [
    c.record_intact
      ? { ok: true, text: `The record up to D${story.value!.decision.number} and its evidence are intact` }
      : { ok: false, bad: true, text: 'The record or the evidence changed after the decision' },
    c.hash_covers_agents ? null : { ok: false, text: 'Decided before the record protected which agent did what' },
    c.outdated.length ? { ok: false, text: `Already out of date when decided: ${titles(c.outdated)}` } : { ok: true, text: 'Nothing it rests on was out of date' },
    c.outdated_not_used?.length ? { ok: false, text: `Out of date in the case then, and not used here: ${titles(c.outdated_not_used)}` } : null,
    c.not_pinned.length ? { ok: false, text: `Used but not pinned as evidence: ${titles(c.not_pinned)}` } : null,
    c.sources_not_recorded.length ? { ok: false, text: `Source not recorded: ${titles(c.sources_not_recorded)}` } : null,
    c.open_threads.length
      ? { ok: false, text: `Still open when decided: ${c.open_threads.map((t) => `${t.stance === 'disagree' ? 'disagreement' : 'question'}${t.target ? ` on ${subject(t.target)}` : ''}: “${t.text}”`).join('; ')}` }
      : { ok: true, text: 'No question was left open' },
  ].filter((x): x is { ok: boolean; text: string; bad?: boolean } => !!x);
});
const did = (p: DecisionStory['participants'][number]) =>
  [p.decisions && 'decided', p.versions && plural(p.versions, 'version'), p.messages && plural(p.messages, 'message'), p.reviewed && `reviewed ${p.reviewed}`].filter(Boolean).join(' · ');
/** As it was said: an objection comes before the agreement that settled it. */
const inOrder = (threads: CaseThread[]) => [...threads].sort((a, b) => a.messages[0].at.localeCompare(b.messages[0].at));
const saidIn = (t: CaseThread) => t.messages.filter((m) => m.status === 'confirmed');
</script>

<template>
  <section class="card story" data-testid="decision-story">
    <div class="ct-row"><h2>How this was decided</h2><span class="spacer"></span><button class="btn btn-outline btn-sm no-print" data-testid="story-close" @click="emit('close')">Close</button></div>
    <p v-if="error" class="ct-muted">{{ error }} <button class="ct-link" @click="load">Retry</button></p>
    <p v-else-if="!story" class="ct-muted">Reading the record…</p>
    <template v-else>
      <div class="decision">
        <strong>Decision D{{ story.decision.number }} · {{ story.decision.outcome_label }}</strong>
        <span class="ct-muted"> {{ story.decision.decided_by }} · {{ formatDate(story.decision.decided_at) }}</span>
        <p>{{ story.decision.rationale }}</p>
      </div>

      <h3 class="ct-head">Checks</h3>
      <ul class="ct-list" data-testid="story-checks">
        <li v-for="c in checks" :key="c.text" class="check" :class="{ ok: c.ok, bad: c.bad }"><Check v-if="c.ok" :size="14" aria-label="fine" /><X v-else-if="c.bad" :size="14" aria-label="failed" /><Clock v-else :size="14" aria-label="to know" /><span>{{ c.text }}</span></li>
      </ul>

      <h3 class="ct-head">It rests on</h3>
      <p v-if="!story.rests_on.length" class="ct-muted">No version was pinned as evidence.</p>
      <ol class="ct-list">
        <li v-for="r in story.rests_on" :key="`${r.item_id}:${r.version}`" class="step" :data-testid="`story-${r.item_id}`">
          <span class="label">{{ r.label ?? '—' }}</span>
          <div class="body">
            <div class="ct-row"><strong>{{ r.title }}{{ r.version ? ` v${r.version}` : '' }}</strong><AuthorTag :author="r" named /><span class="ct-muted">{{ formatDate(r.at) }}</span><span v-if="!r.pinned" class="ct-tag">not pinned</span></div>
            <p class="ct-muted">
              <template v-if="r.based_on.length">Based on {{ r.based_on.map((s) => `${s.title}${s.version ? ` v${s.version}` : ''}${s.label ? ` (${s.label})` : ''}`).join(', ') }}</template>
              <template v-else-if="r.from_file">Brought in as a file or a query run</template>
              <template v-else>Source not recorded</template>
            </p>
            <div v-for="t in inOrder(r.threads)" :key="t.id" class="said">
              <p v-for="m in saidIn(t)" :key="m.id"><AuthorTag :author="m" short named /><span class="ct-muted"> {{ formatDate(m.at) }}</span> <StanceTag v-if="m.stance" :stance="m.stance" :label="`${m.stance === 'agree' ? 'agreed' : 'disagreed'}${m.item_version ? ` with v${m.item_version}` : ''}`" /> “{{ m.text }}”</p>
            </div>
          </div>
        </li>
      </ol>

      <template v-if="story.settled.length">
        <h3 class="ct-head">Settled along the way</h3>
        <ul class="ct-list">
          <li v-for="s in story.settled" :key="s.annotation_id" class="step">
            <span class="label"></span>
            <div class="body">
              <div class="ct-row"><strong>{{ describeAnnotation(s.kind, s as unknown as Record<string, unknown>, nameOf) }}</strong><span class="ct-tag">{{ s.status }} by {{ s.decided_by }}</span></div>
              <p class="ct-muted">Suggested by <AuthorTag :author="s" named /></p>
              <div v-for="t in inOrder(s.threads)" :key="t.id" class="said"><p v-for="m in saidIn(t)" :key="m.id"><AuthorTag :author="m" short named /><span class="ct-muted"> {{ formatDate(m.at) }}</span> <StanceTag v-if="m.stance" :stance="m.stance" /> “{{ m.text }}”</p></div>
            </div>
          </li>
        </ul>
      </template>

      <h3 class="ct-head">Who took part</h3>
      <ul class="ct-list" data-testid="story-participants">
        <li v-for="p in story.participants.filter(did)" :key="`${p.agent_name}:${p.author_email}`" class="ct-row"><AuthorTag :author="p" named /><span class="ct-muted">{{ did(p) }}</span></li>
      </ul>
      <p class="ct-muted">The JSON package carries this story with every event of the case.</p>
    </template>
  </section>
</template>

<style scoped>
.story { display: flex; flex-direction: column; gap: 8px; }
.spacer { flex: 1; }
.story h2, .story h3 { margin: 0; }
.story h3 { margin-top: 8px; }
.decision { padding: 8px 12px; border: 2px solid var(--color-primary); border-radius: var(--radius-md); }
.decision .ct-muted { margin-left: 6px; }
.decision p { margin: 4px 0 0; white-space: pre-wrap; }
.check { display: flex; gap: 6px; align-items: baseline; padding: 2px 0; color: var(--color-suggested-fg); }
.check svg { flex: none; align-self: center; }
.check.ok { color: var(--color-success-text); }
.check.bad { color: #b91c1c; font-weight: 600; }
.step { display: flex; gap: 10px; padding: 9px 0; border-top: 1px solid var(--color-border-subtle); }
.label { flex: none; width: 28px; font-weight: 600; color: var(--color-text-muted); }
.body { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.said { margin-top: 4px; padding-left: 9px; border-left: 2px solid var(--border-color); }
.said p { margin: 2px 0; }
p :deep(.ct-author) { vertical-align: bottom; }
.said .ct-muted { margin-left: 4px; }
</style>
