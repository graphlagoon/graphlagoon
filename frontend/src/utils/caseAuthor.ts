/** Who wrote something on a case. An agent is always shown with its name and the person it acts for. */
import type { AuthorKind } from '@/types/investigation';

export interface Authored {
  author_kind: AuthorKind;
  author_email?: string;
  /** Versions say `created_by`. */
  created_by?: string;
  agent_name?: string | null;
}

export function personLabel(email: string, me?: string | null): string {
  return me && email.toLowerCase() === me.toLowerCase() ? 'you' : email;
}

/** `extractor for you`; an agent from before names were kept: `agent · ana@…`. */
export function authorText(a: Authored, me?: string | null): string {
  const email = a.author_email ?? a.created_by ?? '';
  if (a.author_kind !== 'agent') return personLabel(email, me);
  return a.agent_name ? `${a.agent_name} for ${personLabel(email, me)}` : `agent · ${email}`;
}
