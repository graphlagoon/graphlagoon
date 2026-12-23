/**
 * How the work of agents and people on a case is laid out: whose turn a thread is,
 * where each artifact came from (columns, left to right) and who did what in order
 * (one lane per agent). Pure: the components only draw it.
 */
import type { CaseThread, MessageAuthor } from '@/types/caseTeam';
import type { CaseItem, InvestigationEvent } from '@/types/investigation';

const DAY = 86_400_000;
/** An agent that has not read its answer for this long probably will not. */
export const STALE_DAYS = 2;

export interface TurnLabel {
  tone: 'you' | 'waiting' | 'stale' | 'open' | 'closed';
  text: string;
}

export function turnLabel(t: CaseThread, me: string | null | undefined, now = Date.now()): TurnLabel {
  if (t.state === 'resolved') {
    const by = t.resolved_by;
    if (!by && t.messages[0]?.stance) return { tone: 'closed', text: 'Position' };
    const who = !by ? '' : by.author_kind === 'agent' ? ` by ${by.agent_name ?? 'an agent'}` : ` by ${by.author_email === me ? 'you' : by.author_email}`;
    return { tone: 'closed', text: `Closed${who}` };
  }
  const w = t.waiting_for;
  if (!w) return { tone: 'open', text: 'Open' };
  if (w.kind === 'human') return w.who === me ? { tone: 'you', text: w.answered ? 'Answer for you' : 'Question for you' } : { tone: 'waiting', text: `Waiting for ${w.who}` };
  const who = w.who ?? 'any agent';
  const days = Math.floor((now - Date.parse(w.since)) / DAY);
  if (!w.read_at && days >= STALE_DAYS) return { tone: 'stale', text: `Not read by ${who} for ${days} days` };
  return { tone: 'waiting', text: `Waiting for ${who}${w.read_at ? ' · read' : ''}` };
}

/** Agents that agree but act for one person are not independent opinions: say so. */
export function samePerson(authors: MessageAuthor[], me: string | null | undefined): string | null {
  const agents = authors.filter((a) => a.author_kind === 'agent');
  if (agents.length < 2 || agents.length !== authors.length || new Set(agents.map((a) => a.author_email)).size > 1) return null;
  const who = agents[0].author_email === me ? 'you' : agents[0].author_email;
  return `${agents.length === 2 ? 'both' : 'all'} act for ${who}`;
}

// --- origin -----------------------------------------------------------------------

export interface OriginNode {
  item: CaseItem;
  column: number;
  row: number;
}
export interface OriginEdge {
  from: string;
  to: string;
  version: number;
  outdated: boolean;
}

/** Items that rest on others or that others rest on; an item sits right of all its sources. */
export function originGraph(items: CaseItem[]): { nodes: OriginNode[]; edges: OriginEdge[]; unlinked: CaseItem[] } {
  const byId = new Map(items.map((i) => [i.id, i]));
  const edges: OriginEdge[] = items.flatMap((i) =>
    (i.latest?.based_on ?? [])
      .filter((s) => byId.has(s.item_id))
      .map((s) => ({ from: s.item_id, to: i.id, version: s.version, outdated: (i.outdated_sources ?? []).some((o) => o.item_id === s.item_id) })),
  );
  const linked = new Set(edges.flatMap((e) => [e.from, e.to]));
  const column = new Map<string, number>();
  // Two items may each rest on an older version of the other: a cycle stops where it closes.
  const place = (id: string, path: Set<string>): number => {
    if (column.has(id)) return column.get(id)!;
    if (path.has(id)) return -1;
    const next = new Set(path).add(id);
    const at = Math.max(-1, ...edges.filter((e) => e.to === id).map((e) => place(e.from, next))) + 1;
    column.set(id, at);
    return at;
  };
  const rows: number[] = [];
  const nodes = items
    .filter((i) => linked.has(i.id))
    .map((item) => {
      const c = place(item.id, new Set());
      rows[c] = (rows[c] ?? -1) + 1;
      return { item, column: c, row: rows[c] };
    });
  return { nodes, edges, unlinked: items.filter((i) => !linked.has(i.id) && i.subkind !== 'brief') };
}

// --- lanes ------------------------------------------------------------------------

export interface LaneMark {
  id: string;
  lane: string;
  column: number;
  at: string;
  tone: 'made' | 'agree' | 'disagree' | 'ask' | 'took' | 'settled' | 'decided';
  text: string;
  itemId?: string;
  threadId?: string;
}

type Namer = (target: string) => string;

function mark(e: InvestigationEvent, nameOf: Namer): Pick<LaneMark, 'tone' | 'text' | 'itemId' | 'threadId'> | null {
  const p = (e.payload ?? {}) as Record<string, any>;
  const v = p.value ?? {};
  const on = p.targets?.[0] ? nameOf(p.targets[0]) : '';
  switch (e.kind) {
    case 'item.version_added': return { tone: 'made', text: `${p.title} v${p.version}`, itemId: p.item_id };
    case 'message.posted':
      return {
        tone: v.stance ?? 'ask',
        text: `${v.stance === 'agree' ? 'agrees' : v.stance === 'disagree' ? 'disagrees' : v.reply_to ? 'answers' : 'asks'}${on ? `: ${on}` : ''}${v.item_version && on ? ` v${v.item_version}` : ''}`,
        threadId: v.reply_to ?? p.annotation_id,
      };
    case 'task.claimed': return { tone: 'took', text: `took “${v.title}”` };
    case 'decision.recorded': return { tone: 'decided', text: `decided ${p.outcome_label}` };
    default:
      if (e.kind === 'message.confirmed') return null;
      if (/\.(confirmed|rejected)$/.test(e.kind)) return { tone: 'settled', text: `${e.kind.split('.')[1]} ${p.title ?? e.kind.split('.')[0].replace('_', ' ')}`, itemId: p.item_id };
      return null;
  }
}

/** One lane per agent (and one for people), one column per step: order matters, the gaps do not. */
export function laneMarks(events: InvestigationEvent[], nameOf: Namer = (id) => id): { lanes: { key: string; name: string | null; for: string }[]; marks: LaneMark[]; arrows: { from: string; to: string }[] } {
  const lanes = new Map<string, { key: string; name: string | null; for: string }>();
  const marks: LaneMark[] = [];
  const arrows: { from: string; to: string }[] = [];
  const made = new Map<string, string>();
  for (const e of [...events].sort((a, b) => a.at.localeCompare(b.at))) {
    const m = mark(e, nameOf);
    if (!m) continue;
    const agent = e.actor_kind === 'agent';
    const lane = agent ? `agent:${e.agent_name}:${e.actor_email}` : 'people';
    if (!lanes.has(lane)) lanes.set(lane, { key: lane, name: agent ? e.agent_name ?? 'agent' : null, for: agent ? e.actor_email : '' });
    marks.push({ ...m, id: e.id, lane, column: marks.length, at: e.at });
    if (e.kind === 'item.version_added') {
      const p = e.payload as Record<string, any>;
      made.set(`${p.item_id}:${p.version}`, e.id);
      for (const s of p.based_on ?? []) {
        const from = made.get(`${s.item_id}:${s.version}`);
        if (from) arrows.push({ from, to: e.id });
      }
    }
  }
  const order = [...lanes.values()].sort((a, b) => Number(a.key === 'people') - Number(b.key === 'people'));
  return { lanes: order, marks, arrows };
}
