/**
 * Who works on the open case and what waits for whom: the threads and the summary
 * (needs you, agents, changes since the last visit). Follows the case's journal:
 * whatever adds a line to it, here or from an agent, refreshes both.
 */
import { computed, ref, watch } from 'vue';
import { defineStore } from 'pinia';
import { api } from '@/services/api';
import { useInvestigationStore } from '@/stores/investigation';
import { lastVisit } from '@/utils/caseVisit';
import { getErrorMessage } from '@/utils/errorMessage';
import type { CaseCollaboration, CaseThread, PostMessageRequest } from '@/types/caseTeam';

const EMPTY: CaseCollaboration = { needs_you: [], agents: [], changes: [] };

export const useCaseTeamStore = defineStore('caseTeam', () => {
  const investigation = useInvestigationStore();
  const threads = ref<CaseThread[]>([]);
  const summary = ref<CaseCollaboration>(EMPTY);
  const error = ref<string | null>(null);
  /** The thread the Messages tab shows, and whether the Origin view covers the canvas. */
  const openThreadId = ref<string | null>(null);
  const originOpen = ref(false);

  const caseId = computed(() => investigation.current?.id ?? null);
  const lastEventId = computed(() => investigation.events[investigation.events.length - 1]?.id ?? null);
  const needs = computed(() => summary.value.needs_you);
  const openThreads = computed(() => threads.value.filter((t) => t.state === 'open'));
  /** Suggestions agents argue about: listed under "Needs you", not counted again as suggestions. */
  const disputed = computed(() => new Set(needs.value.filter((n) => n.type === 'disagreement').map((n) => n.id)));

  let asked = 0;
  async function refresh() {
    const id = caseId.value;
    if (!id) return;
    const mine = ++asked;
    try {
      const [t, s] = await Promise.all([api.getCaseThreads(id), api.getCaseCollaboration(id, lastVisit(id))]);
      if (mine !== asked) return; // a later refresh, or another case
      threads.value = t ?? [];
      summary.value = s ?? EMPTY;
      error.value = null;
    } catch (e) {
      if (mine === asked) error.value = getErrorMessage(e, 'Could not load what the agents and people are doing');
    }
  }

  watch(caseId, () => {
    asked++;
    threads.value = [];
    summary.value = EMPTY;
    error.value = null;
    openThreadId.value = null;
    originOpen.value = false;
  });
  watch([caseId, lastEventId, () => lastVisit(caseId.value)], () => void refresh(), { immediate: true });

  /** Posts and lets the journal bring the rest. */
  async function post(body: PostMessageRequest): Promise<CaseThread> {
    const thread = await api.postCaseMessage(caseId.value!, body);
    put(thread);
    void investigation.fetchEvents();
    return thread;
  }

  async function setState(thread: CaseThread, state: 'open' | 'resolved') {
    put(await api.setCaseThreadState(caseId.value!, thread.id, state));
    void investigation.fetchEvents();
  }

  function put(thread: CaseThread) {
    threads.value = [thread, ...threads.value.filter((t) => t.id !== thread.id)];
  }

  /** `sources`: the versions the person was shown; the server refuses when one moved on. */
  async function stillValid(itemId: string, sources: { item_id: string; version: number }[]) {
    await api.checkCaseItemSources(caseId.value!, itemId, sources);
    await Promise.all([investigation.fetchItems(), investigation.fetchEvents()]);
  }

  /** The open task that asks an agent to redo an item, when someone already asked. */
  const redoTask = (itemId: string) => investigation.tasks.find((t) => t.value.state === 'open' && t.targets.includes(itemId)) ?? null;

  return { threads, summary, error, needs, openThreads, disputed, openThreadId, originOpen, lastEventId, refresh, post, setState, stillValid, redoTask };
});
