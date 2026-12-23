/**
 * Agents and people on one case: the summary where nothing is picked, a question answered
 * from it, an item that went out of date, and a case nobody shares looking as it always did.
 */
import { test, expect } from '../fixtures/test-fixtures';
import { seedInvestigations } from '../helpers/api-mocks';

const now = new Date().toISOString();
const CASE = {
  id: 'inv-t', title: 'Pass-through account 4471-0', description: null, status: 'analysis', case_type: 'general', fields: {}, tags: [],
  owner_email: 'e2e@test.com', settings: {}, state: {}, shared_with: [], decisions: [], has_write_access: true, can_manage: true,
  created_at: now, updated_at: now, deadline: null,
};
const by = (agent_name: string) => ({ author_kind: 'agent', author_email: 'e2e@test.com', agent_name });
const doc = (id: string, title: string, version: number, based_on: object[] = [], more: object = {}) => ({
  id, kind: 'document', subkind: 'markdown', title, tags: [], status: 'confirmed', provenance: {}, position: 0, accessible: true, pinned: [], created_at: now,
  ...by('extractor'), current_version: version, _text: `# ${title}`,
  latest: { version, sha256: 'a'.repeat(64), size_bytes: 9, content_type: 'text/markdown', has_text: true, created_by: 'e2e@test.com', ...by('extractor'), based_on }, ...more,
});
const SOURCE = [{ item_id: 'trace', title: 'Money trace', version: 1, current_version: 2 }];
const ITEMS = [doc('trace', 'Money trace', 2), doc('report', 'Suspicion report', 1, [{ item_id: 'trace', version: 1 }], { outdated_sources: SOURCE })];
const QUESTION = { id: 'q1', text: 'Can the bank confirm the refund?', at: now, status: 'confirmed', relayed: false, to_kind: 'human', to: 'e2e@test.com', ...by('extractor') };
const TEAM = () => ({
  'inv-t': {
    threads: [{ id: 'q1', target: 'trace', state: 'open', waiting_for: { kind: 'human', who: 'e2e@test.com', since: now, answered: false }, messages: [QUESTION], last_at: now }],
    collaboration: {
      needs_you: [
        { type: 'question', id: 'q1', thread_id: 'q1', text: QUESTION.text, from: 'agent extractor', at: now },
        { type: 'outdated', id: 'report', item_id: 'report', text: 'Suspicion report', at: now, sources: SOURCE },
      ],
      agents: [{ name: 'extractor', for: 'e2e@test.com', versions: 3, last_at: now, working: null }],
      changes: [],
    },
    history: { report: { based_on: SOURCE, outdated_sources: SOURCE, used_by: [], positions: [], open_questions: [], entries: [{ type: 'version', at: now, version: 1, ...by('extractor'), based_on: SOURCE }] } },
  },
});

test('the summary says what needs you; answering a question from it takes it off the list', async ({ authenticatedPage: page }) => {
  await seedInvestigations(page, [structuredClone(CASE)], { 'inv-t': structuredClone(ITEMS) }, [], {}, TEAM());
  await page.goto('/investigations/inv-t');
  await expect(page.getByTestId('team-needs')).toContainText('Can the bank confirm the refund?');
  await page.getByTestId('need-question').getByTestId('need-open').click();
  const thread = page.getByTestId('thread-q1');
  await expect(thread).toContainText('Question for you');
  await thread.getByTestId('thread-reply').fill('Yes, by phone');
  await thread.getByTestId('thread-send').click();
  await expect(thread).toContainText('Waiting for extractor');
  await expect(page.getByTestId('need-question')).toHaveCount(0);
  // It is a page of its own: Back returns to the case, the header opens the list, a link opens one.
  await expect(page).toHaveURL(/mode=discussions&thread=q1/);
  await page.goBack();
  await expect(page.getByTestId('discussions')).toHaveCount(0);
  await page.getByTestId('discussions-link').click();
  await page.getByTestId('discussion-new').click();
  await page.getByTestId('discussion-new-title').fill('Do we need a newer register?');
  await page.getByTestId('discussion-new-send').click();
  await expect(page.getByTestId('discussion-title')).toHaveText('Do we need a newer register?');
  await page.reload();
  await page.goto('/investigations/inv-t?mode=discussions&thread=q1');
  await expect(page.getByTestId('thread-q1')).toBeVisible();
});

test('an outdated item says why, the origin shows it, and a comment stays in its history', async ({ authenticatedPage: page }) => {
  await seedInvestigations(page, [structuredClone(CASE)], { 'inv-t': structuredClone(ITEMS) }, [], {}, TEAM());
  await page.goto('/investigations/inv-t');
  await page.getByTestId('need-outdated').getByTestId('need-open').click();
  await expect(page.getByTestId('item-outdated')).toContainText('Money trace v1');
  await page.getByTestId('item-comment').fill('The total is wrong');
  await page.getByTestId('item-disagree').click();
  await expect(page.getByTestId('history-thread')).toContainText('The total is wrong');
  await page.getByTestId('item-see-origin').click();
  await expect(page.getByTestId('origin-report')).toContainText('Out of date');
  await page.getByTestId('origin-trace').click();
  await expect(page.getByTestId('inspector-item-title')).toHaveText('Money trace');
  await page.getByTestId('origin-close').click();
  await page.getByTestId('inspector-back').click();
  await expect(page.getByTestId('team-needs')).toBeVisible();
});

test('a case nobody else works on shows none of it', async ({ authenticatedPage: page }) => {
  await seedInvestigations(page, [structuredClone(CASE)], {});
  await page.goto('/investigations/inv-t');
  await expect(page.getByTestId('timeline-tab-tasks')).toBeVisible();
  await expect(page.getByTestId('team-summary')).toHaveCount(0);
  await expect(page.getByTestId('discussions-link')).toHaveCount(0);
});
