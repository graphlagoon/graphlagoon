import { describe, expect, it } from 'vitest';
import { laneMarks, originGraph, samePerson, turnLabel } from '@/utils/caseTeam';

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
