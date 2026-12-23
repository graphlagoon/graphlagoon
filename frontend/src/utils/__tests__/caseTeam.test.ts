import { describe, expect, it } from 'vitest';
import { boardOrder, commentTree, laneMarks, matchIn, positionsOn, threadTitle, originGraph, samePerson, turnLabel } from '@/utils/caseTeam';

const NOW = Date.parse('2026-12-23T12:00:00');
const thread = (waiting_for: unknown, state = 'open', resolved_by: unknown = null) => ({ id: 't', state, waiting_for, resolved_by, messages: [], last_at: '' }) as any;

describe('turnLabel', () => {
  it('says whose turn it is, and when an agent has not come back', () => {
    const w = (o: object) => turnLabel(thread({ kind: 'agent', who: 'extractor', since: '2026-12-23T11:00:00', answered: true, ...o }), 'ana', NOW);
    expect(w({ kind: 'human', who: 'ana', answered: false })).toEqual({ tone: 'you', text: 'Question for you' });
    expect(w({ kind: 'human', who: 'bruno' }).text).toBe('Waiting for bruno');
    expect(w({})).toEqual({ tone: 'waiting', text: 'Waiting for extractor' });
    expect(w({ since: '2026-12-20T11:00:00' })).toEqual({ tone: 'stale', text: 'Not read by extractor for 3 days' });
    expect(w({ since: '2026-12-20T11:00:00', read_at: '2026-12-20T12:00:00' }).tone).toBe('waiting');
    expect(w({ who: null }).text).toBe('Waiting for any agent');
    expect(turnLabel(thread(null, 'resolved', { author_kind: 'agent', agent_name: 'extractor' }), 'ana').text).toBe('Closed by extractor');
  });
});

describe('samePerson', () => {
  const a = (agent_name: string, author_email: string) => ({ author_kind: 'agent' as const, agent_name, author_email });
  it('warns only when every opinion comes from one person\'s agents', () => {
    expect(samePerson([a('x', 'ana'), a('y', 'ana')], 'ana')).toBe('both act for you');
    expect(samePerson([a('x', 'ana'), a('y', 'bruno')], 'ana')).toBeNull();
    expect(samePerson([a('x', 'ana')], 'ana')).toBeNull();
    expect(samePerson([a('x', 'ana'), { author_kind: 'human', author_email: 'ana' }], 'ana')).toBeNull();
  });
});

describe('originGraph', () => {
  const item = (id: string, based: [string, number][] = [], outdated: string[] = []) =>
    ({ id, title: id, subkind: 'markdown', latest: { based_on: based.map(([item_id, version]) => ({ item_id, version })) }, outdated_sources: outdated.map((item_id) => ({ item_id })) }) as any;
  it('puts each item right of its sources and marks what is out of date', () => {
    const g = originGraph([item('report', [['trace', 1], ['gone', 1]], ['trace']), item('trace', [['statement', 3]]), item('statement'), item('note')]);
    expect(Object.fromEntries(g.nodes.map((n) => [n.item.id, n.column]))).toEqual({ report: 2, trace: 1, statement: 0 });
    expect(g.edges.map((e) => [e.from, e.to, e.outdated])).toEqual([['trace', 'report', true], ['statement', 'trace', false]]);
    expect(g.unlinked.map((i) => i.id)).toEqual(['note']);
  });
  it('ends on a cycle', () => {
    expect(originGraph([item('a', [['b', 1]]), item('b', [['a', 1]])]).nodes).toHaveLength(2);
  });
});

describe('laneMarks', () => {
  const ev = (id: string, kind: string, payload: object, agent: string | null = 'tracer') =>
    ({ id, at: `2026-12-23T10:0${id}:00`, kind, payload, actor_email: 'ana', actor_kind: agent ? 'agent' : 'human', agent_name: agent }) as any;
  it('orders the steps, one lane per agent, and links a version to what it was made from', () => {
    const r = laneMarks([
      ev('3', 'message.posted', { annotation_id: 't', targets: ['g'], value: { stance: 'disagree', item_version: 1, text: 'x' } }, 'reviewer'),
      ev('1', 'item.version_added', { item_id: 's', title: 'Statement', version: 1 }),
      ev('2', 'item.version_added', { item_id: 'g', title: 'Trace', version: 1, based_on: [{ item_id: 's', version: 1 }] }),
      ev('4', 'case.updated', { title: 'x' }),
      ev('5', 'decision.recorded', { outcome_label: 'Report' }, null),
    ], (id) => (id === 'g' ? 'Trace' : id));
    expect(r.lanes.map((l) => l.name)).toEqual(['tracer', 'reviewer', null]);
    expect(r.marks.map((m) => m.text)).toEqual(['Statement v1', 'Trace v1', 'disagrees: Trace v1', 'decided Report']);
    expect(r.arrows).toEqual([{ from: '1', to: '2' }]);
  });
});

describe('discussions', () => {
  const msg = (id: string, o: object = {}) => ({ id, text: id, at: id, status: 'confirmed', author_kind: 'agent', author_email: 'ana', agent_name: 'a', relayed: false, ...o }) as any;
  it('names one by its title, or by its first sentence', () => {
    const t = (o: object) => threadTitle({ messages: [msg('1', { text: 'One owner? The register says no.' })], ...o } as any);
    expect(t({ title: 'Owners' })).toBe('Owners');
    expect(t({})).toBe('One owner?');
    expect(threadTitle({ messages: [msg('1', { text: 'x'.repeat(200) })] } as any)).toHaveLength(88);
  });
  it('finds what was said, whole words around it, or in the title', () => {
    const t = { title: 'Phones', messages: [msg('1', { text: `${'word '.repeat(30)}415 555-0100 ${'tail '.repeat(40)}` })] } as any;
    expect(matchIn(t, '555-01')!.text).toMatch(/^…word .*415 555-0100 tail .*tail…$/);
    expect(matchIn(t, 'PHONES')!.text).toBe('');
    expect(matchIn(t, 'nowhere')).toBeNull();
  });
  it('puts each message under the one it answers, keeps orphans and stops indenting', () => {
    const chain = ['b', 'c', 'd', 'e', 'f', 'g'].map((id, i, all) => msg(id, { parent: i ? all[i - 1] : 'a' }));
    const tree = commentTree([msg('a'), ...chain, msg('h', { parent: 'gone' }), msg('i', { parent: 'b' })]);
    expect(tree.map((c) => `${c.message.id}${c.depth}`)).toEqual(['a0', 'b1', 'c2', 'd3', 'e4', 'f4', 'g4', 'i2', 'h1']);
  });
  it('takes each author\'s latest position on the current version', () => {
    const threads = [{ target: 'x', messages: [msg('1', { stance: 'disagree', item_version: 1 }), msg('2', { stance: 'agree', item_version: 2 }), msg('3', { stance: 'disagree', item_version: 2, agent_name: 'b' })] }, { target: 'y', messages: [msg('4', { stance: 'agree' })] }] as any;
    expect(positionsOn(threads, 'x', 2).map((m) => m.id)).toEqual(['2', '3']);
  });
  it('orders: yours, argued, latest', () => {
    const t = (id: string, last_at: string, o: object = {}) => ({ id, state: 'open', last_at, messages: [msg(id)], ...o }) as any;
    const mine = t('mine', '1', { waiting_for: { kind: 'human', who: 'ana', since: '2026-12-23' } });
    const argued = t('argued', '2', { messages: [msg('x', { stance: 'disagree' })] });
    expect(boardOrder([t('old', '3'), t('new', '4'), argued, mine], 'ana').map((x) => x.id)).toEqual(['mine', 'argued', 'new', 'old']);
  });
});
