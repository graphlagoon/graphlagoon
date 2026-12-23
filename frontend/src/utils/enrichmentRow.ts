/**
 * One source of a context (an `enrichment_tables` entry) as the text a form edits, and
 * back. Lists are comma-separated text; an empty `prop` means the node id. Pure.
 */
import type { EnrichmentProviderInfo, EnrichmentTable, TableProviderInfo } from '@/types/graph';
import { configuredEnrichmentProviders, configuredTableProviders } from '@/utils/enrichmentSources';
import { paramProblem, paramText, paramValues } from '@/utils/providerParams';

export function splitCsv(value: string): string[] {
  return value.split(',').map((t) => t.trim()).filter(Boolean);
}

/** What the server says about the row's provider; undefined when it is not registered here. */
export function providerInfo(row: Pick<EnrichmentRow, 'provider' | 'provider_kind'>): EnrichmentProviderInfo | TableProviderInfo | undefined {
  const known: (EnrichmentProviderInfo | TableProviderInfo)[] =
    row.provider_kind === 'table' ? configuredTableProviders() : configuredEnrichmentProviders();
  return known.find((p) => p.name === row.provider);
}

export function emptyRow(): EnrichmentRow {
  return {
    name: '', label: '', description: '', table: '',
    key_column: '', match_node_types: '', prop: '', cardinality: 'one', columns: '',
    promote_node_type: '', promote_id_column: '', promote_edge_type: '',
    query_sql: '', query_target: 'edges', query_run: 'auto', query_overwrite: false, query_node_props: false,
    provider: null, provider_kind: 'enrichment', provider_params: {}, provider_runtime: [], provider_edge_props: false,
  };
}

/** A row for a source a developer registered, open to whoever asks (they give the account, the window). */
export function rowForProvider(info: EnrichmentProviderInfo | TableProviderInfo, kind: EnrichmentRow['provider_kind']): EnrichmentRow {
  return {
    ...emptyRow(),
    label: info.label,
    provider: info.name,
    provider_kind: kind,
    query_target: kind === 'enrichment' ? ((info as EnrichmentProviderInfo).targets[0] ?? 'nodes') : 'nodes',
    query_run: 'manual',
    provider_runtime: kind === 'table' ? (info.params ?? []).map((p) => p.name) : [],
  };
}

/** Why a provider row's parameter cannot be saved as typed, or ''. */
export function rowParamProblem(row: EnrichmentRow, name: string): string {
  const spec = providerInfo(row)?.params?.find((p) => p.name === name);
  if (!spec) return '';
  const text = row.provider_params[name] ?? '';
  if (!text.trim() && spec.required && !row.provider_runtime.includes(name)) {
    return 'needs a value, or let whoever asks set it';
  }
  return paramProblem(spec, text);
}

/** Why the row cannot be saved yet, or ''. */
export function rowProblem(row: EnrichmentRow): string {
  if (row.provider !== null) {
    if (!row.provider) return 'Choose a source';
    const bad = (providerInfo(row)?.params ?? []).find((p) => rowParamProblem(row, p.name));
    return bad ? `${bad.name} ${rowParamProblem(row, bad.name)}` : '';
  }
  if (!row.table.trim()) return 'Name the table';
  return lookupIncomplete(row) ? 'A lookup needs node types and at least one column' : '';
}

/** Editable enrichment-table row: lists as comma-separated text, `prop` empty = node id. */
export interface EnrichmentRow {
  name: string;
  label: string;
  description: string;
  table: string;
  key_column: string;
  match_node_types: string;
  prop: string;
  cardinality: 'one' | 'many';
  columns: string;
  promote_node_type: string;
  promote_id_column: string;
  promote_edge_type: string;
  query_sql: string;
  query_target: 'edges' | 'nodes';
  query_run: 'auto' | 'manual';
  query_overwrite: boolean;
  query_node_props: boolean;
  /** Registered provider name: a provider row (no table, uses the query_* run settings); null = table row. */
  provider: string | null;
  /** A provider row is an enrichment (writes properties) or a table source (rows about one item). */
  provider_kind: 'enrichment' | 'table';
  /** A provider row: the text typed for each declared parameter ('' = not set). */
  provider_params: Record<string, string>;
  /** A provider row: the parameters whoever runs it may change. */
  provider_runtime: string[];
  provider_edge_props: boolean;
}

export function rowFromEnrichment(t: EnrichmentTable): EnrichmentRow {
  return {
    name: t.name,
    label: t.label,
    description: t.description ?? '',
    table: t.table ?? '',
    key_column: t.key_column ?? '',
    match_node_types: (t.match_node_types ?? []).join(', '),
    prop: !t.match_source || t.match_source === 'node_id' ? '' : t.match_source.name,
    cardinality: t.cardinality ?? 'one',
    columns: (t.columns ?? []).join(', '),
    promote_node_type: t.promote?.node_type || '',
    promote_id_column: t.promote?.id_column || '',
    promote_edge_type: t.promote?.edge_type || '',
    query_sql: t.query?.sql ?? '',
    query_target: (t.query ?? t.provider)?.target ?? 'edges',
    query_run: (t.query ?? t.provider)?.run ?? 'auto',
    query_overwrite: !!(t.query ?? t.provider)?.overwrite,
    query_node_props: !!(t.query ?? t.provider)?.node_props,
    provider: (t.provider ?? t.table_provider)?.name ?? null,
    provider_kind: t.table_provider ? 'table' : 'enrichment',
    provider_params: Object.fromEntries(Object.entries((t.provider ?? t.table_provider)?.params ?? {}).map(([k, v]) => [k, paramText(v)])),
    provider_runtime: [...((t.provider ?? t.table_provider)?.runtime_params ?? [])],
    provider_edge_props: !!t.provider?.edge_props,
  };
}

function slug(text: string): string {
  const s = text.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '').replace(/[^a-z0-9]+/g, '_').replace(/^[^a-z]+|_+$/g, '');
  return s.slice(0, 41) || 'table';
}

export function enrichmentFromRow(row: EnrichmentRow): EnrichmentTable {
  if (row.provider !== null) {
    const info = providerInfo(row);
    const params = paramValues(info?.params, row.provider_params);
    const runtime = row.provider_runtime.filter((n) => !info || info.params?.some((p) => p.name === n));
    if (row.provider_kind === 'table') {
      return {
        name: row.name.trim() || slug(row.label || row.provider),
        label: row.label.trim() || info?.label || row.provider,
        ...(row.description.trim() ? { description: row.description.trim() } : {}),
        table_provider: {
          name: row.provider,
          ...(Object.keys(params).length ? { params } : {}),
          ...(runtime.length ? { runtime_params: runtime } : {}),
        },
      };
    }
    return {
      name: row.name.trim() || slug(row.label || row.provider),
      label: row.label.trim() || info?.label || row.provider,
      ...(row.description.trim() ? { description: row.description.trim() } : {}),
      provider: {
        name: row.provider,
        target: row.query_target,
        run: row.query_run,
        overwrite: row.query_overwrite,
        node_props: row.query_node_props,
        ...(row.provider_edge_props ? { edge_props: true } : {}),
        // Only what this provider declares (one not registered here keeps what it had).
        ...(Object.keys(params).length ? { params } : {}),
        ...(runtime.length ? { runtime_params: runtime } : {}),
      },
    };
  }
  const prop = row.prop.trim();
  const promote = row.promote_node_type.trim() && row.promote_id_column.trim()
    ? {
        node_type: row.promote_node_type.trim(),
        id_column: row.promote_id_column.trim(),
        edge_type: row.promote_edge_type.trim() || 'RELATED_TO',
      }
    : null;
  const entry: EnrichmentTable = {
    name: row.name.trim() || slug(row.label || row.table.split('.').pop() || ''),
    label: row.label.trim() || row.table.trim(),
    table: row.table.trim(),
  };
  if (row.description.trim()) entry.description = row.description.trim();
  // The lookup is optional: an entry without a key column only authorizes its table.
  if (row.key_column.trim()) {
    Object.assign(entry, {
      key_column: row.key_column.trim(),
      match_node_types: splitCsv(row.match_node_types),
      match_source: prop ? { kind: 'prop', name: prop } : 'node_id',
      cardinality: row.cardinality,
      columns: splitCsv(row.columns),
      promote,
    });
  }
  if (row.query_sql.trim()) {
    entry.query = {
      sql: row.query_sql.trim(),
      target: row.query_target,
      run: row.query_run,
      overwrite: row.query_overwrite,
      node_props: row.query_node_props,
    };
  }
  return entry;
}

/** A row with a key column but no node types or columns is an unfinished lookup. */
export function lookupIncomplete(row: EnrichmentRow): boolean {
  return !!row.key_column.trim() && !(splitCsv(row.columns).length && splitCsv(row.match_node_types).length);
}
