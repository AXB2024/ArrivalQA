import { expect, signIn, test } from "./helpers";

test("comparing two builds shows exactly the designed regressions", async ({ page }) => {
  await signIn(page, "qa.engineer", "/regression");
  const baseline = page.getByLabel("Baseline");
  await expect(baseline.locator("option", { hasText: "2026.44.0" })).toBeAttached();
  await baseline.selectOption({ label: "sim-nav-fixture 2026.44.0" });
  await page.getByLabel("Candidate").selectOption({ label: "sim-nav-fixture 2026.48.2" });
  await page.getByRole("button", { name: "Run all active tests" }).click();

  await expect(page).toHaveURL(/\/regression\/runs\//);
  await page.getByLabel("Show", { exact: true }).selectOption({ label: "New failures" });
  const rows = page.getByRole("table").getByRole("row");
  await expect(rows).toHaveCount(9); // header + 8
  for (const row of (await rows.allInnerTexts()).slice(1)) expect(row).toMatch(/Kaiser|Van Ness/);

  await page.getByRole("button", { name: /^Compare routes/ }).first().click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("img", { name: "Baseline route and stop" })).toBeVisible();
  await expect(dialog.getByRole("img", { name: "Candidate route and stop" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
});

test("an incident becomes a regression test that can be retired", async ({ page }) => {
  // Saint Mary's fails in every build, so this doesn't change the comparison above.
  await signIn(page, "qa.engineer", "/incidents?source=auto_detected&category=incorrect_entrance");
  await page.getByRole("table").getByRole("link", { name: /Saint Mary/ }).last().click();
  await page.getByRole("button", { name: "Create regression test" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name").fill("AAA from the browser tests"); // first by name
  await dialog.getByRole("button", { name: "Create test" }).click();
  await page.getByRole("link", { name: "See regression tests" }).click();

  const row = page.getByRole("row", { name: /AAA from the browser tests/ });
  await row.getByRole("button", { name: "Retire" }).click();
  await expect(row).toContainText("Retired");
});
