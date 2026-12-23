/**
 * A context's page: created from two tables after seeing its graph, given a source found by
 * what it answers and tried on the spot, and checked the way an agent would search it.
 */
import { test, expect } from '../fixtures/test-fixtures';
import { MOCK_CONTEXT } from '../fixtures/mock-data';
import { seedCatalog, seedContexts } from '../helpers/api-mocks';
import type { Page } from '@playwright/test';

const DECLINES = {
  name: 'declines', label: 'Card declines', description: 'The last failed card payments of one party, with the reason.', targets: ['node'], about: 'party',
  origin: { kind: 'topic', label: 'topic card.declines.v1, through a table', max_age_minutes: 60 }, columns: ['at', 'reason'],
  params: [
    { name: 'party', type: 'str', required: true, default: null, description: 'Id of the party', choices: null, min: null, max: null },
    { name: 'days', type: 'int', required: false, default: 30, description: 'How many days back', choices: null, min: 1, max: 90 },
  ],
};
const configure = (page: Page, config: object) =>
  page.addInitScript((c) => Object.assign((window as any).__GRAPH_LAGOON_CONFIG__ ??= {}, c), config);
const json = (body: unknown) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });

test('from two tables to a source an agent can find', async ({ authenticatedPage: page }) => {
  await configure(page, { table_providers: [DECLINES], agents_enabled: true });
  const context = { ...MOCK_CONTEXT, id: 'ctx-new', title: 'Payments', description: '', enrichment_tables: [] as any[] };
  await seedContexts(page, [context]);
  await page.route('**/graphlagoon/api/graph-contexts', (route) =>
    route.fulfill(route.request().method() === 'POST' ? json({ ...context, ...route.request().postDataJSON() }) : json([context])));
  await page.route('**/graphlagoon/api/graph-contexts/ctx-new', (route) => {
    if (route.request().method() === 'PUT') Object.assign(context, route.request().postDataJSON());
    route.fulfill(json(context));
  });

  await page.goto('/contexts');
  await page.getByTestId('create-context-btn').click();
  await page.getByTestId('assign-edge-test_db.edges').click();
  await page.getByTestId('assign-node-test_db.nodes').click();
  await expect(page.getByTestId('preview-edges')).toContainText('Acme Corp');
  await page.getByTestId('context-name').fill('Payments');
  await page.getByTestId('create-context-submit').click();
  await page.waitForURL('**/contexts/ctx-new');
  await expect(page.getByTestId('context-attention')).toContainText('no description');

  await page.getByTestId('context-tab-sources').click();
  await page.getByTestId('source-add').click();
  await page.getByTestId('source-question').fill('failed payments');
  await page.getByTestId('source-pick-declines').click();
  await page.route('**/graphlagoon/api/graph-contexts/ctx-new/sources/try', (route) =>
    route.fulfill(json({ status: 'succeeded', problems: {}, columns: ['at', 'reason'], rows: [['22 Dec', 'insufficient funds']], truncated: false, error: null, duration_ms: 40, data_until: new Date(Date.now() - 3 * 3600_000).toISOString() })));
  await page.getByTestId('source-try-pick').click();
  await expect(page.getByTestId('source-try-id')).toHaveValue('n1');
  await page.getByTestId('source-try-ask').click();
  await expect(page.getByTestId('source-try-result')).toContainText('insufficient funds');
  await seedCatalog(page, { ...context, enrichment_tables: [{ name: 'card_declines', label: 'Card declines', table_provider: {} }] },
    { card_declines: { state: 'late', data_until: new Date(Date.now() - 3 * 3600_000).toISOString(), description: DECLINES.description, origin: DECLINES.origin } });
  await page.getByTestId('source-save').click();
  await expect(page.getByTestId('source-card_declines')).toContainText('Data is late');
  expect(context.enrichment_tables[0]).toMatchObject({ name: 'card_declines', table_provider: { name: 'declines', runtime_params: ['party', 'days'] } });

  await page.getByTestId('context-tab-agents').click();
  await page.route('**/graphlagoon/api/graph-contexts/search?**', (route) =>
    route.fulfill(json({ total: 1, partial: false, contexts: [{ id: 'ctx-new', title: 'Payments', matched_sources: [{ name: 'card_declines', label: 'Card declines', answers: DECLINES.description, returns: ['at', 'reason'], origin: 'topic', ask_with: { tool: 'query_source', args: { name: 'card_declines' } } }] }] })));
  await page.getByTestId('agents-search').fill('failed card payments');
  await page.keyboard.press('Enter');
  await expect(page.getByTestId('agents-answer')).toContainText('query_source');
});

test('a reader sees how the context is, with nothing to change', async ({ authenticatedPage: page }) => {
  const context = { ...MOCK_CONTEXT, owner_email: 'other@test.com', has_write_access: false, enrichment_tables: [{ name: 'ledger', label: 'Ledger', table_provider: { name: 'ledger' } }] };
  await seedContexts(page, [context]);
  await seedCatalog(page, context, { ledger: { state: 'last_failed', last_failure_at: new Date().toISOString(), last_failure: 'TABLE_PROVIDER_TIMEOUT' } });
  await page.goto('/contexts');
  await expect(page.getByTestId('context-card-description')).toHaveText('Sample graph for the E2E suite');
  await page.getByTestId('context-link').click();
  await expect(page.getByTestId('context-attention')).toContainText('Ledger: last question failed');
  await page.getByTestId('context-attention').getByRole('button', { name: /^Open: Ledger: last/ }).click();
  await expect(page.getByTestId('source-try')).toBeVisible();
  for (const id of ['source-add', 'source-edit-ledger', 'source-remove-ledger', 'table-allow']) await expect(page.getByTestId(id)).toHaveCount(0);
  await page.getByTestId('context-tab-settings').click();
  for (const id of ['edit-graph', 'edit-cases', 'edit-look']) await expect(page.getByTestId(id)).toHaveCount(0);
});

test('a context that is not there says so', async ({ authenticatedPage: page }) => {
  await page.route('**/graphlagoon/api/graph-contexts/gone', (route) =>
    route.fulfill({ status: 404, contentType: 'application/json', body: JSON.stringify({ detail: { error: { code: 'GRAPH_CONTEXT_NOT_FOUND', message: "Graph context 'gone' not found" } } }) }));
  await page.goto('/contexts/gone');
  await expect(page.getByTestId('context-error')).toContainText('not found');
});
