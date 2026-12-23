/**
 * How the work of agents and people on a case is laid out: whose turn a thread is,
 * where each artifact came from (columns, left to right) and who did what in order
 * (one lane per agent). Pure: the components only draw it.
 */
import type { CaseMessage, CaseThread, MessageAuthor } from '@/types/caseTeam';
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

/** What a discussion is called in the list: its title, or how it starts. */
export function threadTitle(t: CaseThread): string {
  if (t.title) return t.title;
  const text = t.messages[0].text.trim();
  const first = text.split(/(?<=[.?!])\s|\n/)[0];
  return first.length > 90 ? `${first.slice(0, 87).trimEnd()}…` : first;
}

/** Where a discussion says `query` (any case): around the first match, or '' when only its title does; null when nowhere. */
export function matchIn(t: CaseThread, query: string): { by: CaseMessage; text: string } | null {
  const q = query.trim().replace(/\s+/g, ' ').toLowerCase();
  if (!q) return null;
  for (const m of t.messages) {
    const at = m.text.toLowerCase().indexOf(q);
    if (at < 0) continue;
    let start = Math.max(0, at - 60);
    let end = Math.min(m.text.length, at + q.length + 100);
    while (start > 0 && !/\s/.test(m.text[start - 1])) start--; // whole words: never half an account number
    while (end < m.text.length && !/\s/.test(m.text[end])) end++;
    return { by: m, text: `${start ? '…' : ''}${m.text.slice(start, end).trim()}${end < m.text.length ? '…' : ''}` };
  }
  return threadTitle(t).toLowerCase().includes(q) ? { by: t.messages[0], text: '' } : null;
}

export interface ThreadComment {
  message: CaseMessage;
  depth: number;
}

/** Deeper answers stay at this indent: a long back and forth must not run off the column. */
export const MAX_DEPTH = 4;

/** The messages as people read them: each under the one it answers, in the order they came. */
export function commentTree(messages: CaseMessage[]): ThreadComment[] {
  const root = messages[0];
  const known = new Set(messages.map((m) => m.id));
  const children = new Map<string, CaseMessage[]>();
  for (const m of messages.slice(1)) {
    // An answer to something no longer there (a relay its person rejected) goes under the first.
    const under = m.parent && known.has(m.parent) && m.parent !== m.id ? m.parent : root.id;
    children.set(under, [...(children.get(under) ?? []), m]);
  }
  const out: ThreadComment[] = [];
  const seen = new Set<string>();
  const walk = (m: CaseMessage, depth: number) => {
    if (seen.has(m.id)) return;
    seen.add(m.id);
    out.push({ message: m, depth: Math.min(depth, MAX_DEPTH) });
    for (const c of children.get(m.id) ?? []) walk(c, depth + 1);
  };
  if (root) walk(root, 0);
  return out;
}

const speaker = (a: MessageAuthor) => (a.author_kind === 'agent' ? `${a.agent_name}|${a.author_email}` : a.author_email);

/** The latest position of each author on a thing (on the item's version as it is now). */
export function positionsOn(threads: CaseThread[], target: string, version?: number | null): CaseMessage[] {
  const latest = new Map<string, CaseMessage>();
  threads
    .filter((t) => t.target === target)
    .flatMap((t) => t.messages)
    .filter((m) => m.stance && m.status === 'confirmed' && (!version || m.item_version === version))
    .sort((a, b) => a.at.localeCompare(b.at))
    .forEach((m) => latest.set(speaker(m), m));
  return [...latest.values()];
}

/** What waits for the person first, then what is argued about, then the latest. */
export function boardOrder(threads: CaseThread[], me: string | null | undefined): CaseThread[] {
  const rank = (t: CaseThread) => (turnLabel(t, me).tone === 'you' ? 0 : t.state === 'open' && t.messages[0].stance === 'disagree' ? 1 : 2);
  return [...threads].sort((a, b) => rank(a) - rank(b) || b.last_at.localeCompare(a.last_at));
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
