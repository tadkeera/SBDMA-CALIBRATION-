/**
 * Pre-flight for the whole suite.
 *
 * 1. Refuse to start unless the API is up and reports a live database — a browser
 *    run against a dead backend produces forty confusing timeouts instead of one
 *    honest failure.
 * 2. Record the run ids that already exist, so the lifecycle spec can identify the
 *    calibration *it* created instead of trusting queue order.
 * 3. Sign each account in *through the login form* — password only, since release 2.5.0
 *    removed the second factor — and save the resulting cookie jar as a Playwright
 *    storage state, so the specs that need that office start from a real UI session.
 */

import { chromium } from '@playwright/test';

import { ACCOUNTS, UI_ACCOUNTS } from './lib/accounts';
import { health, listRuns, login, newApiSession } from './lib/api';
import { signInAs } from './lib/browser';
import { storageStatePath, writeState, type SuiteState } from './lib/state';

export default async function globalSetup(): Promise<void> {
  const apiOrigin = process.env.E2E_API_ORIGIN ?? 'http://127.0.0.1:8000';
  const baseURL = process.env.E2E_BASE_URL ?? 'http://127.0.0.1:3000';

  // ---- 1. the API must be alive and connected to a database ------------------
  const probe = await newApiSession();
  try {
    const report = await health(probe);
    if (report.status !== 'ok') {
      throw new Error(`API health is "${report.status}", expected "ok" (${JSON.stringify(report)})`);
    }
  } finally {
    await probe.dispose();
  }

  // ---- 2. baseline runs ------------------------------------------------------
  const analyst = await newApiSession();
  let baselineRunIds: string[] = [];
  try {
    await login(analyst, ACCOUNTS.analyst.username, ACCOUNTS.analyst.password);
    baselineRunIds = (await listRuns(analyst, 100)).map((run) => run.id);
  } catch (error) {
    throw new Error(
      'the analyst account could not sign in — run `npm run e2e:prepare` first. ' +
        `Underlying error: ${(error as Error).message}`,
    );
  } finally {
    await analyst.dispose();
  }

  const state: SuiteState = {
    createdAt: new Date().toISOString(),
    apiOrigin,
    baseURL,
    baselineRunIds,
  };
  writeState(state);

  const browser = await chromium.launch();
  try {
    for (const key of UI_ACCOUNTS) {
      const account = ACCOUNTS[key];
      const context = await browser.newContext({
        baseURL,
        viewport: { width: 1500, height: 1000 },
        locale: 'ar-YE',
      });
      try {
        const page = await context.newPage();
        await signInAs(page, key);
        await context.storageState({ path: storageStatePath(key) });
        console.log(`  ${account.username}: signed in through the UI, session saved`);
      } finally {
        await context.close();
      }
    }
  } finally {
    await browser.close();
  }

  writeState(state);
  console.log(
    `global setup: ${baselineRunIds.length} existing run(s), ` +
      `${UI_ACCOUNTS.length} session(s) saved`,
  );
}
