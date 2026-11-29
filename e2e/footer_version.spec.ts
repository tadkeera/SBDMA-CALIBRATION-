import { expect, test } from '@playwright/test';

import { storageStatePath } from './lib/state';

test.use({ storageState: storageStatePath('admin') });

/**
 * The footer is what a user reads to know which release they are looking at.
 *
 * Its number used to be a literal in `src/core/constants.ts`. The 2.5.1 bump raised
 * `VERSION`, `package.json`, the API's `app_version` and both k8s manifests and missed that
 * literal, so the running system went on announcing 2.5.0 while the health endpoint said
 * 2.5.1 — the laboratory reported exactly that. The constant now comes from `VERSION`
 * through `next.config.js`, and this test reads the rendered text rather than the source:
 * it can only pass if the built bundle really carries the release.
 */
test('the footer announces the release VERSION names, not a stale literal', async ({ page }) => {
  await page.goto('/lab/units');
  const footer = page.locator('footer').first();
  await expect(footer).toBeVisible();
  // the shell renders its footer after the session resolves, so the assertion is retried
  await expect(footer).toContainText('2.5.1');
  await expect(footer).not.toContainText('2.5.0');
});
