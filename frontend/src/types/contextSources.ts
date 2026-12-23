/** A context's sources as the server describes them (GET /graph-contexts/{id}/catalog). */
import type { ProviderParamInfo } from '@/types/graph';

export type SourceState = 'answered' | 'late' | 'last_failed' | 'not_asked' | 'not_registered';

export interface SourceOrigin {
  kind: 'api' | 'topic' | 'database' | 'computed';
  label: string;
  max_age_minutes?: number | null;
}

/** How the last question to a registered source went; a source over a table has none of it. */
export interface SourceStatus {
  state?: SourceState;
  last_answer_at?: string | null;
  last_failure_at?: string | null;
  /** The failure's code: its message was for whoever asked. */
  last_failure?: string | null;
  data_until?: string | null;
  duration_ms?: number | null;
}

export interface SourceColumn {
  name: string;
  type?: string;
  description?: string;
  unit?: string;
}

export interface AskWith {
  tool: string;
  args: Record<string, unknown>;
}

export interface CatalogSource extends SourceStatus {
  name: string;
  label: string | null;
  description: string | null;
  table: string | null;
  origin: SourceOrigin | null;
  how: ('table' | 'lookup' | 'run')[];
  lookup: { key_column: string; columns: string[]; match_node_types: string[] } | null;
  run: { kind: 'provider' | 'query'; target: 'nodes' | 'edges'; mode: 'auto' | 'manual'; columns?: SourceColumn[] } | null;
  table_source: { about: string | null; targets: ('node' | 'edge')[]; columns: SourceColumn[] } | null;
  ask_with: AskWith;
}

export interface CatalogTable {
  table: string;
  role: 'edges' | 'nodes' | 'authorized';
  sql_queryable: boolean;
}

export interface ContextCatalog {
  tables: CatalogTable[];
  sources: CatalogSource[];
}

/** What an agent's search returns for one source: enough to ask it. */
export interface MatchedSource {
  name: string;
  label: string | null;
  answers: string | null;
  returns: string[];
  origin: string | null;
  state?: SourceState;
  data_until?: string;
  ask_with: AskWith;
}

export interface ContextSearch {
  contexts: { id: string; title: string; matched_sources: MatchedSource[] }[];
  total: number;
  partial: boolean;
}

export interface SourceTryResult {
  status: 'needs_parameters' | 'succeeded' | 'failed';
  problems: Record<string, string>;
  columns: string[];
  rows: (string | null)[][];
  truncated: boolean;
  error: { code: string; message: string } | null;
  duration_ms: number | null;
  data_until: string | null;
}

export interface TryTarget {
  type?: 'node' | 'edge';
  id: string;
  node_type?: string;
  src?: string;
  dst?: string;
}

interface PreviewEnd {
  id: string;
  name: string;
  type: string | null;
  found: boolean;
}

/** POST /catalog/graph-preview: the graph two tables would make, from a sample of each. */
export interface GraphPreview {
  edge_columns: string[];
  node_columns: string[];
  edge_structure: { src_col: string | null; dst_col: string | null; edge_id_col: string; relationship_type_col: string };
  node_structure: { node_id_col: string | null; node_type_col: string } | null;
  /** Share of the sampled values of a column that are nodes. */
  match: Record<string, number>;
  suggestions: { field: 'src_col' | 'dst_col'; column: string; match: number }[];
  edges: { src: PreviewEnd; dst: PreviewEnd; type: string | null }[];
  sampled: { edges: number; nodes: number };
  node_id_unique: boolean | null;
  node_types: string[];
  relationship_types: string[];
}

export type PreviewColumns = Partial<
  Record<'src_col' | 'dst_col' | 'edge_id_col' | 'relationship_type_col' | 'node_id_col' | 'node_type_col', string>
>;

interface SourceUse extends SourceStatus {
  context_id: string;
  context: string;
  owner_email: string;
  source: string;
}

/** GET /admin/sources. */
export interface ServerSource extends SourceStatus {
  name: string;
  label: string;
  description: string;
  entry_field: 'table_provider' | 'provider';
  does: string;
  origin: SourceOrigin | null;
  params: ProviderParamInfo[];
  used_by: SourceUse[];
}

export interface ServerSources {
  sources: ServerSource[];
  missing: { name: string; used_by: SourceUse[] }[];
}
