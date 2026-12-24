import { test, expect, type Page } from '@playwright/test';
import path from 'path';
import { fileURLToPath } from 'url';
import {
  setupAPIMocks,
  seedAdmin,
  seedCatalog,
  seedContexts,
  seedExplorations,
  seedGraphResponse,
  seedEnrichmentRun,
  seedStylePresets,
  seedQueryTemplates,
  seedPrecomputedGraphs,
  seedSimilarityEndpoints,
  seedInvestigations,
  seedCaseTypes,
  caseType,
  enableDatasources,
  mockMenuActionTable,
} from '../helpers/api-mocks';
import { partnerRegister } from '../fixtures/partner-register';
import { qsaDemo } from '../fixtures/qsa-demo';
import { MOCK_EXPLORATION, MOCK_REST_CONNECTION } from '../fixtures/mock-data';
import {
  SCREENSHOT_CONTEXT,
  SCREENSHOT_GRAPH_RESPONSE,
} from '../fixtures/screenshot-graph';

/**
 * Documentation screenshot generator.
 *
 * Every scene below becomes docs/public/screenshots/<guide>-<scene>.png, where
 * <guide> is the docs/guide/ page slug the image belongs to (or `index` for
 * the landing page). Adding a screenshot for a guide is a one-entry diff in
 * SCENES. Run with `make docs-screenshots`; no backend needed — the app runs
 * against the same API mocks as the E2E suite.
 */

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const SCREENSHOTS_DIR = path.resolve(__dirname, '../../../docs/public/screenshots');

const CANVAS = '.graph3d-container canvas';
// The `docs` style preset (seeded below) labels nodes by their name property
// instead of the default truncated node_id — real feature, prettier captures.
const GRAPH_URL = `/graph/${SCREENSHOT_CONTEXT.id}?style=docs`;

function screenshotPath(name: string) {
  return path.join(SCREENSHOTS_DIR, `${name}.png`);
}

/**
 * Deterministic replacement for blind sleeps: __THREE_RENDERER_INFO__ proves
 * the WebGL scene has real geometry on screen, and __GRAPH_LAYOUT_DONE__ waits
 * for the initial force-layout cooldown — the moment node labels appear.
 * Both hooks are dev-only, exposed by GraphCanvas3D.
 */
async function waitForGraphSettled(page: Page) {
  await page.waitForFunction(
    () => {
      const info = (window as any).__THREE_RENDERER_INFO__?.();
      const layoutDone = (window as any).__GRAPH_LAYOUT_DONE__?.();
      return !!info && info.render.frame > 30 && info.render.triangles > 0 && !!layoutDone;
    },
    { timeout: 45_000 },
  );
  // One settle pass so labels/camera finish their post-layout fade-in.
  await page.waitForTimeout(500);
}

/** Open a toolbar panel by its button title and let it paint. */
async function openPanel(page: Page, title: string) {
  await page.getByTitle(title, { exact: true }).click();
  await page.waitForTimeout(400);
}

/** The Look panel (style, labels, behaviors, presets) on one of its tabs. */
async function openLook(page: Page, tab: 'style' | 'labels' | 'behaviors' | 'presets') {
  await page.getByTestId('toolbar-look').click();
  await page.getByTestId(`look-tab-${tab}`).click();
  await page.waitForTimeout(400);
}

/**
 * Hover a node using the dev-only __GRAPH_NODE_SCREEN_COORDS__ hook (WebGL is
 * opaque to DOM selectors) — same approach as e2e/tests/context-menu.spec.ts.
 */
async function hoverNode(page: Page, nodeId: string): Promise<{ x: number; y: number }> {
  const canvas = page.locator(CANVAS);
  await expect(canvas).toBeVisible({ timeout: 15_000 });

  for (let attempt = 0; attempt < 30; attempt++) {
    const coords = await page.evaluate(
      (id) => (window as any).__GRAPH_NODE_SCREEN_COORDS__?.(id) as { x: number; y: number } | null,
      nodeId,
    );
    if (coords) {
      const box = await canvas.boundingBox();
      if (box) {
        const x = box.x + coords.x;
        const y = box.y + coords.y;
        await page.mouse.move(x, y);
        try {
          await expect(canvas).toHaveClass(/clickable/, { timeout: 2_000 });
          return { x, y };
        } catch {
          // Camera still animating — node not under the pointer yet, retry
        }
      }
    }
    await page.waitForTimeout(250);
  }
  throw new Error(`could not hover node ${nodeId}`);
}

const DEMO_TEMPLATES = [
  {
    id: 'tpl-influencers',
    graph_context_id: SCREENSHOT_CONTEXT.id,
    owner_email: 'demo@graphlagoon.dev',
    name: 'Key influencers',
    description: 'People with the most connections',
    query_type: 'cypher',
    query: 'MATCH (p:Person)-[k:KNOWS]-() RETURN p ORDER BY count(k) DESC',
    parameters: [],
    options: { procedural_bfs: false, large_results_mode: false },
    visibility: 'shared',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
  {
    id: 'tpl-company-graph',
    graph_context_id: SCREENSHOT_CONTEXT.id,
    owner_email: 'demo@graphlagoon.dev',
    name: 'Company neighborhood',
    description: 'A company, its employees and products',
    query_type: 'cypher',
    query: 'MATCH (c:Company {name: $company})--(n) RETURN c, n',
    parameters: [{ name: 'company', label: 'Company name', default: 'Acme Analytics' }],
    options: { procedural_bfs: false, large_results_mode: false },
    visibility: 'private',
    created_at: '2026-01-02T00:00:00Z',
    updated_at: '2026-01-02T00:00:00Z',
  },
];

// A believable catalog for the Clusters → Similarity tab. The compute
// endpoints are never called — the scene captures the configured form.
const DEMO_SIMILARITY_ENDPOINTS = [
  {
    name: 'embedding-cosine',
    description: 'Cosine similarity over node embeddings',
    endpoint: '/demo-api/similarity/cosine',
    params: [
      {
        name: 'threshold',
        type: 'float',
        default: 0.75,
        required: false,
        description: 'Minimum score to keep a pair',
      },
      {
        name: 'top_k',
        type: 'int',
        default: 10,
        required: false,
        description: 'Keep at most this many neighbours per node',
      },
    ],
  },
  {
    name: 'shared-neighbors',
    description: 'Jaccard overlap of direct neighbourhoods',
    endpoint: '/demo-api/similarity/jaccard',
    params: [
      {
        name: 'min_overlap',
        type: 'float',
        default: 0.2,
        required: false,
        description: 'Minimum Jaccard index',
      },
    ],
  },
];

const DEMO_PRESETS = {
  docs: {
    aesthetics: {},
    nodeTypeColors: {},
    edgeTypeColors: {},
    textFormat: {
      rules: [],
      defaults: {
        nodeTemplate: '{prop:name}',
        edgeTemplate: '{relationship_type}',
        nodeTooltipTemplate: '{prop:name}{br}{prop:role} - {prop:city}',
        edgeTooltipTemplate: '',
      },
    },
    layout_algorithm: 'forceAtlas2',
    layout_mode_config: { ego: {}, hive: {}, hierarchical: {} },
    force3d_settings: {},
  },
  investigation: {
    aesthetics: { nodeSize: 9 },
    nodeTypeColors: { Person: '#e5484d' },
    edgeTypeColors: {},
    textFormat: { rules: [], defaults: {} },
    layout_algorithm: 'hive',
    layout_mode_config: { ego: {}, hive: {}, hierarchical: {} },
    force3d_settings: {},
  },
  presentation: {
    aesthetics: { nodeSize: 12 },
    nodeTypeColors: { Company: '#3e63dd' },
    edgeTypeColors: {},
    textFormat: { rules: [], defaults: {} },
    layout_algorithm: 'forceAtlas2',
    layout_mode_config: { ego: {}, hive: {}, hierarchical: {} },
    force3d_settings: {},
  },
};

// Investigations guide: a case whose two graph items share companies by name, so
// the unified view merges them (two rings) and shows two role fills.
const COMPANY_KEY = [
  { node_type: 'Company', entity: 'Company', source: { kind: 'prop', name: 'name' }, normalize: 'lower' },
];
const VENDOR_REVIEW = caseType('vendor_due_diligence', {
  label: 'Vendor due diligence',
  fields: [
    { id: 'vendor_id', label: 'Vendor', type: 'text', options: [], required: true, in_queue: true },
    { id: 'amount_at_risk', label: 'Amount at risk', type: 'money', options: [], required: false, in_queue: true },
  ],
  outcomes: [
    { id: 'approve', label: 'Approve the vendor', closes_case: true, requires_review: false },
    { id: 'reject', label: 'Reject the vendor', closes_case: true, requires_review: true },
  ],
  sla_hours: { open: 72, analysis: 336 },
});
const now = new Date().toISOString();
const deadline = (hours: number, total: number, phase: 'open' | 'analysis' = 'analysis') => ({
  phase, due_at: new Date(Date.now() + hours * 3_600_000).toISOString(), hours_left: hours,
  days_left: Math.ceil(hours / 24), total_hours: total, urgent: hours <= total * 0.2, overdue: hours < 0,
});
const DEMO_CASE = {
  id: 'case-vendor',
  title: 'Vendor network · shared directors',
  description: 'Two suppliers bid together and share directors with a competitor.',
  status: 'analysis',
  stage: null,
  case_type: 'vendor_due_diligence',
  fields: { vendor_id: 'V-2291', amount_at_risk: 184_000 },
  owner_email: 'demo@graphlagoon.dev',
  assignee_email: 'ana.costa@example.com',
  settings: {},
  // The guide shows the unified view: a case opens one graph at a time, "All graphs" merges them.
  state: { canvas_items: 'all' },
  decisions: [],
  tags: [],
  shared_with: [],
  has_write_access: true,
  can_manage: true,
  created_at: now,
  updated_at: now,
  sla_hours: { open: 72, analysis: 336 },
  deadline: deadline(220, 408),
  item_count: 2,
  suggested_count: 1,
};
const DEMO_CASES = [
  DEMO_CASE,
  { ...DEMO_CASE, id: 'case-ring', title: 'Fraud ring · shared devices at sign-up', case_type: 'general', fields: {}, status: 'open', assignee_email: 'bruno.rocha@example.com', deadline: null, item_count: 4, suggested_count: 0 },
  { ...DEMO_CASE, id: 'case-credit', title: 'Credit review · Alpha group', case_type: 'general', fields: {}, status: 'closed', assignee_email: null, deadline: null, item_count: 7, suggested_count: 0 },
  { ...DEMO_CASE, id: 'case-urgent', title: 'Vendor V-1187 · duplicate invoices', fields: { vendor_id: 'V-1187', amount_at_risk: 9_400 }, status: 'open', deadline: deadline(10, 72, 'open'), item_count: 1, suggested_count: 0 },
];
/** Three agents on one case (guide agents-mcp): one disagrees, a report went out of date, one asks. */
const TEAM_CASE = {
  ...DEMO_CASE, id: 'case-agents', title: 'Pass-through account 4471-0', case_type: 'general', fields: {}, deadline: null, suggested_count: 0,
  description: 'Money enters and leaves within minutes; three agents look for where it goes.',
};
const byAgent = (agent_name: string, author_email = 'demo@graphlagoon.dev') => ({ author_kind: 'agent', author_email, agent_name });
const BRUNO = 'bruno.rocha@example.com';
const teamDoc = (id: string, title: string, version: number, author: ReturnType<typeof byAgent>, based_on: object[], position: number, more: object = {}) => ({
  id, kind: 'document', subkind: 'markdown', title, tags: [], status: 'confirmed', provenance: {}, position, accessible: true, pinned: [], created_at: now,
  ...author, current_version: version, latest: { version, sha256: 'a'.repeat(64), size_bytes: 80, content_type: 'text/markdown', has_text: true, created_at: now, created_by: author.author_email, ...author, based_on }, ...more,
});
const STALE = [{ item_id: 'team-trace', title: 'Money trace', version: 1, current_version: 2 }];
const TEAM_ITEMS = [
  teamDoc('team-statement', 'Statement 4471-0', 2, byAgent('extractor'), [], 1),
  teamDoc('team-trace', 'Money trace', 2, byAgent('tracer', BRUNO), [{ item_id: 'team-statement', version: 2 }], 2),
  teamDoc('team-report', 'Suspicion report', 1, byAgent('extractor'), [{ item_id: 'team-trace', version: 1 }], 3, { outdated_sources: STALE, _text: '91% of the money leaves the account within minutes, most of it to 88-1.' }),
];
const ago = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();
const teamSaid = (id: string, author: object, text: string, minutes: number, more: object = {}) => ({ id, text, at: ago(minutes), status: 'confirmed', relayed: false, ...author, ...more });
const TEAM = {
  threads: [
    { id: 'th-owner', title: 'Do 88-1 and 4471-0 have one owner?', target: 'team-same', state: 'open', waiting_for: null, last_at: ago(20), messages: [teamSaid('th-owner', byAgent('reviewer'), 'The tax ids differ, and the phone belongs to a shop many people use', 20, { stance: 'disagree' }), teamSaid('th-owner-2', byAgent('tracer', BRUNO), 'The phone is on the application form of both accounts, not only in the contact field.', 16, { parent: 'th-owner' }), teamSaid('th-owner-3', byAgent('extractor'), 'The same number is on eleven other forms, all from that shop.', 9, { parent: 'th-owner-2' })] },
    { id: 'th-bank', title: 'Refund of 12 Mar', target: 'team-statement', state: 'open', last_at: ago(12), waiting_for: { kind: 'human', who: 'demo@graphlagoon.dev', since: ago(12), answered: false }, messages: [teamSaid('th-bank', byAgent('extractor'), 'Can the bank confirm the refund of 12 Mar?', 12)] },
  ],
  annotations: [{ id: 'team-same', kind: 'same_as', targets: ['88-1', '4471-0'], value: {}, reason: 'opened with the same phone, one day apart', status: 'suggested', created_at: ago(30), ...byAgent('tracer', BRUNO) }],
  collaboration: {
    needs_you: [
      { type: 'disagreement', id: 'team-same', thread_id: 'th-owner', at: ago(20), annotation: { kind: 'same_as', targets: ['88-1', '4471-0'], value: {}, reason: 'opened with the same phone, one day apart', status: 'suggested', ...byAgent('tracer', BRUNO) }, positions: [{ ...byAgent('reviewer'), stance: 'disagree', text: 'the tax ids differ', at: ago(20), thread_id: 'th-owner' }] },
      { type: 'question', id: 'th-bank', thread_id: 'th-bank', from: 'agent extractor', text: 'Can the bank confirm the refund of 12 Mar?', at: ago(12) },
      { type: 'outdated', id: 'team-report', item_id: 'team-report', at: ago(40), sources: STALE },
    ],
    agents: [
      { name: 'extractor', for: 'demo@graphlagoon.dev', versions: 4, last_at: ago(12), working: { task_id: 't', title: 'Get the owner file of 88-1', until: new Date(Date.now() + 18e5).toISOString() } },
      { name: 'reviewer', for: 'demo@graphlagoon.dev', versions: 0, last_at: ago(20), working: null },
      { name: 'tracer', for: BRUNO, versions: 2, last_at: ago(30), working: null },
    ],
    changes: [],
  },
};
const caseItem = (id: string, contextId: string, title: string, position: number) => ({
  id, kind: 'graph', subkind: 'exploration_ref', title, tags: [], status: 'confirmed', author_kind: 'human',
  author_email: 'demo@graphlagoon.dev', provenance: {}, exploration_id: `exp-${id}`, context_id: contextId,
  current_version: 0, position, accessible: true, pinned: [], created_at: now,
});
/** An agent's report on the vendor case: what the item viewer shows large (static HTML, inline SVG). */
const AGENT_REPORT_HTML = `<!doctype html><html><head><style>
  body { font: 15px/1.55 system-ui, sans-serif; color: #1f2937; margin: 0; padding: 32px 48px; }
  h1 { font-size: 24px; margin: 0 0 4px; } .sub { color: #6b7280; margin: 0 0 24px; }
  .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 32px; align-items: start; }
  table { border-collapse: collapse; width: 100%; font-size: 14px; }
  th, td { text-align: left; padding: 6px 10px; border-bottom: 1px solid #e5e7eb; } th { color: #6b7280; font-weight: 600; }
  .risk { font-weight: 600; color: #b91c1c; } .note { background: #f3f4f6; border-radius: 8px; padding: 12px 16px; margin-top: 24px; }
</style></head><body>
  <h1>Vendor review · Globex Data</h1>
  <p class="sub">Drafted by the case agent from the Social and Supply graphs · 3 findings</p>
  <div class="grid">
    <table>
      <tr><th>Finding</th><th>Evidence</th><th>Risk</th></tr>
      <tr><td>Director also works at the supplier</td><td>G1 · WORKS_AT</td><td class="risk">high</td></tr>
      <tr><td>Single source for two products</td><td>G2 · BUILDS</td><td>medium</td></tr>
      <tr><td>Shared address with a past vendor</td><td>enrichment</td><td>medium</td></tr>
    </table>
    <svg viewBox="0 0 360 200" width="100%" role="img" aria-label="Spend by supplier">
      <text x="0" y="14" font-size="13" fill="#6b7280">Spend by supplier (k$)</text>
      <g font-size="12" fill="#374151">
        <rect x="110" y="30" width="220" height="26" fill="#6366f1" rx="3"/><text x="0" y="48">Globex Data</text><text x="320" y="48" text-anchor="end" fill="#fff">840</text>
        <rect x="110" y="70" width="120" height="26" fill="#a5b4fc" rx="3"/><text x="0" y="88">Initech</text><text x="236" y="88">460</text>
        <rect x="110" y="110" width="70" height="26" fill="#a5b4fc" rx="3"/><text x="0" y="128">Umbrella</text><text x="186" y="128">270</text>
        <rect x="110" y="150" width="40" height="26" fill="#a5b4fc" rx="3"/><text x="0" y="168">Hooli</text><text x="156" y="168">150</text>
      </g>
    </svg>
  </div>
  <p class="note">Recommendation: escalate to procurement; confirm the director's role (suggested, awaiting a person).</p>
</body></html>`;
const agentReport = {
  id: 'rep-vendor', kind: 'document', subkind: 'upload', title: 'Vendor review · agent report', tags: [], status: 'confirmed',
  author_kind: 'agent', author_email: 'demo@graphlagoon.dev', provenance: { filename: 'vendor-review.html' }, current_version: 1,
  position: 0, accessible: true, pinned: [], created_at: now, _text: AGENT_REPORT_HTML,
  latest: { id: 'v-rep-vendor', item_id: 'rep-vendor', version: 1, sha256: 'd'.repeat(64), size_bytes: AGENT_REPORT_HTML.length, content_type: 'text/html', has_text: true, created_by: 'demo@graphlagoon.dev', author_kind: 'agent' },
};

/** The curated graph split in two: people ↔ companies, and companies → products. */
function caseSnapshot(sid: string) {
  const types = sid === 'src-social' ? ['WORKS_AT', 'KNOWS'] : ['BUILDS'];
  const edges = SCREENSHOT_GRAPH_RESPONSE.edges.filter((e) => types.includes(e.relationship_type));
  const ids = new Set(edges.flatMap((e) => [e.src, e.dst]));
  return {
    identity_keys: COMPANY_KEY,
    snapshot: {
      nodes: SCREENSHOT_GRAPH_RESPONSE.nodes
        .filter((n) => ids.has(n.node_id))
        .map((n) => ({ id: n.node_id, type: n.node_type, properties: n.properties })),
      edges: edges.map((e) => ({ id: e.edge_id, source: e.src, target: e.dst, type: e.relationship_type, properties: {} })),
    },
  };
}

/** Authenticated page with mock data. Reuses the E2E mock infrastructure. */
async function setupPage(page: Page) {
  await page.addInitScript((failedPayments) => {
    (window as any).__GRAPH_LAGOON_CONFIG__ = {
      dev_mode: true,
      database_enabled: false,
      agents_enabled: true,
      enrichment_sources: ['main.graphs', 'main.hr', 'main.sales.orders'],
      enrichment_providers: [{
        origin: { kind: 'database', label: 'Risk database' },
        name: 'lakebase-risk', label: 'Company risk (Lakebase)', description: 'risk_tier of each company, from the KYC table in Lakebase', targets: ['nodes'],
        columns: ['risk_tier'],
        params: [
          { name: 'as_of_days', type: 'int', required: false, default: 30, description: 'How far back a review still counts', choices: null, min: 1, max: 365 },
          { name: 'source', type: 'str', required: false, default: 'internal', description: 'Which register to read', choices: ['bureau', 'internal'], min: null, max: null },
        ],
      }],
      table_providers: [failedPayments, {
        about: 'company', origin: { kind: 'api', label: 'Sales API' },
        name: 'orders-api', label: 'Orders (sales service)',
        description: 'Orders of one company from the sales service, newest first. Use for recent purchases; one call per click.',
        targets: ['node'], columns: ['order_id', 'placed_at', 'amount', 'status'],
        params: [
          { name: 'company', type: 'str', required: true, default: null, description: 'Company id', choices: null, min: null, max: null },
          { name: 'days', type: 'int', required: false, default: 90, description: 'How many days back', choices: null, min: 1, max: 365 },
          { name: 'status', type: 'str', required: false, default: 'any', description: 'Order status', choices: ['any', 'open', 'paid'], min: null, max: null },
        ],
      }],
    };
    // Disables the stats-gl FPS overlay (see useDevPerf.ts) — the generator
    // runs against the dev server, where the overlay would otherwise show up.
    (window as any).__SCREENSHOT_MODE__ = true;
    localStorage.setItem('userEmail', 'demo@graphlagoon.dev');
    // Hide dev-only chrome that would look out of place in the docs.
    document.addEventListener('DOMContentLoaded', () => {
      const style = document.createElement('style');
      style.textContent =
        '[data-testid="nav-dev"], .exploration-unsaved { display: none !important; }';
      document.head.appendChild(style);
    });
  }, FAILED_PAYMENTS);

  // Set up API mocks first, then seed data (later routes take precedence)
  await setupAPIMocks(page);

  const contexts = [
    {
      ...SCREENSHOT_CONTEXT,
      identity_keys: COMPANY_KEY,
      enrichment_tables: DEMO_ENRICHMENT_TABLES,
      context_menu_actions: [TABLE_ACTION, CANVAS_TABLE_ACTION],
    },
    {
      ...SCREENSHOT_CONTEXT,
      identity_keys: COMPANY_KEY,
      id: 'ctx-supply',
      title: 'Supply Chain',
      description: 'Supplier and product graph',
      tags: ['env:prod', 'team:logistics'],
      node_types: ['Supplier', 'Product', 'Warehouse'],
      relationship_types: ['SUPPLIES', 'STORED_AT'],
    },
  ];

  const explorations = [
    {
      ...MOCK_EXPLORATION,
      id: 'exp-influencers',
      title: 'Key influencers',
      graph_context_id: SCREENSHOT_CONTEXT.id,
    },
    {
      ...MOCK_EXPLORATION,
      id: 'exp-bottlenecks',
      title: 'Supply chain bottlenecks',
      graph_context_id: 'ctx-supply',
    },
  ];

  await seedContexts(page, contexts);
  await seedCatalog(page, contexts[0], demoStates());
  // Edge enrichment queries answer for most edges, so "Your data → Context enrichments" has numbers.
  await seedEnrichmentRun(page, (id, query) => {
    const n = Number(id.slice(1));
    if (query === 'deals') return n % 4 === 0 ? { deal_size: 1000 + n * 37 } : null;
    return n % 5 === 4 ? null : { hiring_source: ['referral', 'job board', 'agency'][n % 3] };
  });
  await seedExplorations(page, explorations);
  await seedGraphResponse(page, SCREENSHOT_GRAPH_RESPONSE);
  await seedStylePresets(page, SCREENSHOT_CONTEXT.id, DEMO_PRESETS);
  await seedQueryTemplates(page, SCREENSHOT_CONTEXT.id, DEMO_TEMPLATES);
  await seedPrecomputedGraphs(page, SCREENSHOT_CONTEXT.id, {
    'demo-subgraph': {
      nodes: SCREENSHOT_GRAPH_RESPONSE.nodes,
      edges: SCREENSHOT_GRAPH_RESPONSE.edges,
    },
  });
  await seedSimilarityEndpoints(page, DEMO_SIMILARITY_ENDPOINTS);
  const { annotations } = await seedInvestigations(
    page,
    [...DEMO_CASES, TEAM_CASE],
    {
      'case-agents': [caseItem('src-social', SCREENSHOT_CONTEXT.id, 'Accounts', 0), ...TEAM_ITEMS],
      'case-vendor': [
        // The look saved on the item: the case canvas wears the docs preset.
        { ...caseItem('src-social', SCREENSHOT_CONTEXT.id, 'Social · who works where', 0), state: { look: DEMO_PRESETS.docs } },
        caseItem('src-supply', 'ctx-supply', 'Supply · who builds what', 1),
        agentReport,
      ],
    },
    [],
    { 'src-social': caseSnapshot('src-social'), 'src-supply': caseSnapshot('src-supply') },
    { 'case-agents': TEAM },
  );
  const role = (id: string, target: string, value: string, status = 'confirmed', author_kind = 'human') => ({
    id, kind: 'role', targets: [target], value: { role: value }, status, author_kind, author_email: 'demo@graphlagoon.dev', created_at: now,
  });
  annotations.set('case-vendor', [
    role('r1', 'person-0@ctx-screenshot', 'director'),
    role('r2', 'Company:globex data', 'related supplier', 'suggested', 'agent'),
  ]);
  await seedCaseTypes(page, [VENDOR_REVIEW]);
  // Advertise a named REST connection so the datasource picker shows the full
  // roster (rest-connections scene). Invisible everywhere else — the picker
  // only exists on the page that creates a context.
  await enableDatasources(page, { sql_warehouse: true, neptune: false }, [
    MOCK_REST_CONNECTION,
  ]);
}

/** A source fed by a topic, as the server announces it. */
const FAILED_PAYMENTS = {
  name: 'failed-payments',
  label: 'Failed payments',
  description: 'The last declined payments of one company, with the reason. Ask it when a company has many failed payments.',
  targets: ['node'],
  about: 'company',
  origin: { kind: 'topic', label: 'topic payments.declined.v1, through a table', max_age_minutes: 60 },
  columns: ['at', 'amount', 'reason'],
  params: [
    { name: 'company', type: 'str', required: true, default: null, description: 'Id of the company', choices: null, min: null, max: null },
    { name: 'days', type: 'int', required: false, default: 30, description: 'How many days back', choices: null, min: 1, max: 90 },
  ],
};

/** How the last question to each source of the demo context went, relative to now. */
function demoStates() {
  const ago = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();
  return {
    failed_payments: { description: FAILED_PAYMENTS.description, origin: FAILED_PAYMENTS.origin, state: 'late', last_answer_at: ago(12), data_until: ago(195) },
    orders: { origin: { kind: 'api', label: 'Sales API' }, state: 'answered', last_answer_at: ago(5), duration_ms: 380 },
    company_risk: { origin: { kind: 'database', label: 'Risk database' }, state: 'last_failed', last_failure_at: ago(40), last_failure: 'ENRICHMENT_PROVIDER_TIMEOUT' },
  };
}

async function mockSourceTry(page: Page) {
  await page.route('**/graphlagoon/api/graph-contexts/*/sources/try', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      status: 'succeeded', problems: {}, truncated: false, error: null, duration_ms: 210,
      data_until: new Date(Date.now() - 20 * 60_000).toISOString(), columns: ['at', 'amount', 'reason'],
      rows: [['22 Dec 18:40', '1200.00', 'insufficient funds'], ['22 Dec 18:39', '2400.00', 'insufficient funds'], ['19 Dec 09:12', '90.00', 'expired card']],
    }),
  }));
}

const DEMO_ENRICHMENT_TABLES = [
  { name: 'hr_hires', label: 'Hiring source', table: 'main.hr.hires' },
  {
    name: 'hiring',
    label: 'Hiring source of each job',
    table: 'main.hr.offers',
    query: {
      sql: "SELECT e.edge_id, h.source AS hiring_source\nFROM graph_edges e\nJOIN main.hr.offers o ON o.person_id = e.src AND o.company_id = e.dst\nJOIN main.hr.hires h ON h.offer_id = o.id",
      run: 'auto',
    },
  },
  {
    name: 'deals',
    label: 'Deal size of each purchase',
    table: 'main.sales.orders',
    query: { sql: "SELECT e.edge_id, sum(o.amount) AS deal_size\nFROM graph_edges e\nJOIN main.sales.orders o ON o.buyer_id = e.src AND o.product_id = e.dst\nGROUP BY e.edge_id", run: 'manual' },
  },
  {
    name: 'company_risk',
    label: 'Company risk (Lakebase)',
    description: 'Risk tier of each company from the risk service. Run before grouping or colouring by risk.',
    provider: { name: 'lakebase-risk', target: 'nodes', run: 'manual', params: { as_of_days: 90 }, runtime_params: ['as_of_days'] },
  },
  {
    name: 'failed_payments',
    label: 'Failed payments',
    table_provider: { name: 'failed-payments', runtime_params: ['company', 'days'] },
  },
  {
    // A table source: the context declares the provider under its own name (for actions and agents).
    name: 'orders',
    label: 'Orders of a company',
    description: 'Orders of one company from the sales service, newest first. Use for recent purchases.',
    table_provider: { name: 'orders-api', params: { status: 'paid' }, runtime_params: ['company', 'days'] },
  },
];

// A right-click table action and what its query answers (context-menu-actions/table).
const TABLE_ACTION = {
  id: 'people-2-hops', label: 'People within 2 hops', enabled: true, kind: 'run-query-template',
  templateId: 'tpl-neighbors', templateName: 'Neighbors within N hops', resultMode: 'table',
  paramBindings: { node: '{node_id}' }, match: { target: 'node', nodeTypes: ['Company'] },
};
// A table computed from the graph on the canvas (context-menu-actions/canvas-table).
const CANVAS_TABLE_ACTION = {
  id: 'canvas-people', label: 'People nearby (canvas)', enabled: true, kind: 'show-table',
  match: { target: 'node', nodeTypes: ['Company'] },
  source: { type: 'neighborhood', hops: 2, direction: 'any', nodeTypes: ['Person'], list: 'nodes' },
};
const TABLE_ROWS: (string | null)[][] = [
  ['person-3', 'Person', 'Ana Souza', 'Lisbon', '1'],
  ['person-11', 'Person', 'Bruno Lima', 'Berlin', '1'],
  ['person-14', 'Person', 'Carla Dias', 'Lisbon', '1'],
  ['person-22', 'Person', 'Diego Alves', 'Tokyo', '2'],
  ['person-27', 'Person', 'Elisa Rocha', 'São Paulo', '2'],
  ['person-31', 'Person', 'Fábio Nunes', 'Berlin', '2'],
  ['person-40', 'Person', 'Gabriela Reis', 'Tokyo', '2'],
];

interface Scene {
  /** docs/guide/ page slug this image belongs to (`index` for the landing page). */
  guide: string;
  /** Distinguishes multiple images for the same guide. */
  scene: string;
  path: string;
  /**
   * A page of text and forms: drawn at about the width of the guide's column and cut to this
   * element, so it can be read there. A full window shrinks to half its size.
   */
  cut?: string;
  /** Interactions to run before capturing (panels, menus, waits). */
  prepare?: (page: Page) => Promise<void>;
}

const SCENES: Scene[] = [
  {
    guide: 'investigations',
    scene: 'queue',
    path: '/investigations',
    prepare: async (page) => {
      await expect(page.getByTestId('investigation-row-case-vendor')).toBeVisible();
      await page.getByTestId('investigations-type').selectOption('vendor_due_diligence');
      await page.waitForTimeout(300);
    },
  },
  {
    guide: 'investigations',
    scene: 'workspace',
    path: '/investigations/case-vendor',
    prepare: async (page) => {
      await waitForGraphSettled(page);
      // The first fit runs before the layout spreads out; Space + C refits.
      await page.locator(CANVAS).hover();
      await page.keyboard.down('Space');
      await page.keyboard.press('c');
      await page.keyboard.up('Space');
      await page.waitForTimeout(1000);
    },
  },
  {
    // The Look panel of the case: the saved look of the graph on the canvas.
    guide: 'investigations',
    scene: 'look-panel',
    path: '/investigations/case-vendor',
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await page.getByTestId('workspace-look-btn').click();
      await expect(page.getByTestId('panel-look')).toBeVisible();
      await page.waitForTimeout(400);
    },
  },
  {
    // An agent's HTML report in the reader: where the canvas is, the material and the inspector at hand.
    guide: 'investigations',
    scene: 'item-viewer',
    path: '/investigations/case-vendor?view=rep-vendor',
    prepare: async (page) => {
      await expect(page.getByTestId('item-viewer')).toBeVisible();
      await expect(page.frameLocator('[data-testid="item-html"]').getByText('Vendor review · Globex Data')).toBeVisible();
      await page.waitForTimeout(300);
    },
  },
  {
    // What a person sees first on a case several agents work on.
    guide: 'agents-mcp',
    scene: 'case-team',
    path: '/investigations/case-agents',
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await page.getByTestId('need-disagreement').getByTestId('need-open').click();
      await expect(page.getByTestId('discussion-title')).toBeVisible();
      await page.waitForTimeout(800);
    },
  },
  {
    // Where each artifact came from, with the report that went out of date.
    guide: 'agents-mcp',
    scene: 'case-origin',
    path: '/investigations/case-agents',
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await page.getByTestId('need-outdated').getByTestId('need-open').click();
      await page.getByTestId('item-see-origin').click();
      await expect(page.getByTestId('origin-team-report')).toBeVisible();
      await page.waitForTimeout(400);
    },
  },
  {
    guide: 'index',
    scene: 'contexts',
    path: '/contexts',
    prepare: async (page) => {
      await page
        .waitForSelector('[data-testid="context-card"], .context-card, h1', { timeout: 10_000 })
        .catch(() => {});
      await page.waitForTimeout(500);
    },
  },
  {
    guide: 'index',
    scene: 'graph',
    path: GRAPH_URL,
    prepare: waitForGraphSettled,
  },
  {
    // The creation page for a triple-store-only warehouse: no node tables
    // in the datasets listing, so the "No node table" checkbox is pre-checked
    // and the node column mapping is hidden.
    guide: 'triple-stores',
    scene: 'nodeless-context',
    cut: '.cx-cols',
    path: '/contexts',
    prepare: async (page) => {
      await page.route('**/graphlagoon/api/datasets', (route) => {
        route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            edge_tables: ['warehouse.graph.triples'],
            node_tables: [],
          }),
        });
      });
      await page.getByTestId('create-context-btn').click();
      await expect(page.getByTestId('no-node-table-checkbox')).toBeChecked();
      await page.getByTestId('assign-edge-warehouse.graph.triples').click();
      await expect(page.getByTestId('preview-edges')).toBeVisible();
      await page.getByTestId('context-name').fill('Supply-chain triples');
      await page.waitForTimeout(300);
    },
  },
  {
    guide: 'explorations',
    scene: 'list',
    path: '/explorations',
    prepare: async (page) => {
      await page.waitForTimeout(500);
    },
  },
  {
    // "Your data" on an exploration (BYOD-2): a risk list keyed by person id,
    // with the preview of what it will set.
    guide: 'bring-your-own-data',
    scene: 'enrich',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await page.getByTestId('toolbar-your-data').click();
      const rows = Array.from({ length: 12 }, (_, i) => `person-${i};${['high', 'medium', 'low'][i % 3]};${['retail', 'private'][i % 2]};${2015 + (i % 9)}`);
      await page.getByTestId('your-data-enrich-file').setInputFiles({
        name: 'risk-review-2026.csv',
        mimeType: 'text/csv',
        buffer: Buffer.from(['person_id;risk;segment;customer_since', ...rows].join('\n')),
      });
      await expect(page.getByTestId('your-data-enrich-preview')).toBeVisible();
      await page.waitForTimeout(300);
    },
  },
  {
    // The context form's Enrichments: authorized tables, a query on edges, YAML import and "Ask an AI".
    guide: 'bring-your-own-data',
    scene: 'enrichment-tables',
    cut: '[data-testid="sources-text"]',
    path: '/contexts/ctx-screenshot?tab=sources',
    prepare: async (page) => {
      await page.getByTestId('sources-as-text').click();
      await page.getByTestId('enrichment-export').click();
      await page.waitForTimeout(300);
    },
  },
  {
    // A provider entry in the context form: what it adds, its parameters, and what a run may change.
    guide: 'bring-your-own-data',
    scene: 'enrichment-provider',
    cut: '[data-testid="source-setup"]',
    path: '/contexts/ctx-screenshot?tab=sources',
    prepare: async (page) => {
      await page.getByTestId('source-edit-company_risk').click();
      await expect(page.getByTestId('enrichment-provider-params')).toBeVisible();
      await page.waitForTimeout(300);
    },
  },
  {
    // A table source in the context form: the provider under the context's own name, and what a caller may set.
    guide: 'bring-your-own-data',
    scene: 'table-source',
    cut: '[data-testid="source-setup"]',
    path: '/contexts/ctx-screenshot?tab=sources',
    prepare: async (page) => {
      await page.getByTestId('source-edit-orders').click();
      await expect(page.getByTestId('enrichment-provider-params')).toBeVisible();
      await page.waitForTimeout(300);
    },
  },
  {
    // What is ready on the server, found by what it answers.
    guide: 'sources',
    scene: 'add',
    cut: '[data-testid="source-choose"]',
    path: '/contexts/ctx-screenshot?tab=sources',
    prepare: async (page) => {
      await page.getByTestId('source-add').click();
      await page.getByTestId('source-question').fill('payments');
      await expect(page.getByTestId('source-pick-failed-payments')).toBeVisible();
      await page.waitForTimeout(300);
    },
  },
  {
    // Setting one up with a real question beside it.
    guide: 'sources',
    scene: 'setup',
    cut: '[data-testid="source-setup"]',
    path: '/contexts/ctx-screenshot?tab=sources',
    prepare: async (page) => {
      await mockSourceTry(page);
      const without = { ...SCREENSHOT_CONTEXT, enrichment_tables: DEMO_ENRICHMENT_TABLES.filter((t) => t.name !== 'failed_payments') };
      await seedContexts(page, [without]);
      await page.reload();
      await page.getByTestId('source-add').click();
      await page.getByTestId('source-pick-failed-payments').click();
      await page.getByTestId('source-try-id').fill('company-0');
      await page.getByTestId('source-try-ask').click();
      await expect(page.getByTestId('source-try-result')).toBeVisible();
      await page.waitForTimeout(300);
    },
  },
  {
    // What each source answers and how it is doing: one answered, one late, one that failed.
    guide: 'sources',
    scene: 'list',
    cut: '[data-testid="context-sources"]',
    path: '/contexts/ctx-screenshot?tab=sources',
    prepare: async (page) => {
      await expect(page.getByTestId('source-failed_payments')).toContainText('Data is late');
      await page.waitForTimeout(300);
    },
  },
  {
    // The search an agent runs, and its answer.
    guide: 'sources',
    scene: 'agents',
    cut: '[data-testid="context-agents"]',
    path: '/contexts/ctx-screenshot?tab=agents',
    prepare: async (page) => {
      await page.route('**/graphlagoon/api/graph-contexts/search?**', (route) => route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ total: 1, partial: false, contexts: [{ id: 'ctx-screenshot', title: 'x', matched_sources: [{
          name: 'failed_payments', label: 'Failed payments', answers: FAILED_PAYMENTS.description, returns: ['at', 'amount (EUR)', 'reason'],
          origin: FAILED_PAYMENTS.origin.label, state: 'late', data_until: '2026-12-23T11:05:00+00:00',
          ask_with: { tool: 'query_source', args: { context_id: 'ctx-screenshot', name: 'failed_payments', params: { company: '<node id>', days: 30 } } },
        }] }] }),
      }));
      await page.getByTestId('agents-search').fill('declined payments of a company');
      await page.keyboard.press('Enter');
      await expect(page.getByTestId('agents-answer')).toBeVisible();
      await page.waitForTimeout(300);
    },
  },
  {
    guide: 'getting-started',
    scene: 'context',
    cut: '.cx-page',
    path: '/contexts/ctx-screenshot',
    prepare: async (page) => {
      await expect(page.getByTestId('context-attention')).toContainText('late');
      await page.waitForTimeout(300);
    },
  },
  {
    // Settings: how the tables are read, what cases use, how the graph opens.
    guide: 'getting-started',
    scene: 'context-settings',
    cut: '[data-testid="context-settings"]',
    path: '/contexts/ctx-screenshot?tab=settings',
    prepare: async (page) => {
      await page.getByTestId('context-settings').waitFor();
      await page.waitForTimeout(300);
    },
  },
  {
    // One part being edited: the same person in other contexts, amount and time.
    guide: 'getting-started',
    scene: 'context-edit-cases',
    cut: '[data-testid="context-settings-modal"] .modal',
    path: '/contexts/ctx-screenshot?tab=settings',
    prepare: async (page) => {
      await page.getByTestId('edit-cases').click();
      await page.getByTestId('semantics-amount').fill('amount');
      await page.getByTestId('semantics-currency').fill('EUR');
      await page.getByTestId('semantics-time').fill('paid_at');
      await page.waitForTimeout(300);
    },
  },
  {
    // The tables, how their columns were read, and real edges, before saving.
    guide: 'getting-started',
    scene: 'new-context',
    cut: '.cx-cols',
    path: '/contexts/new?edge_table=test_db.edges&node_table=test_db.nodes',
    prepare: async (page) => {
      await page.getByTestId('datasource-option-sql_warehouse').waitFor();
      await expect(page.getByTestId('preview-edges')).toBeVisible();
      await page.getByTestId('context-name').fill('People and companies');
      await page.getByTestId('preview-columns').scrollIntoViewIfNeeded();
      await page.waitForTimeout(300);
    },
  },
  {
    // Enrichment queries of the context: one ran after the query, one is run by hand.
    guide: 'bring-your-own-data',
    scene: 'databricks',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await page.getByTestId('toolbar-your-data').click();
      await page.getByTestId('your-data-tab-databricks').click();
      const manual = page.getByTestId('your-data-databricks-query').nth(1);
      await manual.getByTestId('your-data-databricks-run').click();
      await expect(manual.getByTestId('your-data-databricks-outcome')).toBeVisible();
      await page.getByTestId('your-data-databricks-query').first().locator('summary').click();
      await page.waitForTimeout(300);
    },
  },
  {
    // The Enrichment chip after a provider failed: its reason, and Retry.
    guide: 'bring-your-own-data',
    scene: 'enrichment-status',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await page.route('**/graphlagoon/api/graph-contexts/*/enrichment/company_risk/run', (route) =>
        route.fulfill({
          status: 502,
          contentType: 'application/json',
          body: JSON.stringify({ detail: { error: { code: 'ENRICHMENT_PROVIDER_FAILED', message: 'The KYC table could not be read', details: {} } } }),
        }),
      );
      await page.getByTestId('toolbar-your-data').click();
      await page.getByTestId('your-data-tab-databricks').click();
      const provider = page.getByTestId('your-data-databricks-query').nth(2);
      await provider.getByTestId('your-data-databricks-run').click();
      await expect(provider.getByTestId('your-data-databricks-outcome')).toContainText('ENRICHMENT_PROVIDER_FAILED');
      await page.keyboard.press('Escape');
      await page.getByTestId('enrichment-status-chip').click();
      await page.getByTestId('enrichment-status-panel').waitFor();
      await page.waitForTimeout(300);
    },
  },
  {
    // The Data Table marks the edge columns an enrichment query wrote (blue database mark).
    guide: 'bring-your-own-data',
    scene: 'table',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await page.getByTitle('Data Table').click();
      await page.waitForSelector('.data-table-drawer', { timeout: 10_000 });
      await page.locator('.data-table-drawer .tab-btn', { hasText: 'Edges' }).click();
      await page.getByTestId('data-table-enriched-col').first().waitFor({ timeout: 10_000 });
      await page.waitForTimeout(400);
    },
  },
  {
    guide: 'style-presets',
    scene: 'modal',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await openLook(page, 'presets');
      await expect(page.getByTestId('style-presets')).toBeVisible();
      await page.waitForTimeout(300);
    },
  },
  {
    guide: 'query-templates',
    scene: 'panel',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await openPanel(page, 'Query Templates');
    },
  },
  {
    guide: 'query-templates',
    scene: 'after-run',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await openPanel(page, 'Query Templates');
      await page.getByTitle('New Template').click();
      const afterRun = page.getByTestId('template-after-run');
      await afterRun.getByTestId('template-after-run-layout').selectOption('ego');
      await afterRun.getByTestId('template-after-run-focus').fill('$node_id');
      await afterRun.getByTestId('template-after-run-hops').fill('2');
      await afterRun.scrollIntoViewIfNeeded();
      await page.waitForTimeout(300);
    },
  },
  {
    guide: 'labels',
    scene: 'panel',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await openLook(page, 'labels');
    },
  },
  {
    guide: 'labels',
    scene: 'import',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await openLook(page, 'labels');
      await page.getByTestId('label-import-toggle').click();
      // What an AI answers with: one rule per type, applied in one go.
      await page.getByTestId('label-import-text').fill(
        JSON.stringify(
          {
            defaults: { nodeTemplate: '{prop:name|truncate:24:...}' },
            rules: [
              { name: 'Person', target: 'node', types: ['Person'], template: '{prop:name}{br}{prop:role}', priority: 20 },
              { name: 'Company', target: 'node', types: ['Company'], template: '{prop:name|upper}', priority: 20 },
            ],
          },
          null,
          2,
        ),
      );
      await expect(page.getByTestId('label-import-summary')).toBeVisible();
      // fill() leaves the textarea scrolled to its end; show the start.
      await page.getByTestId('label-import-text').evaluate((el) => (el.scrollTop = 0));
    },
  },
  {
    guide: 'labels',
    scene: 'rule-modal',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await openLook(page, 'labels');
      // The Tooltips tab's + button opens the editor preset to that surface.
      await page.getByTestId('labels-tab-tooltips').click();
      await page.locator('.add-rule-btn').click();
      const modal = page.getByTestId('rule-editor-modal');
      await expect(modal).toBeVisible();
      // Show the tooltip-surface flow: per-type tooltip with a live preview.
      await modal.getByTestId('rule-name').fill('Person tooltips');
      await modal.getByTestId('rule-types').getByText('Person', { exact: true }).click();
      await modal.getByTestId('rule-template').fill('{prop:name}{br}{prop:role}');
      // Let the preview debounce render.
      await page.waitForTimeout(600);
    },
  },
  {
    guide: 'labels',
    scene: 'tooltip',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      // The docs style preset carries a multi-line node tooltip template.
      await hoverNode(page, 'person-0');
      await expect(page.getByTestId('graph-tooltip')).toBeVisible();
      await page.waitForTimeout(200);
    },
  },
  {
    guide: 'exploring-the-graph',
    scene: 'filters',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await openPanel(page, 'Filters');
    },
  },
  {
    // Property allowlist active: Style panel picker + pruned Data Table with
    // its "Showing N of M properties · Show all" hint.
    guide: 'exploring-the-graph',
    scene: 'property-visibility',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await openLook(page, 'style');
      await page.getByTestId('property-visibility-node-toggle').check();
      await page.getByTestId('property-visibility-node').click();
      await page.getByRole('option', { name: 'role' }).click();
      await page.getByRole('option', { name: 'city' }).click();
      await page.keyboard.press('Escape');
      // The section sits at the bottom of the Style panel — scroll it into frame.
      await page
        .locator('.aesthetics-panel')
        .evaluate((el) => el.scrollTo(0, el.scrollHeight));
      await page.getByTitle('Data Table').click();
      await page.waitForSelector('.data-table-drawer', { timeout: 10_000 });
      await page.waitForTimeout(400);
    },
  },
  {
    // The "Hide empty properties and metrics" switch in Style → Details Display.
    guide: 'exploring-the-graph',
    scene: 'hide-empty-values',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await openLook(page, 'style');
      // The section sits near the bottom of the Style panel — scroll it in.
      await page
        .locator('.aesthetics-panel')
        .evaluate((el) => el.scrollTo(0, el.scrollHeight));
      await page.getByTestId('hide-empty-values-toggle').waitFor();
      await page.waitForTimeout(300);
    },
  },
  {
    guide: 'clusters',
    scene: 'programs',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await openPanel(page, 'Clusters');
      await page.getByTestId('cluster-manage-programs').click();
      await page.getByTestId('cluster-program-library').waitFor();
      await page.waitForTimeout(400);
    },
  },
  {
    // The panel results first: the run bar folded into its summary, the
    // groups as layers with one shown alone, the canvas showing only it.
    guide: 'clusters',
    scene: 'panel',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await openPanel(page, 'Clusters');
      await page.getByTestId('community-algorithm-select').selectOption('cluster-program:default-group-by-node-type');
      await page.getByTestId('cluster-run').click();
      await page.getByTestId('cluster-run-summary').waitFor();
      await page.locator('[data-testid^="group-name-community:"]').first().click();
      await page.getByTestId('status-isolation').waitFor();
      await page.waitForTimeout(600);
    },
  },
  {
    guide: 'communities-metrics',
    scene: 'metrics',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await openPanel(page, 'Metrics');
    },
  },
  {
    // Visual Mapping tab with the Node Color section active: built-in Degree
    // driving the gradient, low/high color pickers visible, canvas recolored.
    guide: 'communities-metrics',
    scene: 'color-mapping',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await openPanel(page, 'Metrics');
      await page.getByText('Visual Mapping').click();
      await page.getByTestId('node-color-metric-select').selectOption('__builtin_degree');
      await page.getByTestId('node-color-min').waitFor({ timeout: 5_000 });
      await page.waitForTimeout(600);
    },
  },
  {
    // Built-in Degree flagged as a Data Table column: Metrics panel checkbox
    // checked + the drawer showing the numeric Degree column.
    guide: 'communities-metrics',
    scene: 'table-columns',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await openPanel(page, 'Metrics');
      await page.getByTestId('metric-table-toggle-__builtin_degree').check();
      await page.getByTitle('Data Table').click();
      await page.waitForSelector('.data-table-drawer', { timeout: 10_000 });
      await page.waitForTimeout(400);
    },
  },
  {
    // Custom tab: the auto-run metric already computed, the manual one waiting
    // for Recompute, plus the Import/Export and robot buttons.
    guide: 'communities-metrics',
    scene: 'custom',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await openPanel(page, 'Metrics');
      await page.getByTestId('metrics-tab-custom').click();
      await page
        .getByTestId('custom-metric-status-cm-city-tag')
        .filter({ hasText: 'done' })
        .waitFor({ timeout: 15_000 });
      await page.waitForTimeout(300);
    },
  },
  {
    // The editor with a definition tested against the current graph.
    guide: 'communities-metrics',
    scene: 'custom-editor',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await openPanel(page, 'Metrics');
      await page.getByTestId('metrics-tab-custom').click();
      await page.getByTestId('custom-metric-edit-cm-neighbour-degree').click();
      await page.getByTestId('custom-metric-test').click();
      await page.getByTestId('custom-metric-test-results').waitFor({ timeout: 15_000 });
      await page.waitForTimeout(500);
    },
  },
  {
    guide: 'context-menu-actions',
    scene: 'menu',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      // Same retry loop as context-menu.spec.ts — the raycast runs per frame,
      // so a right-click can land while the camera is still easing.
      const menu = page.getByTestId('graph-context-menu');
      let opened = false;
      for (let attempt = 0; attempt < 5 && !opened; attempt++) {
        await hoverNode(page, 'person-0');
        await page.mouse.down({ button: 'right' });
        await page.mouse.up({ button: 'right' });
        opened = await menu
          .waitFor({ state: 'visible', timeout: 2_000 })
          .then(() => true)
          .catch(() => false);
      }
      await expect(menu).toBeVisible();
      await page.waitForTimeout(200);
    },
  },
  {
    guide: 'context-menu-actions',
    scene: 'table',
    path: GRAPH_URL,
    prepare: async (page) => {
      await mockMenuActionTable(page, {
        columns: ['node_id', 'node_type', 'name', 'city', 'hop'],
        rows: TABLE_ROWS,
        templateName: 'Neighbors within N hops',
        parameters: [
          { id: 'node', label: 'Node', value: 'company-0' },
          { id: 'max_hops', label: 'Hops', value: '2' },
          { id: 'type', label: 'Node type', value: 'Person' },
        ],
      });
      await waitForGraphSettled(page);
      const menu = page.getByTestId('graph-context-menu');
      let opened = false;
      for (let attempt = 0; attempt < 5 && !opened; attempt++) {
        await hoverNode(page, 'company-0');
        await page.mouse.down({ button: 'right' });
        await page.mouse.up({ button: 'right' });
        opened = await menu.waitFor({ state: 'visible', timeout: 2_000 }).then(() => true).catch(() => false);
      }
      await menu.getByText('People within 2 hops').click();
      await page.getByTestId('menu-action-table-modal').locator('.p-datatable').waitFor({ timeout: 15_000 });
      await page.waitForTimeout(400);
    },
  },
  {
    // The action editor on "Table from a provider": the context's table source, what it returns and its parameters.
    guide: 'context-menu-actions',
    scene: 'table-provider',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await openLook(page, 'behaviors');
      await page.getByTestId('behavior-open-menu-actions').click();
      await page.getByTestId('menu-action-add').click();
      await page.getByTestId('menu-action-label').fill('Orders of this company');
      await page.getByTestId('menu-action-kind').selectOption('run-table-provider');
      await page.getByTestId('menu-action-provider-select').selectOption('orders');
      await page.getByTestId('menu-action-provider-how-company').selectOption('bind');
      await page.getByTestId('menu-action-provider-value-company').fill('{node_id}');
      await page.getByTestId('menu-action-table-provider').scrollIntoViewIfNeeded();
      await page.waitForTimeout(300);
    },
  },
  {
    guide: 'context-menu-actions',
    scene: 'canvas-table',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      const menu = page.getByTestId('graph-context-menu');
      let opened = false;
      for (let attempt = 0; attempt < 5 && !opened; attempt++) {
        await hoverNode(page, 'company-0');
        await page.mouse.down({ button: 'right' });
        await page.mouse.up({ button: 'right' });
        opened = await menu.waitFor({ state: 'visible', timeout: 2_000 }).then(() => true).catch(() => false);
      }
      await menu.getByText('People nearby (canvas)').click();
      await page.getByTestId('menu-action-table-modal').locator('.p-datatable').waitFor({ timeout: 15_000 });
      await page.waitForTimeout(400);
    },
  },
  {
    guide: 'layout-url-overrides',
    scene: 'ego',
    path: `${GRAPH_URL}&layout=ego&layout.ego.focusNodeId=person-0`,
    prepare: waitForGraphSettled,
  },
  {
    guide: 'precomputed-graphs',
    scene: 'status',
    path: `${GRAPH_URL}&precomputed=demo-subgraph`,
    prepare: waitForGraphSettled,
  },
  {
    guide: 'similarity',
    scene: 'panel',
    path: GRAPH_URL,
    prepare: async (page) => {
      await waitForGraphSettled(page);
      await openPanel(page, 'Clusters');
      await page.getByRole('button', { name: 'Similarity' }).click();
      await page.waitForTimeout(400);
      // Configure the form so the dynamic param inputs are on screen.
      await page.selectOption('#sim-endpoint', 'embedding-cosine');
      await page.selectOption('#sim-node-type', { label: 'Person' });
      await page.waitForTimeout(300);
    },
  },
  {
    guide: 'exploring-the-graph',
    scene: 'ego-crowded',
    path: `${GRAPH_URL}&layout=ego&layout.ego.focusNodeId=hub`,
    prepare: async (page) => {
      await seedGraphResponse(page, partnerRegister(300, [0, 1, 2, 3, 4, 5, 6, 7]));
      await page.reload();
      await expect(page.getByTestId('graph-status-bar')).toContainText('303 nodes', { timeout: 15_000 });
      await page.getByTestId('graph-toolbar-layout').click();
      await page.getByTestId('ego-ring-ordering').selectOption('node-type');
      await page.waitForTimeout(2500);
      await page.getByTestId('graph-toolbar-layout').click();
      await page.getByTestId('canvas-toolbar-fit').click({ timeout: 30_000 });
      await page.waitForTimeout(2000);
    },
  },
  {
    // The QSA demo opened as is: the automatic adjustments arrange both hubs.
    guide: 'exploring-the-graph',
    scene: 'auto-adjust',
    path: GRAPH_URL,
    prepare: async (page) => {
      await seedGraphResponse(page, qsaDemo());
      await page.reload();
      await expect(page.getByTestId('graph-status-bar')).toContainText('485 nodes', { timeout: 15_000 });
      await expect(page.getByTestId('status-auto-hub-leaves')).toBeVisible({ timeout: 20_000 });
      await page.waitForTimeout(5000);
      await page.getByTestId('canvas-toolbar-fit').click({ timeout: 30_000 });
      await page.waitForTimeout(2500);
    },
  },
  {
    // A node's neighbours: the side panel on the big hub.
    guide: 'exploring-the-graph',
    scene: 'neighbors',
    path: GRAPH_URL,
    prepare: async (page) => {
      await seedGraphResponse(page, qsaDemo());
      await page.reload();
      await expect(page.getByTestId('graph-status-bar')).toContainText('485 nodes', { timeout: 15_000 });
      await page.waitForTimeout(5000);
      await page.evaluate(() => {
        const g = (document.querySelector('#app') as any).__vue_app__.config.globalProperties.$pinia._s.get('graph');
        g.selectNode('aurora');
      });
      await expect(page.getByTestId('neighbor-summary')).toBeVisible();
      await page.getByTestId('canvas-toolbar-fit').click({ timeout: 30_000 });
      await page.waitForTimeout(2500);
    },
  },
  {
    // Expanding a node with 380 edges asks what to load.
    guide: 'exploring-the-graph',
    scene: 'expand-dialog',
    path: GRAPH_URL,
    prepare: async (page) => {
      const qsa = qsaDemo();
      await seedGraphResponse(page, { ...qsa, nodes: qsa.nodes.filter((n) => n.node_id === 'aurora' || n.node_id === 'boreal'), edges: [] });
      await page.route('**/graphlagoon/api/graph-contexts/*/neighbor-summary', (route) =>
        route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            supported: true,
            total_edges: 380,
            buckets: [
              { relationship_type: 'SOCIO_DE', direction: 'in', edges: 304 },
              { relationship_type: 'ADMINISTRA', direction: 'in', edges: 76 },
            ],
          }),
        }),
      );
      await page.reload();
      await expect(page.getByTestId('graph-status-bar')).toContainText('2 nodes', { timeout: 15_000 });
      await page.waitForTimeout(2000);
      await page.evaluate(() => {
        const g = (document.querySelector('#app') as any).__vue_app__.config.globalProperties.$pinia._s.get('graph');
        void g.requestExpand('aurora');
      });
      await expect(page.getByTestId('expand-dialog')).toBeVisible();
      await page.getByTestId('expand-type-ADMINISTRA').uncheck();
      await page.waitForTimeout(300);
    },
  },
  {
    guide: 'exploring-the-graph',
    scene: 'hub-leaves',
    path: GRAPH_URL,
    prepare: async (page) => {
      // A partner register replaces the demo graph: 300 partners of one company.
      await seedGraphResponse(page, partnerRegister(300, [0, 1, 2, 3, 4, 5, 6, 7]));
      await page.reload();
      await expect(page.getByTestId('graph-status-bar')).toContainText('303 nodes', { timeout: 15_000 });
      await page.getByTestId('graph-toolbar-layout').click();
      await page.getByTestId('hub-leaves-mode').selectOption('petals');
      await page.getByTestId('hub-leaves-key').selectOption('edge:role');
      await page.waitForTimeout(6000);
      await page.getByTestId('graph-toolbar-layout').click();
      await page.getByTestId('canvas-toolbar-fit').click({ timeout: 30_000 });
      await page.waitForTimeout(2500);
    },
  },
  {
    guide: 'rest-connections',
    scene: 'picker',
    cut: '[data-testid="datasource-picker"]',
    path: '/contexts',
    prepare: async (page) => {
      await page.getByTestId('create-context-btn').click();
      await expect(page.getByTestId('datasource-picker')).toBeVisible();
      await page.waitForTimeout(400);
    },
  },
];

test.describe('Documentation Screenshots', () => {
  test.beforeEach(async ({ page }) => {
    await setupPage(page);
  });

  for (const s of SCENES) {
    test(`${s.guide}-${s.scene}`, async ({ page }) => {
      if (s.cut) await page.setViewportSize({ width: 880, height: 1200 });
      await page.goto(s.path);
      await s.prepare?.(page);
      if (s.cut) {
        await page.mouse.move(0, 0);
        await page.locator(s.cut).first().screenshot({ path: screenshotPath(`${s.guide}-${s.scene}`) });
        return;
      }
      await page.screenshot({
        path: screenshotPath(`${s.guide}-${s.scene}`),
        fullPage: false,
      });
    });
  }

  test('getting-started-login', async ({ browser }) => {
    // Fresh context without the auth init script
    const context = await browser.newContext({
      viewport: { width: 1440, height: 900 },
    });
    const page = await context.newPage();

    await page.addInitScript(() => {
      (window as any).__GRAPH_LAGOON_CONFIG__ = {
        dev_mode: true,
        database_enabled: false,
      };
      (window as any).__SCREENSHOT_MODE__ = true;
    });

    await setupAPIMocks(page);
    await page.goto('/login');
    await page.waitForTimeout(500);

    await page.screenshot({
      path: screenshotPath('getting-started-login'),
      fullPage: false,
    });

    await context.close();
  });

  test('sources-admin', async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 880, height: 900 } });
    const page = await context.newPage();
    await page.addInitScript(() => {
      (window as any).__GRAPH_LAGOON_CONFIG__ = { dev_mode: false, database_enabled: false, is_superuser: true };
      (window as any).__SCREENSHOT_MODE__ = true;
      localStorage.setItem('userEmail', 'admin@graphlagoon.dev');
    });
    await setupAPIMocks(page);
    await seedAdmin(page);
    const states = demoStates();
    const use = (title: string, source: string, state: object) => ({ context_id: title, context: title, owner_email: 'demo@graphlagoon.dev', source, ...state });
    const entry = (over: object) => ({ entry_field: 'table_provider', does: '', description: '', params: [], ...over });
    await page.route('**/graphlagoon/api/admin/sources', (route) => route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        sources: [
          entry({ ...FAILED_PAYMENTS, used_by: [use('Social Network', 'failed_payments', states.failed_payments), use('Payments', 'failed_payments', { state: 'not_asked' })], ...states.failed_payments }),
          entry({ name: 'orders-api', label: 'Orders (sales service)', used_by: [use('Social Network', 'orders', states.orders)], ...states.orders }),
          entry({ entry_field: 'provider', name: 'lakebase-risk', label: 'Company risk', used_by: [use('Social Network', 'company_risk', states.company_risk)], ...states.company_risk }),
          entry({ name: 'new-devices', label: 'New devices', origin: { kind: 'topic', label: 'topic auth.device.v2, through a table' }, used_by: [], state: 'not_asked' }),
        ],
        missing: [{ name: 'ledger-v1', used_by: [use('Supply Chain', 'ledger', { state: 'not_registered' })] }],
      }),
    }));
    await page.goto('/admin');
    await page.getByTestId('admin-tab-sources').click();
    await page.getByTestId('admin-source-failed-payments').getByRole('button').click();
    await page.mouse.move(0, 0);
    await page.waitForTimeout(300);
    await page.getByTestId('admin-sources').screenshot({ path: screenshotPath('sources-admin') });
    await context.close();
  });

  test('permissions-admin-groups', async ({ browser }) => {
    // Fresh context: needs is_superuser, which setupPage does not inject.
    const context = await browser.newContext({
      viewport: { width: 1440, height: 900 },
    });
    const page = await context.newPage();

    await page.addInitScript(() => {
      (window as any).__GRAPH_LAGOON_CONFIG__ = {
        dev_mode: true,
        database_enabled: false,
        is_superuser: true,
      };
      (window as any).__SCREENSHOT_MODE__ = true;
      localStorage.setItem('userEmail', 'admin@graphlagoon.dev');
      document.addEventListener('DOMContentLoaded', () => {
        const style = document.createElement('style');
        style.textContent = '[data-testid="nav-dev"] { display: none !important; }';
        document.head.appendChild(style);
      });
    });

    await setupAPIMocks(page);
    await seedAdmin(page);
    await page.goto('/admin');
    await page.getByTestId('admin-tab-groups').click();
    await expect(page.getByTestId('admin-groups-list')).toBeVisible();
    await page.waitForTimeout(300);

    await page.screenshot({
      path: screenshotPath('permissions-admin-groups'),
      fullPage: false,
    });

    await context.close();
  });
});
