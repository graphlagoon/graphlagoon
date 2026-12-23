import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render } from '@testing-library/vue';
import { flushPromises } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import { useAuthStore } from '@/stores/auth';
import { useCaseTeamStore } from '@/stores/caseTeam';
import { useInvestigationStore } from '@/stores/investigation';
import TeamSummary from '../TeamSummary.vue';
import ItemHistory from '../ItemHistory.vue';
import DiscussionThread from '../DiscussionThread.vue';
import DiscussionBoard from '../DiscussionBoard.vue';
import ItemOrigin from '../ItemOrigin.vue';
import AgentLanes from '../AgentLanes.vue';
import DecisionStoryCard from '../DecisionStoryCard.vue';

const api = vi.hoisted(() => ({
  getCaseThreads: vi.fn(async () => [] as any[]),
  getCaseCollaboration: vi.fn(async () => ({ needs_you: [], agents: [], changes: [] }) as any),
  getCaseItemHistory: vi.fn(),
  getDecisionStory: vi.fn(),
  postCaseMessage: vi.fn(),
  setCaseThreadState: vi.fn(),
  searchCaseMessages: vi.fn(),
  downloadDiscussions: vi.fn(async () => ({ blob: new Blob(['x']), filename: 'discussions.md' })),
  checkCaseItemSources: vi.fn(async () => ({})),
  getInvestigationEvents: vi.fn(async () => []),
  getInvestigationItems: vi.fn(async () => []),
  getInvestigationAnnotations: vi.fn(async () => []),
  createInvestigationAnnotation: vi.fn(async (_id: string, a: any) => ({ id: 'task', status: 'confirmed', targets: [], ...a })),
  setInvestigationAnnotationStatus: vi.fn(async () => ({})),
}));
vi.mock('@/services/api', () => ({ api }));

const ANA = 'ana@x.com';
const AT = '2026-12-23T10:00:00';
const agent = (agent_name: string, author_email = ANA) => ({ author_kind: 'agent', author_email, agent_name });
const said = (id: string, by: object, o: object = {}) => ({ id, text: id, at: AT, status: 'confirmed', relayed: false, ...by, ...o });
const thread = (o: object = {}) => ({ id: 't1', target: null, state: 'open', waiting_for: null, messages: [said('ok?', agent('extractor'))], last_at: AT, ...o }) as any;
const ITEM = { id: 'g', kind: 'document', subkind: 'markdown', title: 'Trace', tags: [], status: 'confirmed', ...agent('tracer', 'bruno@x.com'), current_version: 2, position: 0, accessible: true, pinned: [], provenance: {}, latest: { version: 2, created_by: ANA, ...agent('tracer'), based_on: [{ item_id: 's', version: 1 }] } } as any;

beforeEach(async () => {
  setActivePinia(createPinia());
  vi.clearAllMocks();
  useAuthStore().$patch({ email: ANA } as any);
  const store = useInvestigationStore();
  store.current = { id: 'inv', has_write_access: true, status: 'analysis' } as any;
  store.items = [ITEM, { ...ITEM, id: 's', title: 'Statement', current_version: 2, latest: { version: 2, based_on: [] } }] as any;
  useCaseTeamStore();
  await flushPromises();
});

describe('TeamSummary', () => {
  it('takes no room when nobody else is on the case', () => {
    expect(render(TeamSummary, { props: { canEdit: true } }).queryByTestId('team-summary')).toBeNull();
  });

  it('says what to do about each need, and asks the agent that wrote it to redo what went out of date', async () => {
    useCaseTeamStore().summary = {
      needs_you: [
        { type: 'disagreement', id: 'a1', thread_id: 't9', text: '', at: AT, annotation: { kind: 'same_as', targets: ['88-1', '4471-0'], value: {}, status: 'suggested', reason: 'same phone', ...agent('tracer', 'bruno@x.com') }, positions: [{ ...agent('reviewer'), stance: 'disagree', text: 'different tax id', at: AT, thread_id: 't9' }] },
        { type: 'question', id: 't1', thread_id: 't1', from: 'agent extractor', text: 'Can the bank confirm?', at: AT },
        { type: 'outdated', id: 'g', item_id: 'g', text: '', at: AT, sources: [{ item_id: 's', title: 'Statement', version: 1, current_version: 2 }] },
      ],
      agents: [{ name: 'tracer', for: 'bruno@x.com', versions: 2, last_at: AT, working: { task_id: 'x', title: 'Redo the trace', until: '2026-12-23T14:40:00' } }],
      changes: [],
    } as any;
    const { getByTestId, getAllByTestId, emitted } = render(TeamSummary, { props: { canEdit: true } });
    const argued = getByTestId('need-disagreement').textContent!;
    expect(argued).toContain('tracer for bruno@x.com');
    expect(argued).toContain('reviewer for you');
    expect(argued).toContain('different tax id');
    expect(getByTestId('team-agents').textContent).toContain('working until 14:40');
    await fireEvent.click(getAllByTestId('need-open')[0]);
    await fireEvent.click(getAllByTestId('need-open')[1]);
    expect(emitted()['open-thread']).toEqual([['t9'], ['t1']]);
    await fireEvent.click(getByTestId('need-redo'));
    await flushPromises();
    expect(api.createInvestigationAnnotation).toHaveBeenCalledWith('inv', expect.objectContaining({
      kind: 'task', targets: ['g'], value: expect.objectContaining({ assignee_kind: 'agent', agent_name: 'tracer', title: expect.stringContaining('Statement is now v2') }),
    }));
  });
});

describe('DiscussionThread', () => {
  it('replies, and passes on what an agent never read', async () => {
    const t = thread({ waiting_for: { kind: 'agent', who: 'extractor', since: '2020-01-01T00:00:00', answered: true } });
    api.postCaseMessage.mockResolvedValue(t);
    const { getByTestId } = render(DiscussionThread, { props: { about: 'x', thread: t, canWrite: true } });
    expect(getByTestId('thread-turn').textContent).toContain('Not read by extractor');
    await fireEvent.click(getByTestId('thread-pass-on'));
    expect(api.postCaseMessage).toHaveBeenLastCalledWith('inv', { text: 'Can another agent take this?', to: 'agents', reply_to: 't1' });
    await flushPromises();
    await fireEvent.update(getByTestId('thread-reply'), ' Yes ');
    await fireEvent.click(getByTestId('thread-send'));
    expect(api.postCaseMessage).toHaveBeenLastCalledWith('inv', { text: 'Yes', reply_to: 't1' });
  });

  it('asks only the person an agent spoke for whether they said it', () => {
    const relay = (email: string) => thread({ messages: [said('ok?', agent('extractor')), said('Ana said yes', agent('extractor', email), { status: 'suggested', relayed: true })] });
    const mine = render(DiscussionThread, { props: { about: 'x', thread: relay(ANA), canWrite: true } });
    expect(mine.getByTestId('relay-confirm')).toBeTruthy();
    mine.unmount();
    expect(render(DiscussionThread, { props: { about: 'x', thread: relay('bruno@x.com'), canWrite: true } }).queryByTestId('relay-confirm')).toBeNull();
  });

  it('lets a person decide the suggestion it argues about; a reader only reads', async () => {
    useInvestigationStore().annotations = [{ id: 'a1', kind: 'same_as', status: 'suggested', targets: ['x', 'y'], value: {}, ...agent('tracer') }] as any;
    const { getByTestId, queryByTestId, rerender } = render(DiscussionThread, { props: { about: 'x', thread: thread({ target: 'a1' }), canWrite: true } });
    await fireEvent.click(getByTestId('thread-reject'));
    expect(api.setInvestigationAnnotationStatus).toHaveBeenCalledWith('inv', 'a1', 'rejected');
    await rerender({ canWrite: false });
    expect(queryByTestId('thread-decide')).toBeNull();
    expect(queryByTestId('thread-reply')).toBeNull();
  });
});

describe('ItemHistory', () => {
  const HISTORY = {
    item_id: 'g', title: 'Trace', current_version: 2, based_on: [{ item_id: 's', title: 'Statement', version: 1, current_version: 2 }],
    outdated_sources: [{ item_id: 's', title: 'Statement', version: 1, current_version: 2 }], used_by: [],
    positions: [{ ...agent('reviewer'), stance: 'agree', text: 'ok', at: AT, thread_id: 'x' }, { ...agent('extractor'), stance: 'agree', text: 'ok', at: AT, thread_id: 'y' }],
    open_questions: [{ thread_id: 'q', item_id: 's', title: 'Statement', text: 'Can the bank confirm?' }],
    entries: [{ type: 'version', at: AT, version: 2, ...agent('tracer'), based_on: [{ title: 'Statement', version: 1 }] }],
  };
  it('warns before someone trusts it: not independent, still asked, out of date', async () => {
    api.getCaseItemHistory.mockResolvedValue(HISTORY);
    const { getByTestId } = render(ItemHistory, { props: { item: ITEM, canEdit: true } });
    await flushPromises();
    expect(getByTestId('item-positions').textContent).toContain('2 agree with v2');
    expect(getByTestId('item-positions').textContent).toContain('both act for you');
    expect(getByTestId('item-open-question').textContent).toContain('on Statement, which this uses');
    await fireEvent.click(getByTestId('outdated-valid'));
    expect(api.checkCaseItemSources).toHaveBeenCalledWith('inv', 'g', [{ item_id: 's', version: 2 }]);
  });

  it('takes a position on the item with the text as its reason', async () => {
    api.getCaseItemHistory.mockResolvedValue({ ...HISTORY, outdated_sources: [], positions: [], open_questions: [] });
    api.postCaseMessage.mockResolvedValue(thread());
    const { getByTestId, queryByTestId } = render(ItemHistory, { props: { item: ITEM, canEdit: true } });
    await flushPromises();
    expect(queryByTestId('item-outdated')).toBeNull();
    await fireEvent.update(getByTestId('item-comment'), 'the refund is missing');
    await fireEvent.click(getByTestId('item-disagree'));
    expect(api.postCaseMessage).toHaveBeenCalledWith('inv', { text: 'the refund is missing', target: 'g', stance: 'disagree', item_version: 2 });
  });
});

describe('DiscussionThread, read as a forum', () => {
  it('answers the very message, and shows both sides on the current version', async () => {
    const t = thread({ target: 'g', title: 'One owner?', messages: [said('t1', agent('reviewer'), { stance: 'disagree', item_version: 2, text: 'another tax id' }), said('m2', agent('kyc'), { parent: 't1' })] });
    const other = thread({ id: 't8', target: 'g', state: 'resolved', messages: [said('t8', agent('extractor'), { stance: 'agree', item_version: 2, text: 'the bank file agrees' })] });
    useCaseTeamStore().threads = [t, other];
    api.postCaseMessage.mockResolvedValue(t);
    const { getByTestId } = render(DiscussionThread, { props: { about: 'Trace v2', thread: t, canWrite: true } });
    expect(getByTestId('discussion-title').textContent).toBe('One owner?');
    const sides = getByTestId('discussion-sides').textContent!;
    expect(sides).toContain('wrote v2');
    expect(sides).toContain('another tax id');
    expect(sides).toContain('the bank file agrees');
    await fireEvent.click(getByTestId('reply-to-m2'));
    expect(getByTestId('replying-to').textContent).toContain('Replying to kyc');
    await fireEvent.update(getByTestId('thread-reply'), 'Write both facts');
    await fireEvent.click(getByTestId('thread-send'));
    expect(api.postCaseMessage).toHaveBeenLastCalledWith('inv', { text: 'Write both facts', reply_to: 'm2' });
  });
});

describe('DiscussionBoard', () => {
  it('puts what waits for you first, filters, opens one and starts one with a title', async () => {
    useCaseTeamStore().threads = [
      thread({ id: 't2', last_at: '2026-12-23T12:00:00', messages: [said('mine', { author_kind: 'human', author_email: ANA })] }),
      thread({ waiting_for: { kind: 'human', who: ANA, since: AT, answered: false } }),
      thread({ id: 't3', state: 'resolved' }),
    ];
    api.postCaseMessage.mockResolvedValue(thread({ id: 't4' }));
    const { getByTestId, queryByTestId, getAllByTestId, emitted } = render(DiscussionBoard, { props: { threadId: null } });
    expect(getAllByTestId(/^discussion-open-/).map((e) => e.dataset.testid)).toEqual(['discussion-open-t1', 'discussion-open-t2']);
    expect(queryByTestId('discussion-t3')).toBeNull();
    await fireEvent.click(getByTestId('discussion-open-t2'));
    expect(emitted().open).toEqual([['t2']]); // once: the card and its title are one target
    await fireEvent.click(getByTestId('discussion-new'));
    await fireEvent.update(getByTestId('discussion-new-title'), 'Which file?');
    await fireEvent.update(getByTestId('discussion-new-target'), 'g');
    await fireEvent.click(getByTestId('discussion-new-send'));
    await flushPromises();
    expect(api.postCaseMessage).toHaveBeenCalledWith('inv', { title: 'Which file?', text: 'Which file?', target: 'g', to: 'agents' });
    expect(emitted().open).toEqual([['t2'], ['t4']]);
  });

  it('searches open and closed ones, then every case on request, and forgets that when the words change', async () => {
    useCaseTeamStore().threads = [
      thread({ messages: [said('t1', agent('kyc'), { text: 'Which file?' }), said('m2', agent('extractor'), { text: 'The register has 415 555-0100', parent: 't1' })] }),
      thread({ id: 't2', state: 'resolved', title: 'Phone 555', messages: [said('t2', agent('kyc'), { text: 'other' })] }),
      thread({ id: 't3', messages: [said('t3', agent('kyc'), { text: 'nothing' })] }),
    ];
    api.searchCaseMessages.mockResolvedValue({ more: false, hits: [
      { investigation_id: 'inv', message_id: 'm2', thread_id: 't1', case_title: 'This', title: 'x', snippet: 's', at: AT, state: 'open', ...agent('kyc') },
      { investigation_id: 'inv9', message_id: 'm9', thread_id: 't9', case_title: 'Older case', title: 'Same phone', snippet: '555 again', at: AT, state: 'open', ...agent('kyc') },
    ] });
    const RouterLink = { props: ['to'], template: '<a :href="to"><slot /></a>' };
    const { getByTestId, queryByTestId } = render(DiscussionBoard, { props: { threadId: null }, global: { stubs: { RouterLink } } });
    await fireEvent.update(getByTestId('discussions-search'), '555');
    expect(getByTestId('discussion-t1').textContent).toContain('extractor for you: “The register has 415 555-0100”');
    expect(getByTestId('discussion-t2')).toBeTruthy(); // closed, and only its title says it
    expect(queryByTestId('discussion-t3')).toBeNull();
    await fireEvent.click(getByTestId('discussions-search-all'));
    await flushPromises();
    expect(getByTestId('hit-m9').getAttribute('href')).toBe('/investigations/inv9?mode=discussions&thread=t9');
    expect(queryByTestId('hit-m2')).toBeNull(); // this case's are above already
    await fireEvent.update(getByTestId('discussions-search'), '555-');
    expect(queryByTestId('hit-m9')).toBeNull();
  });

  it('downloads all of them', async () => {
    useCaseTeamStore().threads = [thread()];
    URL.createObjectURL = vi.fn(() => 'blob:x');
    URL.revokeObjectURL = vi.fn();
    const { getByTestId } = render(DiscussionBoard, { props: { threadId: null } });
    await fireEvent.click(getByTestId('discussions-json'));
    await flushPromises();
    expect(api.downloadDiscussions).toHaveBeenCalledWith('inv', 'json');
  });

  it('does not repeat a lone objection above itself', () => {
    const t = thread({ target: 'g', messages: [said('t1', agent('reviewer'), { stance: 'disagree', item_version: 2 })] });
    useCaseTeamStore().threads = [t];
    expect(render(DiscussionBoard, { props: { threadId: 't1' } }).queryByTestId('discussion-sides')).toBeNull();
  });

  it('says so when a link names a discussion the case does not have', () => {
    expect(render(DiscussionBoard, { props: { threadId: 'gone' } }).getByTestId('discussion-gone')).toBeTruthy();
  });
});

describe('ItemOrigin and AgentLanes', () => {
  it('draws the case\'s sources, marks what is out of date and opens an item', async () => {
    useInvestigationStore().items = [{ ...ITEM, outdated_sources: [{ item_id: 's' }] }, useInvestigationStore().items[1]] as any;
    const { getByTestId, emitted } = render(ItemOrigin);
    expect(getByTestId('origin-g').textContent).toContain('Out of date');
    await fireEvent.click(getByTestId('origin-s'));
    expect((emitted().select[0] as any)[0].id).toBe('s');
  });

  it('explains an empty lane view', () => {
    expect(render(AgentLanes, { props: { events: [] } }).getByTestId('agent-lanes-empty')).toBeTruthy();
  });
});

describe('DecisionStoryCard', () => {
  it('says what was not recorded instead of showing it as fine', async () => {
    api.getDecisionStory.mockResolvedValue({
      decision: { id: 'd', number: 1, outcome_label: 'Report', rationale: 'enough', decided_by: ANA, decided_at: AT, evidence: [] },
      rests_on: [{ item_id: 'g', title: 'Trace', version: 1, label: 'E1', pinned: true, at: AT, based_on: [], sources_recorded: false, from_file: false, outdated: [], threads: [thread({ messages: [said('refund missing', agent('reviewer'), { stance: 'disagree', item_version: 1 })] })], ...agent('tracer') }],
      settled: [], participants: [{ ...agent('tracer'), versions: 1, messages: 0, reviewed: 0, decisions: 0 }],
      checks: { record_intact: true, hash_covers_agents: false, outdated: [], outdated_not_used: [{ item_id: 'r', title: 'Report', version: 1 }], not_pinned: [], sources_not_recorded: [{ item_id: 'g', title: 'Trace' }], open_threads: [{ thread_id: 't', text: 'ok?' }] },
    });
    const { getByTestId } = render(DecisionStoryCard, { props: { caseId: 'inv', decisionId: 'd' } });
    await flushPromises();
    const checks = getByTestId('story-checks').textContent!;
    expect(checks).toContain('evidence are intact');
    expect(checks).toContain('Decided before the record protected which agent did what');
    expect(checks).toContain('Source not recorded: Trace');
    expect(checks).toContain('Out of date in the case then, and not used here: Report');
    expect(checks).toContain('Still open when decided: question: “ok?”');
    expect(getByTestId('story-g').textContent).toContain('disagreed with v1');
  });
});
