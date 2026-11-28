/**
 * Registering an instrument — through the administrator's own browser session.
 *
 * The specs that touch the bench sign in as the analyst inside the test; this one reuses
 * the administrator's saved session instead, because the register is a different office and
 * signing in from scratch would hide the fact that the screen is reachable only with
 * ``users.manage`` / ``instruments.create``. (Until 2.5.0 the reuse was forced by the
 * code the account had to present; that second factor is gone, and the reuse is still the
 * honest arrangement.)
 */

import { expect, test } from "@playwright/test";

import { storageStatePath } from "./lib/state";

test.describe("instrument registration", () => {
  test.use({ storageState: storageStatePath("admin") });

  test("the administrator registers a unit, numbered from the register", async ({
    page,
  }) => {
    await page.goto("/lab/units");

    const add = page
      .getByRole("button", { name: /إضافة جهاز HPLC|Add HPLC unit/ })
      .first();
    await expect(add).toBeVisible({ timeout: 20_000 });
    await add.click();

    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();

    // The number the unit will carry is shown before it is saved — read it rather than
    // assuming it. This bench is shared by the whole suite: a spec that added a unit
    // earlier in the run means the next number here is not necessarily 2, and a hard-coded
    // expectation makes the file pass or fail depending on the order the runner picked.
    const shown = dialog.getByText(/^الرقم الذي ستحملها? الوحدة$/).locator("xpath=following-sibling::span[1]");
    const number = (await shown.innerText()).trim();
    expect(number).toMatch(/^\d+$/);

    // the Arabic and English names are pre-filled with that number; the model and the
    // serial number are the two the seeder demands
    await dialog.locator("input").nth(4).fill("LC-2050C");
    await dialog.locator("input").nth(5).fill("E2E-UNIT-SERIAL-2");
    await dialog.getByRole("button", { name: /حفظ|Save/ }).click();

    // the new tile appears with its own circled number
    await expect(page.getByText(`HPLC (${number})`).first()).toBeVisible({
      timeout: 30_000,
    });
  });
});
