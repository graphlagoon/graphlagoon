/** How a context's sources are named, judged and found on its pages. Pure. */
import type { EnrichmentTable, GraphContext } from '@/types/graph';
import type { CatalogSource, SourceOrigin, SourceStatus } from '@/types/contextSources';
import { configuredEnrichmentProviders, configuredTableProviders } from '@/utils/enrichmentSources';
import { formatDate, formatRelative } from '@/utils/format';

/** An entry that only lets SQL read its table answers no question by itself. */
export function onlyAllowsTable(entry: EnrichmentTable): boolean {
  return !!entry.table && !entry.key_column && !entry.query;
}

/** What a source does for whoever asks it, in the words the pages use. */
export function whatItDoes(entry: EnrichmentTable): string {
  if (entry.table_provider) return 'Answers with a table';
  const target = (entry.provider ?? entry.query)?.target ?? 'edges';
  const adds = entry.provider || entry.query ? `Adds values to the ${target}` : '';
  const finds = entry.key_column ? 'Looks up a node’s rows' : '';
  return [adds, finds].filter(Boolean).join(' · ') || 'Lets SQL read its table';
}

/** Everything a search on the contexts page should find a source by. */
export function sourceText(entry: EnrichmentTable): string {
  const info = entry.table_provider
    ? configuredTableProviders().find((p) => p.name === entry.table_provider!.name)
    : configuredEnrichmentProviders().find((p) => p.name === entry.provider?.name);
  return [
    entry.name.replace(/_/g, ' '), entry.label, entry.description || info?.description,
    info?.origin?.label, ...(info?.columns ?? entry.columns ?? []),
  ].filter(Boolean).join(' ');
}

export function originText(origin: SourceOrigin | null | undefined): string {
  if (!origin) return '';
  return origin.kind === 'computed' ? `Computed: ${origin.label}` : `From ${origin.label}`;
}

const FAILURES: Record<string, string> = {
  TABLE_PROVIDER_TIMEOUT: 'It took too long to answer.',
  ENRICHMENT_PROVIDER_TIMEOUT: 'It took too long to answer.',
};

export interface StateLabel {
  tone: 'good' | 'warn' | 'bad' | 'none';
  text: string;
  detail: string;
}

/** How a source is doing, or null for one the warehouse answers (there is nothing to track). */
export function stateLabel(s: SourceStatus, now: Date = new Date()): StateLabel | null {
  const until = s.data_until ? `Data until ${formatDate(s.data_until, { time: true })}` : '';
  switch (s.state) {
    case 'answered': {
      const took = s.duration_ms != null ? `Took ${s.duration_ms < 1000 ? `${Math.max(1, Math.round(s.duration_ms))} ms` : `${(s.duration_ms / 1000).toFixed(1)} s`}` : '';
      return { tone: 'good', text: `Answered ${formatRelative(s.last_answer_at, now)}`, detail: until || took };
    }
    case 'late':
      return { tone: 'warn', text: 'Data is late', detail: until };
    case 'last_failed':
      return {
        tone: 'bad', text: `Last question failed ${formatRelative(s.last_failure_at, now)}`,
        detail: FAILURES[s.last_failure ?? ''] ?? 'Try it to see why.',
      };
    case 'not_registered':
      return { tone: 'bad', text: 'Not on this server', detail: 'It cannot be asked until a developer registers it again.' };
    case 'not_asked':
      return { tone: 'none', text: 'Not asked yet', detail: '' };
    default:
      return null;
  }
}

export interface Attention {
  tone: 'warn' | 'bad' | 'none';
  title: string;
  detail: string;
  /** What fixing it opens: a source, or the name and description. */
  source?: string;
  about?: true;
}

/** What whoever keeps this context should look at, the broken first. */
export function attention(context: GraphContext, sources: CatalogSource[]): Attention[] {
  const out: Attention[] = [];
  for (const s of sources) {
    const state = stateLabel(s);
    if (state && (state.tone === 'bad' || state.tone === 'warn')) {
      out.push({ tone: state.tone, title: `${s.label || s.name}: ${state.text.toLowerCase()}`, detail: state.detail, source: s.name });
    }
  }
  out.sort((a, b) => Number(b.tone === 'bad') - Number(a.tone === 'bad'));
  if (!context.description?.trim()) {
    out.push({ tone: 'none', title: 'This context has no description', detail: 'People and AI agents cannot tell what its data is.', about: true });
  }
  for (const s of sources) {
    if (!s.description?.trim()) {
      out.push({ tone: 'none', title: `${s.label || s.name} has no description`, detail: 'An agent cannot tell when to ask it.', source: s.name });
    }
  }
  return out;
}

/** The right-click actions that stop working without this source. */
export function actionsUsing(context: GraphContext, source: string): string[] {
  return (context.context_menu_actions ?? [])
    .filter((a) => a.kind === 'run-table-provider' && 'source' in a && a.source === source)
    .map((a) => a.label);
}

/** A name no other source of the context has: `name`, `name_2`, … */
export function freeName(name: string, taken: string[]): string {
  let candidate = name;
  for (let n = 2; taken.includes(candidate); n += 1) candidate = `${name.slice(0, 37)}_${n}`;
  return candidate;
}

/** The call as an agent writes it: `query_source(name = "…", …)`. */
export function callText(tool: string, args: Record<string, unknown>): string {
  return `${tool}(\n${Object.entries(args).map(([k, v]) => `  ${k} = ${JSON.stringify(v)}`).join(',\n')}\n)`;
}

/** What to send a developer when the API or topic someone needs is not on the server. */
export function requestForDeveloper(question: string, context: GraphContext): string {
  return [
    `Please register a source on Graph Lagoon for the context "${context.title}".`,
    '',
    `What we want to ask: ${question.trim() || '<for example: the last declined payments of one account>'}`,
    `Asked about: one ${context.node_types?.length ? context.node_types.join(' or ') : 'node'}, by its id`,
    'Columns we need, with units: <at, amount in BRL, reason…>',
    'How old the data may be: <live, one hour, one day>',
    '',
    'It is a TableProvider (rows) or an EnrichmentProvider (values on the nodes) passed to create_mountable_app.',
    'Set `about` to the parameter that takes the id, `origin` to say where it reads from, and return `data_until`',
    'when the data is not live. For a Kafka topic, copy it to a table with a job and read the table:',
    'https://graphlagoon.github.io/graphlagoon/guide/sources',
  ].join('\n');
}
