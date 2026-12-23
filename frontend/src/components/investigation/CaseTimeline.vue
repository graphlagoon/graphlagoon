<script setup lang="ts">
import { beginVisit } from '@/utils/caseVisit';
/**
 * Bottom strip of the case (05 §3): Dated edges (swimlanes over every dated
 * edge; the brush becomes the time-window chip), Messages (only once someone wrote one), Journal (newest first, or one lane per agent; older pages on
 * request; person / agent / system filter and a text search; a click goes to the item or
 * the entity), Tasks (06 §1), Suggestions (confirm in bulk per tool, one request) and,
 * when an analysis is active, its result. The tab ids stay (`timeline`, `activity`).
 */
import { computed, onMounted, ref, watch } from 'vue';
import { useInvestigationStore } from '@/stores/investigation';
import { useCaseFilters } from '@/stores/caseFilters';
import { useCaseAnalyses } from '@/composables/useCaseAnalyses';
import { useToast } from '@/composables/useToast';
import { confirmAction } from '@/composables/useConfirm';
import { useAuthStore } from '@/stores/auth';
import { describeAnnotation, describeEvent, eventTargets, isQuietEvent } from '@/utils/investigationEvents';
import { authorText } from '@/utils/caseAuthor';
import { getErrorMessage } from '@/utils/errorMessage';
import { formatDate } from '@/utils/format';
import { annotationKindLabel, itemKindLabel } from '@/utils/investigationStatus';
import type { TraceFlow } from '@/utils/traceView';
import SwimlaneTimeline from '@/components/investigation/SwimlaneTimeline.vue';
import AnalysisResultPanel from '@/components/investigation/AnalysisResultPanel.vue';
import CaseTasksPanel from '@/components/investigation/CaseTasksPanel.vue';
import AgentLanes from '@/components/investigation/team/AgentLanes.vue';
import CaseMessagesPanel from '@/components/investigation/team/CaseMessagesPanel.vue';
import { useCaseTeamStore } from '@/stores/caseTeam';
import type { TraceView } from '@/components/investigation/TraceResultPanel.vue';
import type { CaseItem, InvestigationEvent } from '@/types/investigation';

export type TimelineTab = 'timeline' | 'activity' | 'messages' | 'tasks' | 'suggestions' | 'result';

const props = defineProps<{ tab: TimelineTab; activeItem: CaseItem | null; canEdit: boolean; traceView: TraceView; collapsed: boolean }>();
const emit = defineEmits<{
  'update:tab': [tab: TimelineTab];
  'update:collapsed': [on: boolean];
  'select-item': [item: CaseItem];
  'focus-entity': [id: string];
  'close-analysis': [];
  rerun: [tool: string];
  'update:traceView': [view: TraceView];
}>();

const store = useInvestigationStore();
const filters = useCaseFilters();
const { nameOf } = useCaseAnalyses();
const toast = useToast();
const team = useCaseTeamStore();
function pickItem(id: string) {
  const item = store.items.find((i) => i.id === id);
  if (item) emit('select-item', item);
}
/** What a message is about: an item, a suggestion or an entity. */
function subjectOf(target: string): string {
  const item = [...store.items, ...store.removedItems].find((i) => i.id === target);
  if (item) return item.title;
  const note = store.annotations.find((a) => a.id === target);
  return note ? describeAnnotation(note.kind, note as unknown as Record<string, unknown>, nameOf) : nameOf(target);
}
function openThread(id: string) {
  team.openThreadId = id;
  emit('update:tab', 'messages');
}

const flows = computed<TraceFlow[]>(() =>
  store.unified.edges
    .filter((e) => e.__t !== undefined)
    .map((e) => ({ id: e.edge_id, src: e.src, dst: e.dst, value: e.__amount ?? 1, t: e.__t! }))
    .sort((a, b) => a.t - b.t),
);

// --- activity --------------------------------------------------------------------
type Actor = 'all' | 'human' | 'agent' | 'system';
const actor = ref<Actor>('all');
const SYSTEM = /^(analysis|trace|path|nodes|view)\./;
const kindOf = (e: InvestigationEvent): Exclude<Actor, 'all'> => (e.actor_kind === 'agent' ? 'agent' : SYSTEM.test(e.kind) ? 'system' : 'human');
/** Event family = the part before the dot (`case`, `item`, `role`, `decision`…). */
const familyOf = (e: InvestigationEvent) => e.kind.split('.')[0];
const FAMILY_LABELS: Record<string, string> = { case: 'case', item: 'item', decision: 'decision', trace: 'trace', path: 'paths', nodes: 'nodes', metric: 'metric', view: 'view', analysis: 'analysis' };
const familyLabel = (f: string) => FAMILY_LABELS[f] ?? annotationKindLabel(f);
const kindFilter = ref('');
/** One agent of the several on the case, and the same journal laid out as lanes. */
const agentFilter = ref('');
const byAgent = ref(false);
const agentNames = computed(() => [...new Set(store.events.map((e) => e.agent_name).filter((n): n is string => !!n))].sort());
const shown = computed(() => store.events.filter((e) => !isQuietEvent(e)));
const families = computed(() => [...new Set(shown.value.map(familyOf))].sort((a, b) => familyLabel(a).localeCompare(familyLabel(b))));
const auth = useAuthStore();
const me = computed(() => (auth.email ?? '').toLowerCase());
/** "you" for your own lines; the e-mail stays in the tooltip. */
const actorLabel = (email: string) => (email && email.toLowerCase() === me.value ? 'you' : email);
const query = ref('');
const lineOf = (e: InvestigationEvent) => `${e.actor_email} ${e.agent_name ?? ''} ${describeEvent(e, nameOf)}`.toLowerCase();
const loadingOlder = ref(false);
async function loadOlder() {
  loadingOlder.value = true;
  try {
    await store.fetchOlderEvents();
  } catch (e) {
    toast.error(getErrorMessage(e, 'Failed to load older events'));
  } finally {
    loadingOlder.value = false;
  }
}
const entityOf = (e: InvestigationEvent) => eventTargets(e).find((id) => store.unified.nodes.some((n) => n.node_id === id)) ?? null;
function openEvent(e: InvestigationEvent) {
  const item = itemOf(e);
  if (item) emit('select-item', item);
  else {
    const entity = entityOf(e);
    if (entity) emit('focus-entity', entity);
  }
}

// "Since my last visit": the previous visit's time, kept per case in localStorage.
const lastVisit = ref<string | null>(null);
const sinceVisit = ref(false);
onMounted(() => {
  const id = store.current?.id;
  if (id) lastVisit.value = beginVisit(id);
});
const isNew = (e: InvestigationEvent) => lastVisit.value !== null && e.at > lastVisit.value;
const newCount = computed(() => shown.value.filter(isNew).length);

const journal = computed(() => {
  const q = query.value.trim().toLowerCase();
  return [...shown.value]
    .reverse()
    .filter((e) => actor.value === 'all' || kindOf(e) === actor.value)
    .filter((e) => !agentFilter.value || e.agent_name === agentFilter.value)
    .filter((e) => !kindFilter.value || familyOf(e) === kindFilter.value)
    .filter((e) => !sinceVisit.value || isNew(e))
    .filter((e) => !q || lineOf(e).includes(q));
});
/** The row after which the "last visit" divider goes: the oldest new event (the list is newest first). */
const dividerAfter = computed(() => {
  const list = journal.value;
  const i = list.findIndex((e) => !isNew(e));
  return lastVisit.value !== null && i > 0 ? list[i - 1].id : null;
});
const itemOf = (e: InvestigationEvent) => {
  const id = (e.payload as Record<string, unknown>).item_id;
  return id ? store.items.find((i) => i.id === id) ?? null : null;
};

// --- suggestions -------------------------------------------------------------------
const bySource = computed(() => {
  const groups = new Map<string, { label: string; annotations: string[]; items: string[]; rows: SuggestionRow[] }>();
  for (const s of store.suggestions) {
    if (s.kind === 'annotation' && s.annotation.kind === 'decision_proposal') continue; // reviewed in the decision panel
    const key = s.kind === 'annotation' ? `${s.annotation.kind}:${s.annotation.value?.tool ?? s.annotation.agent_name ?? s.annotation.author_kind}` : `${s.item.provenance?.tool ?? s.item.subkind}:${s.item.agent_name ?? s.item.author_kind}`;
    const label = s.kind === 'annotation' ? `${annotationKindLabel(s.annotation.kind)} · ${authorText(s.annotation, auth.email)}` : `${itemKindLabel(s.item.kind)}/${s.item.subkind} · ${authorText(s.item, auth.email)}`;
    const g = groups.get(key) ?? { label, annotations: [], items: [], rows: [] };
    // Each suggestion is listed: confirming agent output in bulk without seeing it defeats the review.
    if (s.kind === 'annotation') {
      g.annotations.push(s.annotation.id);
      g.rows.push({ id: s.annotation.id, kind: 'annotation', text: describeAnnotation(s.annotation.kind, s.annotation as unknown as Record<string, unknown>, nameOf), reason: s.annotation.reason ?? null, entity: s.annotation.targets?.[0] ?? null });
    } else {
      g.items.push(s.item.id);
      g.rows.push({ id: s.item.id, kind: 'item', text: s.item.title, reason: s.item.description ?? null, entity: null });
    }
    groups.set(key, g);
  }
  return [...groups.entries()];
});
interface SuggestionRow { id: string; kind: 'annotation' | 'item'; text: string; reason: string | null; entity: string | null }
const busy = ref(false);
async function decideOne(row: SuggestionRow, status: 'confirmed' | 'rejected') {
  busy.value = true;
  try {
    if (row.kind === 'annotation') await store.setAnnotationsStatus([row.id], status);
    else await store.setItemStatus(row.id, status);
  } catch (e) {
    toast.error(getErrorMessage(e, 'Failed to update the suggestion'));
  } finally {
    busy.value = false;
  }
}
async function decideAll(g: { label: string; annotations: string[]; items: string[] }, status: 'confirmed' | 'rejected') {
  const n = g.annotations.length + g.items.length;
  const ok = await confirmAction({
    title: `${status === 'confirmed' ? 'Confirm' : 'Reject'} ${n} suggestion${n === 1 ? '' : 's'}?`,
    message: status === 'confirmed' ? `${g.label}: each takes effect as if confirmed one by one.` : `${g.label}: each can be reopened later from the case.`,
    confirmLabel: status === 'confirmed' ? 'Confirm all' : 'Reject all',
    danger: status === 'rejected',
  });
  if (!ok) return;
  busy.value = true;
  try {
    // Annotations in one request (checked together); items one by one (few, and each journals).
    const { skipped } = await store.setAnnotationsStatus(g.annotations, status);
    for (const id of g.items) await store.setItemStatus(id, status);
    const done = n - skipped;
    toast.success(`${done} ${status === 'confirmed' ? 'confirmed' : 'rejected'}${skipped ? ` · ${skipped} already decided by someone else` : ''}`);
  } catch (e) {
    toast.error(getErrorMessage(e, 'Failed to update the suggestions'));
  } finally {
    busy.value = false;
  }
}

watch(
  () => props.activeItem?.id,
  (id) => {
    if (id) emit('update:tab', 'result');
    else if (props.tab === 'result') emit('update:tab', 'timeline');
  },
);

const tabs = computed<{ id: TimelineTab; label: string }[]>(() => [
  { id: 'timeline', label: `Dated edges${flows.value.length ? ` · ${flows.value.length}` : ''}` },
  { id: 'activity', label: `Journal · ${shown.value.length}${store.eventsMore ? '+' : ''}` },
  ...(team.threads.length ? [{ id: 'messages' as const, label: `Messages · ${team.openThreads.length} open` }] : []),
  { id: 'tasks', label: `Tasks · ${store.tasks.filter((t) => t.value.state === 'open').length}` },
  { id: 'suggestions', label: `● ${store.suggestions.length} suggestion${store.suggestions.length === 1 ? '' : 's'}` },
  ...(props.activeItem ? [{ id: 'result' as const, label: `Result · ${props.activeItem.title}` }] : []),
]);
</script>

<template>
  <section class="case-strip" :class="{ collapsed }" data-testid="case-timeline">
    <nav class="tabs">
      <button v-for="t in tabs" :key="t.id" :class="{ active: tab === t.id && !collapsed }" :data-testid="`timeline-tab-${t.id}`" @click="emit('update:tab', t.id); emit('update:collapsed', false)">{{ t.label }}</button>
      <button class="collapse" :title="collapsed ? 'Expand' : 'Collapse'" data-testid="timeline-collapse" @click="emit('update:collapsed', !collapsed)">{{ collapsed ? '▴' : '▾' }}</button>
    </nav>
    <div v-if="!collapsed" class="body">
      <template v-if="tab === 'timeline'">
        <SwimlaneTimeline v-if="flows.length" :flows="flows" :name-of="nameOf" :focus="filters.window" :max-lanes="12" @update:focus="filters.window = $event" />
        <p v-else class="muted empty">No dated edge on the canvas. Set the time column of the edge types in the case preferences (⚙).</p>
      </template>

      <div v-else-if="tab === 'activity'" class="journal" data-testid="journal">
        <div class="filter">
          <button v-for="a in (['all', 'human', 'agent', 'system'] as Actor[])" :key="a" :class="{ on: actor === a }" :data-testid="`activity-${a}`" @click="actor = a">
            {{ a === 'all' ? 'All' : a === 'human' ? 'Person' : a === 'agent' ? 'Agent' : 'System' }}
          </button>
          <select v-model="kindFilter" class="kind" aria-label="Event kind" data-testid="activity-kind">
            <option value="">All kinds</option>
            <option v-for="f in families" :key="f" :value="f">{{ familyLabel(f) }}</option>
          </select>
          <select v-if="agentNames.length > 1" v-model="agentFilter" class="kind" aria-label="Agent" data-testid="activity-agent-name">
            <option value="">Every agent</option>
            <option v-for="n in agentNames" :key="n" :value="n">{{ n }}</option>
          </select>
          <button v-if="agentNames.length" :class="{ on: byAgent }" :aria-pressed="byAgent" title="Who did what, in order, one lane each" data-testid="activity-by-agent" @click="byAgent = !byAgent">By agent</button>
          <button v-if="lastVisit" :class="{ on: sinceVisit }" data-testid="activity-since-visit" @click="sinceVisit = !sinceVisit">
            Since my last visit · {{ newCount }}
          </button>
          <input v-model="query" class="kind search" placeholder="Search the journal…" aria-label="Search the journal" data-testid="activity-search" />
        </div>
        <AgentLanes v-if="byAgent" :events="journal" :name-of="subjectOf" @select-item="pickItem" @open-thread="openThread" />
        <template v-for="e in byAgent ? [] : journal" :key="e.id">
          <div
            class="journal-row"
            :class="{ clickable: itemOf(e) || entityOf(e), new: isNew(e) }"
            data-testid="journal-event"
            :role="itemOf(e) || entityOf(e) ? 'button' : undefined"
            :tabindex="itemOf(e) || entityOf(e) ? 0 : undefined"
            :title="itemOf(e) ? 'Open the item' : entityOf(e) ? 'Show the entity on the canvas' : undefined"
            @click="openEvent(e)"
            @keydown.enter.prevent="openEvent(e)"
          >
            <span class="muted">{{ formatDate(e.at) }}</span>
            <strong v-if="e.actor_kind === 'agent'" class="agent" data-testid="journal-agent" :title="e.actor_email">agent {{ e.agent_name }} for {{ actorLabel(e.actor_email) }}</strong>
            <strong v-else :title="e.actor_email">{{ actorLabel(e.actor_email) }}</strong>
            <span>{{ describeEvent(e, nameOf) }}</span>
          </div>
          <div v-if="dividerAfter === e.id" class="divider muted" data-testid="journal-last-visit">— your last visit · {{ formatDate(lastVisit) }} —</div>
        </template>
        <p v-if="!journal.length" class="muted">
          {{ query.trim() ? 'No line matches the search.' : sinceVisit ? 'Nothing new since your last visit.' : 'Nothing recorded yet.' }}
        </p>
        <button v-if="store.eventsMore" class="link-btn" :disabled="loadingOlder" data-testid="journal-older" @click="loadOlder">
          {{ loadingOlder ? 'Loading…' : 'Load older events' }}
        </button>
      </div>

      <CaseMessagesPanel v-else-if="tab === 'messages'" @select-item="pickItem" @focus-entity="emit('focus-entity', $event)" />

      <CaseTasksPanel v-else-if="tab === 'tasks'" />

      <div v-else-if="tab === 'suggestions'" class="suggestions" data-testid="suggestions-panel">
        <div v-for="[key, g] in bySource" :key="key" class="sugg-group" :data-testid="`suggestion-group-${key}`">
          <strong>{{ g.label }}</strong> <span class="muted">{{ g.annotations.length + g.items.length }}</span>
          <span v-if="canEdit" class="row">
            <button class="link-btn ok" :disabled="busy" :data-testid="`suggestions-confirm-${key}`" @click="decideAll(g, 'confirmed')">✓ Confirm all</button>
            <button class="link-btn danger" :disabled="busy" :data-testid="`suggestions-reject-${key}`" @click="decideAll(g, 'rejected')">✕ Reject all</button>
          </span>
          <ul class="sugg-rows">
            <li v-for="r in g.rows" :key="r.id" :data-testid="`suggestion-row-${r.id}`">
              <button v-if="r.entity" class="link-btn" title="Show the entity on the canvas" @click="emit('focus-entity', r.entity)">{{ r.text }}</button>
              <span v-else>{{ r.text }}</span>
              <span v-if="r.reason" class="muted"> — {{ r.reason }}</span>
              <span v-if="canEdit" class="row">
                <button class="link-btn ok" :disabled="busy" :aria-label="`Confirm: ${r.text}`" :data-testid="`suggestion-row-confirm-${r.id}`" @click="decideOne(r, 'confirmed')">✓</button>
                <button class="link-btn danger" :disabled="busy" :aria-label="`Reject: ${r.text}`" :data-testid="`suggestion-row-reject-${r.id}`" @click="decideOne(r, 'rejected')">✕</button>
              </span>
            </li>
          </ul>
        </div>
        <p v-if="!bySource.length" class="muted">No suggestions to review.</p>
      </div>

      <AnalysisResultPanel
        v-else-if="tab === 'result' && activeItem"
        :item="activeItem"
        :can-edit="canEdit"
        :trace-view="traceView"
        :focus="filters.window"
        @close="emit('close-analysis')"
        @rerun="emit('rerun', $event)"
        @update:trace-view="emit('update:traceView', $event)"
      />
    </div>
  </section>
</template>

<style scoped>
/* Not `.strip`: the view has a class of that name, and its scoped styles reach this root. */
.case-strip {
  display: flex;
  flex-direction: column;
  max-height: 300px;
  border-top: 1px solid var(--border-color);
  background: var(--color-surface);
  font-size: 13px;
}

.case-strip.collapsed {
  max-height: none;
}

.tabs {
  display: flex;
  gap: 4px;
  padding: 0 12px;
  border-bottom: 1px solid var(--border-color);
}

.tabs button {
  padding: 6px 10px;
  border: 0;
  border-bottom: 2px solid transparent;
  background: none;
  font: inherit;
  font-size: 12px;
  cursor: pointer;
  color: var(--text-color);
}

.tabs button.active {
  font-weight: 600;
  border-bottom-color: var(--color-primary);
}

.collapse {
  margin-left: auto;
}

.body {
  min-height: 0;
  overflow-y: auto;
}

.muted {
  color: var(--text-muted);
  font-size: 12px;
}

.empty {
  padding: 12px;
}

.journal {
  padding: 6px 12px;
}

.filter {
  display: flex;
  gap: 4px;
  margin-bottom: 4px;
}

.filter button {
  padding: 2px 8px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-pill);
  background: none;
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}

.filter button.on {
  border-color: var(--color-primary);
  color: var(--color-primary);
  font-weight: 600;
}

.filter .kind {
  padding: 2px 6px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-pill);
  background: none;
  font: inherit;
  font-size: 12px;
}

.journal-row.new {
  box-shadow: inset 3px 0 0 var(--color-primary-accent);
  padding-left: 6px;
}

.journal-row .agent {
  color: var(--color-agent);
}

.divider {
  padding: 2px 0;
  text-align: center;
  border-top: 1px dashed var(--border-color);
}

.journal-row {
  display: flex;
  gap: 10px;
  padding: 3px 0;
}

.journal-row.clickable {
  cursor: pointer;
}

.journal-row.clickable:hover {
  background: var(--color-bg-subtle);
}

.suggestions {
  padding: 8px 12px;
}

.sugg-group {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  padding: 4px 0;
}

.sugg-group .row {
  display: flex;
  gap: 10px;
  margin-left: auto;
}

.link-btn {
  padding: 0;
  border: none;
  background: none;
  font: inherit;
  font-size: 12px;
  color: var(--color-primary);
  cursor: pointer;
}

.link-btn.ok {
  color: #15803d;
}

.link-btn.danger {
  color: var(--color-error);
}

.sugg-rows {
  flex-basis: 100%;
  list-style: none;
  margin: 4px 0 8px;
  padding: 0 0 0 12px;
  font-size: 12px;
}

.sugg-rows li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
  min-height: 24px;
}

.sugg-rows .link-btn.ok,
.sugg-rows .link-btn.danger {
  min-width: 24px;
  min-height: 24px;
}
</style>
