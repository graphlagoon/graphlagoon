/** Agents and people working on one case (`/messages`, `/collaboration`, `/history`, `/story`). */
import type { AuthorKind, CaseItemVersion, InvestigationDecision, ItemKind, OutdatedSource, WriteStatus } from '@/types/investigation';

export interface MessageAuthor {
  author_kind: AuthorKind;
  author_email: string;
  agent_name?: string | null;
}

export type Stance = 'agree' | 'disagree';

export interface Position extends MessageAuthor {
  stance: Stance;
  text: string;
  item_version?: number | null;
  at: string;
  thread_id: string;
}

export interface CaseMessage extends MessageAuthor {
  id: string;
  /** The message it answers; null for the first. */
  parent?: string | null;
  text: string;
  at: string;
  /** `suggested`: an agent relayed what its person said; only that person confirms it. */
  status: WriteStatus;
  stance?: Stance | null;
  item_version?: number | null;
  to_kind?: AuthorKind | null;
  to?: string | null;
  relayed: boolean;
}

export interface CaseThread {
  id: string;
  title?: string | null;
  /** An item, an annotation or an entity of the case; null: the case itself. */
  target?: string | null;
  state: 'open' | 'resolved';
  resolved_by?: MessageAuthor | null;
  resolved_at?: string | null;
  waiting_for?: { kind: AuthorKind; who?: string | null; for?: string | null; since: string; answered: boolean; read_at?: string | null } | null;
  messages: CaseMessage[];
  last_at: string;
}

/** A message found in one of the cases the person reads. */
export interface MessageHit extends MessageAuthor {
  investigation_id: string;
  case_title: string;
  thread_id: string;
  message_id: string;
  title: string;
  state: 'open' | 'resolved';
  at: string;
  snippet: string;
}

export interface PostMessageRequest {
  text: string;
  title?: string;
  target?: string;
  reply_to?: string;
  /** An e-mail, an agent's name or `agents` (any agent). */
  to?: string;
  stance?: Stance;
  /** The version the stance is about, as the person saw it: 409 when there is a newer one. */
  item_version?: number;
  resolve?: boolean;
}

export interface CaseNeed {
  type: 'disagreement' | 'question' | 'relayed' | 'answer' | 'task' | 'decision_proposal' | 'outdated' | 'suggestions';
  id: string;
  text?: string | null;
  at?: string | null;
  due_at?: string | null;
  overdue?: boolean;
  sources?: OutdatedSource[];
  thread_id?: string | null;
  target?: string | null;
  item_id?: string | null;
  from?: string | null;
  about?: string | null;
  positions?: Position[];
  annotation?: (MessageAuthor & { kind: string; targets: string[]; value: Record<string, unknown>; status: WriteStatus; reason?: string | null }) | null;
}

export interface CaseAgent {
  name?: string | null;
  for: string;
  versions: number;
  last_at: string;
  working?: { task_id: string; title: string; until: string } | null;
}

export interface ItemChange extends MessageAuthor {
  item_id: string;
  title: string;
  from_version?: number | null;
  to_version: number;
  at: string;
}

export interface CaseCollaboration {
  needs_you: CaseNeed[];
  agents: CaseAgent[];
  changes: ItemChange[];
}

export interface HistorySource extends OutdatedSource {
  label?: string | null;
  version_then?: number;
}

export interface HistoryEntry extends Partial<MessageAuthor> {
  type: 'version' | 'pinned' | 'thread' | 'decision' | 'confirmed' | 'rejected' | 'deleted' | 'restored' | 'sources_checked';
  at: string;
  version?: number;
  based_on?: HistorySource[];
  run?: CaseItemVersion['run'];
  label?: string | null;
  thread?: CaseThread;
  decision_id?: string;
}

export interface OpenQuestion {
  thread_id: string;
  item_id: string;
  title: string;
  text: string;
}

export interface ItemHistory {
  item_id: string;
  title: string;
  current_version: number;
  based_on: HistorySource[];
  outdated_sources: OutdatedSource[];
  used_by: { item_id: string; title: string; version: number; uses_version: number; outdated: boolean }[];
  positions: Position[];
  open_questions: OpenQuestion[];
  entries: HistoryEntry[];
}

export interface StoryEvidence extends MessageAuthor {
  item_id: string;
  title: string;
  kind: ItemKind;
  version: number;
  label?: string | null;
  pinned: boolean;
  at: string;
  based_on: HistorySource[];
  sources_recorded: boolean;
  from_file: boolean;
  outdated: HistorySource[];
  threads: CaseThread[];
}

export interface DecisionStory {
  decision: InvestigationDecision & { number: number };
  rests_on: StoryEvidence[];
  settled: (MessageAuthor & {
    annotation_id: string;
    kind: string;
    targets: string[];
    value: Record<string, unknown>;
    status: WriteStatus;
    decided_by: string;
    at: string;
    threads: CaseThread[];
  })[];
  participants: (MessageAuthor & { versions: number; messages: number; reviewed: number; decisions: number })[];
  checks: {
    record_intact: boolean;
    hash_covers_agents: boolean;
    outdated: { item_id: string; title: string; sources: HistorySource[] }[];
    outdated_not_used: { item_id: string; title: string; version: number }[];
    not_pinned: { item_id: string; title: string; version: number }[];
    sources_not_recorded: { item_id: string; title: string }[];
    open_threads: { thread_id: string; target?: string | null; text: string; stance?: Stance | null }[];
  };
}
