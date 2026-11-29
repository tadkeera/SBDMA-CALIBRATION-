/**
 * UI helpers shared by the specs.
 *
 * Every selector here is a *user-visible* thing (role + bilingual label, or the
 * `data-field` attributes the lab panel exposes for exactly this purpose). Nothing
 * reaches into React internals, so a refactor that keeps the screen honest keeps
 * the suite green.
 */

import { expect, type Browser, type Page } from '@playwright/test';

import { ACCOUNTS, type AccountKey } from './accounts';
import { storageStatePath } from './state';

/**
 * Console noise that is a legitimate part of the app's behaviour: the 401 an
 * anonymous visitor gets while discovering there is no session, the 403 a role gets
 * for a control it may not use, and a missing favicon.
 */
export const TOLERATED_CONSOLE = [
  /\b401\b/,
  /\b403\b/,
  /favicon/i,
  /Failed to load resource: the server responded with a status of 4\d\d/,
];

/** Launch a page in a saved session, failing the callback on browser-side errors. */
export async function withSignedInPage<T>(
  browser: Browser,
  baseURL: string | undefined,
  key: AccountKey,
  body: (page: Page) => Promise<T>,
): Promise<T> {
  const context = await browser.newContext({
    baseURL,
    storageState: storageStatePath(key),
    viewport: { width: 1500, height: 1000 },
    locale: 'ar-YE',
    acceptDownloads: true,
  });
  const errors: string[] = [];
  try {
    const page = await context.newPage();
    page.on('console', (message) => {
      if (message.type() !== 'error') return;
      const text = message.text();
      if (TOLERATED_CONSOLE.some((pattern) => pattern.test(text))) return;
      errors.push(text);
    });
    page.on('pageerror', (error) => errors.push(String(error)));
    const result = await body(page);
    expect(errors, `browser console errors in the ${key} session`).toEqual([]);
    return result;
  } finally {
    await context.close();
  }
}

/** The app renders Arabic by default and English when the user switches. */
export function bilingual(ar: string, en: string): RegExp {
  const escape = (value: string) => value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return new RegExp(`${escape(ar)}|${escape(en)}`);
}

/**
 * Sign in through the login form, exactly as a person does.
 *
 * One field and one button: release 2.5.0 removed the second factor, so there is no code
 * field to wait for and no enrolment screen to fall into. What the suite still guards is
 * the *other* gate — a new account must replace its password before anything else — and a
 * spec that lands on `/set-password` should fail loudly rather than hang.
 */
export async function signInAs(page: Page, key: AccountKey): Promise<void> {
  const account = ACCOUNTS[key];
  await page.goto('/login');
  await page.waitForSelector('#username');
  await page.fill('#username', account.username);
  await page.fill('#password', account.password);
  await page.getByRole('button', { name: bilingual('دخول', 'Sign in') }).click();

  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 30_000 });

  if (new URL(page.url()).pathname.startsWith('/set-password')) {
    throw new Error(
      `${account.username} is still behind the forced password change — the E2E database ` +
        'was not prepared. Run `npm run e2e:prepare`.',
    );
  }
  await expect(page).not.toHaveURL(/\/login/);
}

/** Sign out through the identity menu (the only place the action exists). */
export async function signOut(page: Page): Promise<void> {
  await page.locator('button[aria-haspopup="menu"]').first().click();
  await page.getByRole('menuitem', { name: bilingual('تسجيل الخروج', 'Sign out') }).click();
  await expect(page).toHaveURL(/\/login/, { timeout: 30_000 });
}

/**
 * Navigate and wait until the page has stopped talking to the API.
 *
 * The panel fetches limits, instruments and history on mount; asserting on text
 * before those land is how a suite becomes flaky.
 */
export async function open(page: Page, path: string): Promise<void> {
  await page.goto(path, { waitUntil: 'domcontentloaded' });
  await settle(page);
}

/** Wait for the in-flight `/api/v1/*` chatter to go quiet (max ~12 s). */
export async function settle(page: Page, quietRounds = 6): Promise<void> {
  let quiet = 0;
  for (let attempt = 0; attempt < 40 && quiet < quietRounds; attempt += 1) {
    const seen = await page
      .waitForResponse((response) => response.url().includes('/api/v1/'), { timeout: 400 })
      .then(() => true)
      .catch(() => false);
    quiet = seen ? 0 : quiet + 1;
  }
}

export interface FieldValue {
  [key: string]: number | string | Array<number | string>;
}

/**
 * Type the reference dataset into the lab panel.
 *
 * T13 tests sit behind one tab each; the panel re-mounts its inputs per tab, so the
 * tab is clicked before its fields are filled.
 */
export async function fillLabForm(page: Page, inputs: Record<string, FieldValue>): Promise<void> {
  for (const [code, values] of Object.entries(inputs)) {
    // The tab strip belongs to the retired single-page workbench. The per-test route
    // (`/lab/[unitId]/[testCode]`) already *is* one test, so there is no tab to click —
    // and clicking a nonexistent one is what made this helper specific to one page.
    const tab = page.locator(`button:has-text("${code}")`).first();
    if ((await tab.count()) > 0) await tab.click();
    for (const [key, value] of Object.entries(values)) {
      if (Array.isArray(value)) {
        for (const [index, item] of value.entries()) {
          const locator = page.locator(`[data-field="${code}.${key}.${index}"]`);
          if ((await locator.count()) > 0) await locator.first().fill(String(item));
        }
        continue;
      }
      const locator = page.locator(`[data-field="${code}.${key}"]`);
      if ((await locator.count()) === 0) continue;
      const tag = await locator
        .first()
        .evaluate((element) => element.tagName)
        .catch(() => 'INPUT');
      if (tag === 'SELECT') await locator.first().selectOption(String(value));
      else await locator.first().fill(String(value));
    }
  }
}

/** Open the newest item in a queue list (`/qa` shows one list of runs). */
export async function openNewestRun(page: Page, runCode?: string): Promise<void> {
  if (runCode) {
    const item = page.locator('li', { hasText: runCode }).locator('button').first();
    if ((await item.count()) > 0) {
      await item.click();
      return;
    }
  }
  await page.locator('li button').first().click();
}
