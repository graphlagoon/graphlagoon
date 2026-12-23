import { test, expect, superuserTest } from '../fixtures/test-fixtures';
import { MOCK_CONTEXT } from '../fixtures/mock-data';
import { seedAdmin, seedContexts } from '../helpers/api-mocks';
import { openUserMenu } from '../helpers/user-menu';

test.describe('Navigation', () => {
  test('browser back/forward works', async ({ authenticatedPage: page }) => {
    await page.goto('/contexts');
    await expect(page).toHaveURL(/\/contexts/);

    // Navigate to Explorations
    await page.getByTestId('nav-explorations').click();
    await page.waitForURL('**/explorations');

    // Go back
    await page.goBack();
    await expect(page).toHaveURL(/\/contexts/);

    // Go forward
    await page.goForward();
    await expect(page).toHaveURL(/\/explorations/);
  });

  test('direct URL access works for /explorations', async ({ authenticatedPage: page }) => {
    await page.goto('/explorations');
    await expect(page.getByRole('heading', { level: 1, name: 'Explorations' })).toBeVisible();
  });

  test('Admin link is hidden for regular users and /admin redirects', async ({ authenticatedPage: page }) => {
    await page.goto('/contexts');
    await expect(page.getByTestId('nav-contexts')).toBeVisible();
    await openUserMenu(page);
    await expect(page.getByTestId('nav-admin')).toHaveCount(0);
    await page.goto('/admin');
    await page.waitForURL('**/contexts');
    await expect(page.getByTestId('admin-view')).toHaveCount(0);
  });
});

superuserTest.describe('Navigation (superuser)', () => {
  superuserTest('Admin link is visible and opens the admin area', async ({ superuserPage: page }) => {
    await seedAdmin(page);
    await page.goto('/contexts');
    await openUserMenu(page);
    await page.getByTestId('nav-admin').click();
    await page.waitForURL('**/admin');
    await expect(page.getByRole('heading', { level: 1, name: 'Admin' })).toBeVisible();
  });
});

test.describe('Escape closes modals', () => {
  // Not one of the app's 30 modal overlays handled Escape; a single
  // document-level listener now closes the top-most one.
  test('the settings of a context close on Escape', async ({ authenticatedPage: page }) => {
    await seedContexts(page, [MOCK_CONTEXT]);
    await page.goto(`/contexts/${MOCK_CONTEXT.id}`);
    await page.getByTestId('edit-about').click();
    await expect(page.getByTestId('context-settings-modal')).toBeVisible();

    await page.keyboard.press('Escape');
    await expect(page.getByTestId('context-settings-modal')).toHaveCount(0);
  });

  test('opening a modal moves focus into it and closing gives it back', async ({ authenticatedPage: page }) => {
    await seedContexts(page, [MOCK_CONTEXT]);
    await page.goto(`/contexts/${MOCK_CONTEXT.id}`);
    const trigger = page.getByTestId('edit-about');
    await trigger.focus();

    await trigger.click();
    await expect(page.getByTestId('context-settings-modal')).toBeVisible();
    // Focus lands inside the dialog — it used to stay on the button behind it,
    // so Tab walked the page underneath.
    // (On the next frame, once the dialog has drawn its fields.)
    await expect.poll(() => page.evaluate(() => !!document.activeElement?.closest('.modal-overlay'))).toBe(true);

    await page.keyboard.press('Escape');
    await expect(page.getByTestId('context-settings-modal')).toHaveCount(0);
    await expect(trigger).toBeFocused();
  });

  test('the About modal closes on Escape', async ({ authenticatedPage: page }) => {
    await page.goto('/contexts');
    await page.getByTitle('About Graph Lagoon Studio').click();
    await expect(page.getByRole('heading', { name: 'About Graph Lagoon Studio' })).toBeVisible();

    await page.keyboard.press('Escape');
    await expect(page.getByRole('heading', { name: 'About Graph Lagoon Studio' })).toHaveCount(0);
  });
});
