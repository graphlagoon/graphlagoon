/**
 * Cluster Programs Feature
 *
 * This module defines types for the cluster programs feature, which allows users
 * to programmatically group nodes into clusters using JavaScript code.
 */

/**
 * Geometric figure/shape used to render a cluster node
 */
export type ClusterFigure = 'circle' | 'box' | 'diamond' | 'hexagon' | 'star';

/**
 * State of a cluster (expanded or collapsed)
 */
export type ClusterState = 'open' | 'closed';

/**
 * A cluster represents a grouping of nodes
 *
 * Key behaviors:
 * - A node can belong to multiple clusters (N:M relationship)
 * - When closed, cluster is rendered as a single node
 * - When open, internal nodes are visible normally
 * - Edges to internal nodes are aggregated to the cluster node when closed
 */
export interface Cluster {
  /** Unique identifier (auto-generated UUID) */
  cluster_id: string;

  /** Human-readable name (not necessarily unique) */
  cluster_name: string;

  /** Class/category - multiple clusters can share the same class */
  cluster_class: string;

  /** Geometric shape for rendering the cluster node */
  figure: ClusterFigure;

  /** Whether the cluster is expanded (open) or collapsed (closed) */
  state: ClusterState;

  /** Array of node IDs that belong to this cluster */
  node_ids: string[];

  /** Optional color for the cluster node (hex color) */
  color?: string;

  /** Optional description */
  description?: string;

  /** ID of the program that created this cluster (for merge logic) */
  source_program_id?: string;

  /**
   * A collection of a hub's leaf neighbours (hubs-densos F1, "Group leaf
   * neighbors"). Members that gain another link leave it on their own;
   * `excluded` are members the user pulled out, never put back by regrouping.
   */
  collection?: { hub: string; row: string; excluded?: string[] };
}

/**
 * Supported value types for a cluster program parameter.
 * Values reach the program code already coerced (number/boolean, not strings).
 */
export type ClusterProgramParameterType = 'text' | 'number' | 'boolean' | 'select';

/**
 * Source of a parameter value pulled from the right-clicked node when a
 * program runs from the node context menu. 'prop:<name>' reads
 * node.properties[name]; 'metric:<ref>' reads a session-computed metric by
 * id or name (the run aborts when the metric has no value for the node).
 */
export type ClusterProgramNodeBinding =
  | 'node_id'
  | 'node_type'
  | `prop:${string}`
  | `metric:${string}`;

/**
 * A parameter declared on a cluster program.
 * At execution time its value is exposed to the program code as `params.<id>`.
 */
export interface ClusterProgramParameter {
  /** Identifier used in program code as params.<id> — must be a valid JS identifier */
  id: string;

  /** Value type; controls the input widget and coercion */
  type: ClusterProgramParameterType;

  /** Display label (UI falls back to id) */
  label?: string;

  /** Optional description shown below the input */
  description?: string;

  /** Input placeholder (text/number types) */
  placeholder?: string;

  /** Default value, typed according to `type` */
  default?: string | number | boolean;

  /** Allowed values (select type only) */
  options?: string[];

  /** Whether a value must be provided (ignored for boolean — always has a value) */
  required: boolean;

  /** When set, the context-menu run pulls this param's value from the clicked node */
  node_binding?: ClusterProgramNodeBinding;
}

/**
 * Parameter values passed to a program execution, keyed by parameter id.
 */
export type ClusterProgramParamValues = Record<string, string | number | boolean>;

/**
 * Where a cluster program is persisted:
 * - 'context': stored on the graph context (`graph_contexts.cluster_programs`),
 *   shared by all explorations of that context
 * - 'exploration': stored inside the exploration's saved state, local to it
 *
 * Built-in default programs have no persisted scope — they are recreated from
 * code on every hydration and never saved anywhere.
 */
export type ClusterProgramScope = 'context' | 'exploration';

/**
 * Marker stored in `graph_contexts.cluster_programs` when a context writer
 * deletes a built-in program: the built-in is not recreated for that context.
 */
export interface DeletedBuiltInProgram {
  program_id: string;
  deleted: true;
}

/** An entry of a context's `cluster_programs` list. */
export type ContextClusterProgramEntry = ClusterProgram | DeletedBuiltInProgram;

export function isDeletedBuiltIn(entry: ContextClusterProgramEntry): entry is DeletedBuiltInProgram {
  return (entry as DeletedBuiltInProgram).deleted === true;
}

/**
 * A cluster program is JavaScript code that generates clusters
 *
 * The program receives a context object with { nodes, edges, selectedNodeIds }
 * and must return an array of Cluster objects (without cluster_id, which is auto-generated)
 */
export interface ClusterProgram {
  /** Unique identifier (auto-generated UUID) */
  program_id: string;

  /** Human-readable name */
  program_name: string;

  /** Optional description */
  description?: string;

  /** JavaScript code that returns Cluster[] */
  code: string;

  /** Declared parameters, exposed to the code as params.<id> (absent = no parameters) */
  parameters?: ClusterProgramParameter[];

  /** Show this program as a node right-click menu item (runs as community algorithm) */
  show_in_context_menu?: boolean;

  /** Written or changed by an AI agent: never runs until a person reads it and turns it on. */
  pending_review?: boolean;

  /** Run only once the context's automatic enrichment has finished without a failure */
  wait_for_enrichment?: boolean;

  /**
   * Persistence scope. Absent on legacy programs (saved before scopes existed);
   * those are normalized on load — imported into the context when the user has
   * write access there, kept exploration-local otherwise.
   */
  scope?: ClusterProgramScope;

  /** Timestamp when program was created */
  created_at: string;

  /** Timestamp when program was last modified */
  updated_at: string;
}

/**
 * Record of a cluster program execution
 * Used for debugging and audit trail
 */
export interface ClusterProgramExecution {
  /** ID of the program that was executed */
  program_id: string;

  /** Timestamp of execution */
  executed_at: string;

  /** Number of clusters generated */
  clusters_generated: number;

  /** Error message if execution failed */
  error?: string;

  /** Execution time in milliseconds */
  duration_ms?: number;

  /** Parameter values used in this execution (absent when run without explicit values) */
  params_used?: ClusterProgramParamValues;
}

/**
 * Complete state for the cluster feature
 * Persisted in localStorage or database (as part of exploration state)
 */
export interface ClusterStoreState {
  /** All cluster programs */
  programs: ClusterProgram[];

  /** Current clusters (result of last program execution) */
  clusters: Cluster[];

  /** History of program executions */
  executions: ClusterProgramExecution[];
}

/**
 * Context object passed to cluster programs during execution
 * Provides access to current graph data
 */
export interface ClusterProgramContext {
  /** All nodes in the current graph */
  nodes: Array<{
    node_id: string;
    node_type: string;
    properties?: Record<string, unknown>;
  }>;

  /** All edges in the current graph */
  edges: Array<{
    edge_id: string;
    src: string;
    dst: string;
    relationship_type: string;
    properties?: Record<string, unknown>;
  }>;

  /** IDs of currently selected nodes */
  selectedNodeIds: string[];

  /** IDs of currently selected edges */
  selectedEdgeIds: string[];

  /** Resolved values of the program's declared parameters, keyed by id */
  params: ClusterProgramParamValues;

  /**
   * Look up a session-computed metric value (Metrics panel). `ref` is a
   * metric id or name; `id` is a node or edge id. A name shared by a node
   * metric and an edge metric resolves node-first. Returns undefined when the
   * metric is not computed or has no value for the item.
   */
  metric: (ref: string, id: string) => number | string | boolean | null | undefined;

  /** The session's computed metrics, for discoverability inside programs. */
  metrics: Array<{
    id: string;
    name: string;
    target: 'node' | 'edge';
    valueType: string;
  }>;
}

// ============================================================================
// Sandboxed execution (workers/clusterProgramWorker.ts)
// ============================================================================

/**
 * Hard limit for one cluster program run. The main thread terminates the
 * worker when it is exceeded (same budget as custom metrics).
 */
export const CLUSTER_PROGRAM_TIMEOUT_MS = 10_000;

/** One session metric as shipped to the worker (values only when needed). */
export interface ClusterProgramMetricSnapshot {
  id: string;
  name: string;
  target: 'node' | 'edge';
  valueType: string;
  /** `[itemId, value]` pairs; omitted when the program never calls `metric`. */
  values?: Array<[string, number | string | boolean | null]>;
}

/**
 * Structured-clone-safe input of a cluster program: the context minus the
 * `metric` function, which the worker rebuilds from `metrics[].values`.
 */
export interface ClusterProgramSnapshot {
  nodes: ClusterProgramContext['nodes'];
  edges: ClusterProgramContext['edges'];
  selectedNodeIds: string[];
  selectedEdgeIds: string[];
  params: ClusterProgramParamValues;
  /** Node metrics first, then edge metrics (the order `metric()` resolves names in). */
  metrics: ClusterProgramMetricSnapshot[];
}

export type ClusterProgramWorkerCommand = {
  type: 'RUN';
  runId: string;
  code: string;
  snapshot: ClusterProgramSnapshot;
};

export type ClusterProgramWorkerMessage =
  | { type: 'READY' }
  | { type: 'RESULT'; runId: string; result: unknown }
  | { type: 'ERROR'; runId: string; error: string };

/**
 * Result of cluster program execution
 */
export interface ClusterProgramResult {
  /** Whether execution succeeded */
  success: boolean;

  /** Generated clusters (if successful) */
  clusters?: Cluster[];

  /** Error message (if failed) */
  error?: string;

  /** Execution time in milliseconds */
  duration_ms?: number;
}

/**
 * Options for creating a cluster program
 * (excludes auto-generated fields, but allows optional program_id for fixed IDs)
 */
export type CreateClusterProgramInput = Omit<
  ClusterProgram,
  'program_id' | 'created_at' | 'updated_at'
> & {
  program_id?: string; // Optional: if provided, uses this ID instead of generating one
};

/**
 * Options for updating a cluster program
 * (all fields optional except program_id)
 */
export type UpdateClusterProgramInput = Partial<
  Omit<ClusterProgram, 'program_id' | 'created_at' | 'updated_at'>
>;

/**
 * Community algorithm selector value.
 *
 * Either the built-in Louvain worker, or a cluster program used as a community
 * algorithm (encoded as `cluster-program:<programId>`). In the latter mode the
 * program's `Cluster[]` output is converted into a node→community assignment
 * WITHOUT generating the collapsed cluster geometry.
 */
export type CommunityAlgorithm = 'louvain' | 'weak-components' | 'strong-components' | `cluster-program:${string}`;

/**
 * Options for creating a cluster manually
 * (without running a program)
 * cluster_id is optional - if not provided, uses cluster_name as ID
 */
export type CreateClusterInput = Omit<Cluster, 'cluster_id'> & {
  cluster_id?: string;
};
