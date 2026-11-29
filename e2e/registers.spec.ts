/**
 * The registers a quality manager actually opens: deviations, due-date notices, the
 * instrument register, and the immutable audit trail — including the server-side
 * chain verification, which must still be intact after the approvals this suite
 * performed.
 *
 * The audit trail needs `audit.view`, which belongs to the calibration manager and the
 * not to an analyst; that test therefore runs in the QA session from global setup.
 */

import { bilingual, open, settle, signInAs, withSignedInPage } from './lib/browser';
import { expect, test } from './lib/fixtures';

test('deviations register renders with the OOS controls', async ({ page }) => {
  await signInAs(page, 'analyst');
  await open(page, '/deviations');
  await expect(
    page.getByText(bilingual('سجل الانحرافات خارج المواصفة (OOS)', 'Out-of-specification deviations')).first(),
  ).toBeVisible({ timeout: 30_000 });
  // An empty state and a populated table are both valid; a blank page is not.
  await expect(page.locator('body')).toContainText(/انحراف|deviation/i);
});

test('due-date notices and the scheduler status render', async ({ page }) => {
  await signInAs(page, 'analyst');
  await open(page, '/notifications');
  await expect(page.getByText(bilingual('إشعارات الانتهاء والمعايرة', 'Due-date notices')).first()).toBeVisible({
    timeout: 30_000,
  });
  // The delivery provider is stated honestly: no mail transport is configured in
  // this stack, so notices stay in-app rather than pretending to be sent.
  await expect(page.locator('body')).toContainText(/داخل التطبيق|in-app/i);
  await expect(page.locator('body')).toContainText(/لا توجد إشعارات|No notices|إشعار/);
});

test('the instrument register lists the seeded instruments', async ({ page }) => {
  await signInAs(page, 'analyst');
  await open(page, '/control');
  await expect(page.getByText(bilingual('سجل الأجهزة', 'Instrument register')).first()).toBeVisible({
    timeout: 30_000,
  });
  // The register is the authoritative list of agency instruments, each with its
  // calibration interval and due date.
  await expect(page.locator('body')).toContainText('SBDMA-CHEM-HPLC-001');
  await expect(page.locator('body')).toContainText(/LC-2050C/);
  await expect(page.locator('body')).toContainText(/\d{3}d/);
});

test('the audit trail lists chained records and verifies intact', async ({ browser, baseURL }) => {
  await withSignedInPage(browser, baseURL, 'qa', async (page) => {
    await open(page, '/audit');
    await expect(
      page.getByText(bilingual('سجل التدقيق غير القابل للتعديل', 'Immutable audit trail')).first(),
    ).toBeVisible({ timeout: 30_000 });

    await page.getByRole('button', { name: bilingual('التحقق من السلسلة', 'Verify chain') }).click();

    // The server recomputes every SHA-256 link from the stored rows; a single
    // mutated record surfaces here as a broken chain.
    await expect(page.getByText(bilingual('سلسلة التدقيق سليمة', 'Audit chain intact')).first()).toBeVisible({
      timeout: 60_000,
    });
    await settle(page);
  });
});

test('every page an analyst needs is reachable without a redirect to login', async ({ page }) => {
  await signInAs(page, 'analyst');
  for (const path of ['/', '/lab/units', '/qa', '/engineering', '/control', '/deviations', '/notifications']) {
    await open(page, path);
    await expect(page, `${path} bounced a signed-in analyst to /login`).not.toHaveURL(/\/login/);
    await expect(page.locator('body')).not.toBeEmpty();
  }
});

/**
 * Hotfix 2.5.2, defect 3 — the two paths that used to break.
 *
 * `/reference-manual` was linked from the test page and answered 404 (the manual existed
 * only as a `/control` tab behind `settings.manage`). Both are checked here because both
 * are link defects: a missing route, and a route that exists but refuses the person the
 * link is shown to. The deep manual behaviour (search, sections, PDF) lives in
 * `e2e/reference-manual.spec.ts`; this is the navigation contract.
 */
test('the reference manual opens from the test page for an analyst — no 404', async ({ page }) => {
  await signInAs(page, 'analyst');
  await open(page, '/lab/units');
  await page.locator('main a[href^="/lab/"][href*="-"]').first().click();
  await page.locator('a[href*="/T02"]').first().click();
  await expect(page).toHaveURL(/\/T02$/);

  const link = page.getByRole('link', { name: bilingual('الدليل المرجعي', 'Reference manual') });
  await expect(link).toBeVisible({ timeout: 30_000 });
  await link.click();

  await expect(page).toHaveURL(/\/reference-manual$/, { timeout: 30_000 });
  // A 404 in this app renders the not-found page; the manual itself must be what loaded.
  await expect(page.getByText(bilingual('الدليل المرجعي للاختبارات', 'Reference manual for the test methods'))).toBeVisible({
    timeout: 30_000,
  });
  await expect(page.locator('body')).not.toContainText(/This page could not be found|404/);
});

/**
 * Hotfix 2.5.2, defect 2 — the register offers only what the server accepts.
 *
 * Four retired codes were offered here and every submission with one was refused with a
 * 422. `tests/deviationCodes.test.ts` proves the lists match the model; this proves the
 * rendered register does not smuggle a fifth one in from somewhere else.
 */
test('the deviations register offers no retired enum code', async ({ page }) => {
  await signInAs(page, 'qa');
  await open(page, '/deviations');
  await settle(page);

  const body = await page.locator('main').innerText();
  for (const retired of ['Material failure', 'Reference standard', 'Retraining', 'Materials replaced']) {
    expect(body, `retired code still offered: ${retired}`).not.toContain(retired);
  }
  // the register itself rendered, not an empty shell
  await expect(page.getByText(bilingual('سجل الانحرافات', 'deviations')).first()).toBeVisible({
    timeout: 30_000,
  });
});
