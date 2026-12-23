/**
 * Mock data for E2E tests.
 * Used by API route interception to simulate backend responses.
 */

export const MOCK_CONFIG = {
  database_enabled: false,
  dev_mode: true,
  datasources: { sql_warehouse: true, neptune: false },
};

/** Server that can also serve Neptune-backed contexts. */
export const MOCK_CONFIG_WITH_NEPTUNE = {
  database_enabled: false,
  dev_mode: true,
  datasources: { sql_warehouse: true, neptune: true },
};

export const MOCK_CONFIG_PROD = {
  database_enabled: false,
  dev_mode: false,
};

export const MOCK_GRAPH_RESPONSE = {
  nodes: [
    { node_id: 'n1', node_type: 'Person', name: 'Alice', age: 30 },
    { node_id: 'n2', node_type: 'Person', name: 'Bob', age: 25 },
    { node_id: 'n3', node_type: 'Person', name: 'Carol', age: 35 },
    { node_id: 'n4', node_type: 'Company', name: 'Acme Corp', industry: 'Tech' },
    { node_id: 'n5', node_type: 'Company', name: 'Globex', industry: 'Finance' },
  ],
  edges: [
    { edge_id: 'e1', src: 'n1', dst: 'n2', relationship_type: 'KNOWS' },
    { edge_id: 'e2', src: 'n1', dst: 'n3', relationship_type: 'KNOWS' },
    { edge_id: 'e3', src: 'n2', dst: 'n3', relationship_type: 'KNOWS' },
    { edge_id: 'e4', src: 'n1', dst: 'n4', relationship_type: 'WORKS_AT' },
    { edge_id: 'e5', src: 'n2', dst: 'n5', relationship_type: 'WORKS_AT' },
    { edge_id: 'e6', src: 'n3', dst: 'n4', relationship_type: 'WORKS_AT' },
  ],
};

export const MOCK_DATASETS = {
  edge_tables: ['test_db.edges', 'test_db.relationships'],
  node_tables: ['test_db.nodes', 'test_db.entities'],
  // Everything in scope, including a table whose name says nothing about the
  // role it plays — the picker lets the user decide.
  tables: [
    'test_db.edges',
    'test_db.entities',
    'test_db.nodes',
    'test_db.relationships',
    'test_db.transacoes',
  ],
};

export const MOCK_DEV_RANDOM_GRAPH = {
  edge_table: 'dev_db.random_edges',
  node_table: 'dev_db.random_nodes',
  num_nodes: 50,
  num_edges: 100,
};

export const MOCK_CONTEXT = {
  id: 'ctx-test-1',
  title: 'Test Context',
  description: 'Sample graph for the E2E suite',
  tags: ['env:test', 'team:qa'],
  datasource_type: 'sql_warehouse',
  edge_table_name: 'test_db.edges',
  node_table_name: 'test_db.nodes',
  owner_email: 'e2e@test.com',
  shared_with: [],
  has_write_access: true,
  edge_structure: {
    edge_id_col: 'edge_id',
    src_col: 'src',
    dst_col: 'dst',
    relationship_type_col: 'relationship_type',
  },
  node_structure: {
    node_id_col: 'node_id',
    node_type_col: 'node_type',
  },
  edge_properties: [],
  node_properties: [],
  node_types: ['Person', 'Company'],
  relationship_types: ['KNOWS', 'WORKS_AT'],
  // Opting in keeps the existing specs meaningful: opening a context fetches nothing by
  // default now, and most of these tests are about what you can do *with* a loaded graph.
  // MOCK_CONTEXT_NO_AUTOLOAD below covers the default (empty) path.
  default_behaviors: { autoLoadOnOpen: true },
  created_at: '2025-01-01T00:00:00Z',
  updated_at: '2025-01-01T00:00:00Z',
};

/** A context with no opt-in — opening it fetches nothing (the default). */
export const MOCK_CONTEXT_NO_AUTOLOAD = {
  ...MOCK_CONTEXT,
  id: 'ctx-test-empty',
  title: 'Empty On Open',
  default_behaviors: {},
};

/**
 * A context backed by a native graph database.
 *
 * No tables, no column mapping, no property columns — that absence is what the
 * UI branches on, so filling any of it in would defeat the point.
 */
export const MOCK_NEPTUNE_CONTEXT = {
  ...MOCK_CONTEXT,
  id: 'ctx-neptune-1',
  title: 'Neptune Graph',
  description: 'A native graph database context',
  datasource_type: 'neptune',
  edge_table_name: null,
  node_table_name: null,
  edge_properties: [],
  node_properties: [],
};

/** What the server advertises for a registered REST connection. */
export const MOCK_REST_CONNECTION = {
  type: 'rest',
  name: 'fraud-api',
  label: 'Fraud Graph Service',
  kind: 'REST API',
  tagline: 'Operational · curated subgraph',
  description: 'Precomputed fraud neighborhoods served by the fraud team.',
  caveat: 'Carries only the curated fraud subgraph.',
  query_language: 'FraudQL',
  query_placeholder: 'accounts linked to case…',
  example_query: 'accounts linked to case 42',
  capabilities: {
    expand: true,
    subgraph: true,
    fetch_nodes: true,
    schema_discovery: true,
  },
};

export const MOCK_REST_CONTEXT = {
  ...MOCK_CONTEXT,
  id: 'ctx-rest-1',
  title: 'Fraud REST Graph',
  description: 'A context backed by a named REST connection',
  datasource_type: 'rest',
  datasource_name: 'fraud-api',
  edge_table_name: null,
  node_table_name: null,
  edge_properties: [],
  node_properties: [],
};

export const MOCK_EXPLORATION = {
  id: 'exp-test-1',
  title: 'Test Exploration',
  graph_context_id: 'ctx-test-1',
  owner_email: 'e2e@test.com',
  shared_with: [],
  has_write_access: true,
  state: {
    nodes: [],
    edges: [],
    filters: { nodeTypes: [], relationshipTypes: [] },
    viewport: { x: 0, y: 0, zoom: 1 },
    layout_algorithm: 'forceAtlas2',
    graph_query: 'SELECT * FROM nodes LIMIT 10',
  },
  created_at: '2025-01-01T00:00:00Z',
  updated_at: '2025-01-01T00:00:00Z',
};

// --- Admin area (superuser only) -------------------------------------------
// Shapes mirror api/graphlagoon/models/schemas.py "Admin area"; values echo a
// small `graphlagoon.dev.seed --seed 42` run so screenshots look like `make dev`.

export const MOCK_ADMIN_OVERVIEW = {
  version: '0.29.0',
  dev_mode: true,
  databricks_mode: false,
  persistence_backend: 'memory',
  alembic_version: null,
  counts: { users: 31, contexts: 60, explorations: 197, query_templates: 24, audit_entries: 43, groups: 2 },
  superusers: ['dev@graphlagoon.local'],
  storage: {
    exploration_snapshots: './tmp/explorations',
    precomputed_graphs: './tmp/precomputed-graphs',
    style_presets: './tmp/style-presets',
  },
  public_config: {
    dev_mode: true,
    database_enabled: false,
    databricks_mode: false,
    precomputed_graphs_enabled: true,
    style_presets_enabled: true,
    custom_metrics_enabled: true,
    custom_metrics_auto_run_enabled: true,
    datasources: { sql_warehouse: true, neptune: false },
    datasource_connections: [],
    allowed_share_domains: ['example.com'],
    default_behaviors: {},
    version: '0.29.0',
    is_superuser: true,
  },
  health: { database: { status: 'memory', latency_ms: null, detail: 'in-memory store' } },
};

export const MOCK_ADMIN_CONFIG = [
  { key: 'dev_mode', env_var: 'GRAPH_LAGOON_DEV_MODE', value: true, kind: 'public' },
  { key: 'database_enabled', env_var: 'GRAPH_LAGOON_DATABASE_ENABLED', value: false, kind: 'public' },
  { key: 'database_url', env_var: 'GRAPH_LAGOON_DATABASE_URL', value: 'set', kind: 'secret' },
  { key: 'databricks_token', env_var: 'GRAPH_LAGOON_DATABRICKS_TOKEN', value: 'not set', kind: 'secret' },
  { key: 'allowed_share_domains', env_var: 'GRAPH_LAGOON_ALLOWED_SHARE_DOMAINS', value: 'example.com', kind: 'public' },
  { key: 'port', env_var: 'GRAPH_LAGOON_PORT', value: 8000, kind: 'public' },
];

export const MOCK_ADMIN_USERS = {
  items: [
    { email: 'dev@graphlagoon.local', display_name: 'dev', created_at: '2026-08-01T09:00:00Z', last_seen_at: '2026-08-28T11:58:00Z', is_superuser: true, contexts_owned: 0, explorations_owned: 0 },
    { email: 'zoe.garcia@example.com', display_name: 'zoe.garcia', created_at: '2026-08-02T09:00:00Z', last_seen_at: '2026-08-28T10:00:00Z', is_superuser: false, contexts_owned: 14, explorations_owned: 52 },
    { email: 'bob.silva@example.com', display_name: 'bob.silva', created_at: '2026-08-03T09:00:00Z', last_seen_at: '2026-08-20T10:00:00Z', is_superuser: false, contexts_owned: 3, explorations_owned: 9 },
    { email: 'dave.moore@example.com', display_name: 'dave.moore', created_at: '2026-08-04T09:00:00Z', last_seen_at: '2026-08-04T09:00:00Z', is_superuser: false, contexts_owned: 0, explorations_owned: 0 },
  ],
  total: 4,
  page: 1,
  page_size: 200,
};

export const MOCK_ADMIN_CONTEXTS = [
  {
    ...MOCK_CONTEXT,
    id: 'ctx-admin-1',
    title: 'Fraud ring #1',
    owner_email: 'zoe.garcia@example.com',
    shared_with: ['*@example.com'],
    tags: ['fraud', 'seed:1a2b3c4d'],
  },
  {
    ...MOCK_CONTEXT,
    id: 'ctx-admin-2',
    title: 'Supplier network #2',
    owner_email: 'bob.silva@example.com',
    shared_with: [],
    tags: ['supply'],
  },
];

export const MOCK_ADMIN_EXPLORATIONS = [
  { ...MOCK_EXPLORATION, id: 'exp-admin-1', title: 'Hub n-17 (1)', graph_context_id: 'ctx-admin-1', owner_email: 'zoe.garcia@example.com', shared_with: ['*'] },
  { ...MOCK_EXPLORATION, id: 'exp-admin-2', title: 'Ego of n-3 (2)', graph_context_id: 'ctx-admin-2', owner_email: 'bob.silva@example.com' },
];

export const MOCK_ADMIN_AUDIT = {
  items: [
    { id: 'a1', user_email: 'dev@graphlagoon.local', action: 'context.transfer', resource_type: 'graph_context', resource_id: 'ctx-admin-2', metadata: { from: 'carol.lee@example.com', to: 'bob.silva@example.com', title: 'Supplier network #2' }, created_at: '2026-08-28T11:50:00Z' },
    { id: 'a2', user_email: 'zoe.garcia@example.com', action: 'exploration.delete', resource_type: 'exploration', resource_id: 'exp-old', metadata: { title: 'Weekly review: n-9', owner: 'zoe.garcia@example.com' }, created_at: '2026-08-28T11:40:00Z' },
    { id: 'a3', user_email: 'zoe.garcia@example.com', action: 'context.share', resource_type: 'graph_context', resource_id: 'ctx-admin-1', metadata: { with: '*@example.com', permission: 'read' }, created_at: '2026-08-28T11:30:00Z' },
  ],
  total: 3,
  page: 1,
  page_size: 50,
  actions: ['admin.clear_all', 'context.delete', 'context.share', 'context.transfer', 'context.unshare', 'exploration.delete', 'exploration.share', 'exploration.transfer', 'exploration.unshare', 'precomputed.delete', 'precomputed.publish', 'preset.delete'],
};

export const MOCK_RESOLVER_STATUS = {
  mode: 'stub',
  ttl_seconds: 600,
  cached_users: 0,
  errors: [],
};

export const MOCK_ADMIN_GROUPS = {
  items: [
    {
      id: 'grp-1',
      name: 'analysts',
      description: 'Emails + a Databricks group',
      members: [
        { id: 'm1', kind: 'email', value: 'zoe.garcia@example.com' },
        { id: 'm2', kind: 'databricks_group', value: 'data-analysts' },
      ],
      created_at: '2026-08-28T10:00:00Z',
      updated_at: '2026-08-28T10:00:00Z',
    },
    {
      id: 'grp-2',
      name: 'restricted-demo',
      description: 'Denied context.create',
      members: [{ id: 'm3', kind: 'email', value: 'restricted-demo@example.com' }],
      created_at: '2026-08-28T10:00:00Z',
      updated_at: '2026-08-28T10:00:00Z',
    },
  ],
  resolver: MOCK_RESOLVER_STATUS,
};

export const MOCK_ADMIN_PERMISSIONS = {
  items: [
    {
      id: 'context.create',
      label: 'Create graph contexts',
      description: 'Create new graph contexts from warehouse tables.',
      mode: 'everyone',
      rules: [{ group_id: 'grp-2', group_name: 'restricted-demo', effect: 'deny' }],
    },
    {
      id: 'exploration.save',
      label: 'Save explorations',
      description: 'Save or update explorations.',
      mode: 'everyone',
      rules: [],
    },
  ],
  resolver: MOCK_RESOLVER_STATUS,
};

export const MOCK_PERMISSION_INSPECTION = {
  email: 'restricted-demo@example.com',
  is_superuser: false,
  resolved_databricks_groups: [],
  resolution: { source: 'none', error: null },
  group_memberships: [{ group_id: 'grp-2', name: 'restricted-demo', via: 'email' }],
  permissions: [
    {
      id: 'context.create',
      label: 'Create graph contexts',
      mode: 'everyone',
      allowed: false,
      reason: 'deny_rule',
      matched: { effect: 'deny', group_id: 'grp-2', group_name: 'restricted-demo' },
    },
    {
      id: 'exploration.save',
      label: 'Save explorations',
      mode: 'everyone',
      allowed: true,
      reason: 'mode_everyone',
      matched: null,
    },
  ],
};
