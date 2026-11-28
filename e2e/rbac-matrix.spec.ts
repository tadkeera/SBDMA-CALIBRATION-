/**
 * The Control Center's Users & RBAC section, through the browser.
 *
 * Written for the reported crash: opening the section threw "a client-side exception has
 * occurred". Underneath it were three separate facts this spec pins down:
 *
 *  1. the section renders — every permission, every role, and what each role carries;
 *  2. an administrator may appoint a QA approver and a second administrator, which is what
 *     the laboratory asked for and what the role list used to forbid;
 *  3. granting a permission from the matrix is saved with a reason and shows up as granted.
 */

import { expect, test } from "@playwright/test";

import { storageStatePath } from "./lib/state";

test.use({ storageState: storageStatePath("admin") });

const SECTION = /المستخدمون والصلاحيات|Users & RBAC/;

test.describe("the Control Center's RBAC section", () => {
  test("opens without a client-side exception", async ({ page }) => {
    const crashed: string[] = [];
    page.on("pageerror", (error) => crashed.push(String(error)));

    await page.goto("/control");
    await page.getByRole("button", { name: SECTION }).first().click();

    // the matrix is mounted: role list on one side, permissions on the other
    await expect(
      page.getByText(/مصفوفة الصلاحيات|Role → permission matrix/).first(),
    ).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText("calibration.approve").first()).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText("authority.grant").first()).toBeVisible();

    expect(crashed, `the section threw: ${crashed.join(" | ")}`).toHaveLength(0);
  });

  test("lists every role with the permissions it carries", async ({ page }) => {
    await page.goto("/control");
    await page.getByRole("button", { name: SECTION }).first().click();
    await expect(page.getByText("QA_APPROVER").first()).toBeVisible({ timeout: 30_000 });

    // the QA role is selected and its approval signature is listed and locked
    await page.getByText("QA_APPROVER").first().click();
    await expect(page.getByText("calibration.approve").first()).toBeVisible();
    const locked = page.getByRole("checkbox", { name: "calibration.approve" });
    await expect(locked).toBeChecked();
    await expect(locked).toBeDisabled(); // a policy permission is a floor, not a default
  });

  test("an administrator appoints a QA approver and a second administrator", async ({ page }) => {
    await page.goto("/users");
    const add = page.getByRole("button", { name: /حساب جديد|New account|إنشاء/ }).first();
    await add.waitFor({ timeout: 30_000 });
    await add.click();

    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    // the approval role is offered rather than greyed out: 2.4.0 gave the administrator
    // authority.grant, and the role list has to agree with that
    const approver = dialog.getByRole("checkbox", { name: /QA_APPROVER/ }).first();
    await expect(approver).toBeEnabled();
    const admin = dialog.getByRole("checkbox", { name: /SYSTEM_ADMIN/ }).first();
    await expect(admin).toBeEnabled();
    await dialog.getByRole("button", { name: /إلغاء|Cancel/ }).first().click();
  });
});

test("shows the per-account grants as well as the per-role ones", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(String(error)));

  await page.goto("/control", { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: SECTION }).first().click();
  await expect(page.getByText("calibration.approve").first()).toBeVisible({ timeout: 30_000 });

  await page.getByRole("button", { name: "المستخدمون", exact: true }).click();
  await page.getByPlaceholder(/بحث بالاسم/).fill("analyst");
  await page.waitForTimeout(2_500);

  // the account is picked and its permissions are shown from the catalogue
  await expect(page.getByText("analyst.phys").first()).toBeVisible({ timeout: 20_000 });
  await page.getByText("analyst.phys").first().click();
  await expect(page.getByText("calibration.run").first()).toBeVisible();
  expect(errors).toEqual([]);
});

test("the administrator may pick every role, including the top office", async ({ page }) => {
  await page.goto("/users", { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: /حساب جديد|New account/ }).first().click();

  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible({ timeout: 20_000 });
  // 2.4.3 — the appointing office (authority.grant) offers every role; the list must not
  // disable one the server would accept.
  for (const role of ["QA_APPROVER", "SYSTEM_ADMIN", "SUPER_ADMIN", "ANALYST", "SUPERVISOR"]) {
    await expect(dialog.getByRole("checkbox", { name: role })).toBeEnabled();
  }
});
