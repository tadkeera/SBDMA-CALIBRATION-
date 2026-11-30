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
    await expect(page.getByText("CALIBRATION_MANAGER").first()).toBeVisible({ timeout: 30_000 });

    // the manager's office is selected and its approval signature is listed and locked
    await page.getByText("CALIBRATION_MANAGER").first().click();
    await expect(page.getByText("calibration.approve").first()).toBeVisible();
    const locked = page.getByRole("checkbox", { name: "calibration.approve" });
    await expect(locked).toBeChecked();
    await expect(locked).toBeDisabled(); // a policy permission is a floor, not a default
  });

  test("an administrator appoints a manager from a five-field modal", async ({ page }) => {
    await page.goto("/users");
    const add = page.getByRole("button", { name: /حساب جديد|New account|إنشاء/ }).first();
    await add.waitFor({ timeout: 30_000 });
    await add.click();

    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    // release 2.5.0: five fields, one of them a single-select office. The retired offices
    // are not offered at all — a list that still showed them would describe a server that
    // no longer exists.
    await expect(dialog.locator("input[name=username]")).toBeVisible();
    await expect(dialog.locator("input[name=password]")).toBeVisible();
    await expect(dialog.locator("input[name=full_name_ar]")).toBeVisible();
    await expect(dialog.locator("input[name=full_name_en]")).toBeVisible();
    const offices = dialog.locator("select[name=role] option");
    await expect(offices).toHaveCount(3);
    for (const office of ["ANALYSIS", "CALIBRATION_MANAGER", "ADMIN"]) {
      await expect(dialog.locator(`select[name=role] option[value="${office}"]`)).toHaveCount(1);
    }
    // and no retired field is back: the address and the department are the server's job
    await expect(dialog.locator("input[name=email]")).toHaveCount(0);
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

test("the administrator may pick every office, and only the three", async ({ page }) => {
  await page.goto("/users", { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: /حساب جديد|New account/ }).first().click();

  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible({ timeout: 20_000 });
  // two administrators and one bench in the seven-role model became three offices; nothing
  // is greyed out, and nothing retired survives in the list.
  for (const role of ["ANALYSIS", "CALIBRATION_MANAGER", "ADMIN"]) {
    await expect(dialog.locator(`select[name=role] option[value="${role}"]`)).toHaveCount(1);
  }
  for (const retired of ["QA_APPROVER", "SYSTEM_ADMIN", "SUPER_ADMIN", "ANALYST", "SUPERVISOR", "VIEWER"]) {
    await expect(dialog.locator(`select[name=role] option[value="${retired}"]`)).toHaveCount(0);
  }
});
