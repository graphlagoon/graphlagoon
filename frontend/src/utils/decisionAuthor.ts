/**
 * Who recorded a decision, said the same way everywhere it shows (queue, header,
 * dossier, inspector, journal): an agent's decision names the agent and the
 * person it acted for, who answers for it.
 */
import type { InvestigationDecision } from '@/types/investigation';

export function decidedByAgent(d: Pick<InvestigationDecision, 'decided_by_agent'>): string | null {
  return d.decided_by_agent?.name ?? null;
}

/** "agent Triage-bot for ana@x.com" or "ana@x.com". */
export function decisionAuthor(d: Pick<InvestigationDecision, 'decided_by' | 'decided_by_agent'>): string {
  const agent = decidedByAgent(d);
  return agent ? `agent ${agent} for ${d.decided_by}` : d.decided_by;
}
