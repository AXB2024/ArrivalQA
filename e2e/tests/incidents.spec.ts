import { email, expect, PASSWORD, signIn, test } from "./helpers";

test("two engineers: one works on an incident, the other's stale page is caught", async ({ browser, page }) => {
  await signIn(page, "nav.engineer", "/incidents?status=reported&category=incorrect_driveway");
  await page.getByRole("table").getByRole("link").first().click();
  await expect(page.getByRole("heading", { name: "Status history" })).toBeVisible();

  const otherContext = await browser.newContext();
  const other = await otherContext.newPage();
  await signIn(other, "qa.engineer", new URL(page.url()).pathname);
  await expect(other.getByLabel("Change status")).toBeVisible();

  await page.getByLabel("Assigned to").selectOption({ label: "Demo Navigation Engineer (you)" });
  await expect(page.locator("dd", { hasText: "Demo Navigation Engineer" })).toBeVisible();
  await page.getByLabel("Change status").selectOption({ label: "Under investigation" });
  await page.getByLabel("Note (optional)").fill("Checking the service door.");
  await page.getByRole("button", { name: "Save status" }).click();
  await expect(page.locator("li", { hasText: "Checking the service door." })).toContainText("You,");

  await other.getByLabel("Change status").selectOption({ label: "Under investigation" });
  await other.getByRole("button", { name: "Save status" }).click();
  await expect(other.getByText("Someone changed this incident while you had it open.")).toBeVisible();
  await expect(other.locator("li", { hasText: "Checking the service door." })).toContainText("Demo Navigation Engineer");
  await otherContext.close();
});

test("a trip is replayed, and an engine that is down is explained", async ({ page }) => {
  await signIn(page, "nav.engineer", "/trips?simulation_label=regression");
  await page.getByRole("table").getByRole("link").first().click();
  const replay = page.locator("section", { hasText: "Route replay" });
  const configuration = replay.getByLabel("Routing configuration");

  await expect(configuration.locator("option", { hasText: "2026.50.0" })).toBeAttached();
  await configuration.selectOption({ label: "sim-nav-fixture 2026.50.0 (simulated)" });
  await replay.getByRole("button", { name: "Recompute route" }).click();
  await expect(replay.getByRole("button", { name: "Hide" })).toBeVisible();
  await expect(page.getByLabel("Map legend")).toContainText("Recorded GPS track");
  await expect(page.getByLabel("Map legend")).toContainText("Recomputed route");

  await configuration.selectOption({ label: "valhalla-auto 1 (Valhalla)" });
  await replay.getByRole("button", { name: "Recompute route" }).click();
  await expect(replay.getByRole("alert")).toBeVisible(); // Valhalla doesn't run in these tests
});

test("an owner registers a car and reports; nothing is lost or sent twice", async ({ page }) => {
  await signIn(page, "owner", "/report");
  await page.getByLabel(/VIN/).fill("E2E-CAR-0001");
  await page.getByLabel("Software version").fill("2026.44.0");
  await page.getByRole("button", { name: "Add vehicle" }).click();

  await page.getByLabel("Describe it").fill("Ended at the loading dock.");
  await page.getByLabel("Destination", { exact: true }).selectOption({ label: "Chinese Hospital" });
  await page.getByLabel("What went wrong?").selectOption({ label: "Incorrect entrance" });
  await expect(page.getByRole("button", { name: "Send report" })).toBeDisabled();
  await expect(page.locator(".maplibregl-map").getByRole("img", { name: "Intended destination" })).toBeVisible();
  await page.waitForTimeout(1000); // the map's own animation
  await page.locator(".maplibregl-canvas").click({ position: { x: 200, y: 100 } });
  const send = page.getByRole("button", { name: "Send report" });

  // The token expires while the form is being filled in.
  const refused = { error: { code: "INVALID_TOKEN", message: "Invalid or expired token.", details: {}, request_id: null } };
  await page.route("**/api/v1/incidents", (route) => route.fulfill({ status: 401, json: refused }), { times: 1 });
  await send.click();
  const dialog = page.getByRole("dialog", { name: "Your session expired" });
  await expect(dialog.getByLabel("Email")).toHaveValue(email("owner"));
  await dialog.getByLabel("Password").fill(PASSWORD);
  await dialog.getByRole("button", { name: "Log in" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByLabel("Describe it")).toHaveValue("Ended at the loading dock.");

  // The report is stored, but the answer never arrives.
  await page.route("**/api/v1/incidents", async (route) => {
    await route.fetch();
    await route.abort();
  }, { times: 1 });
  await send.click();
  await expect(page.getByRole("alert")).toContainText("Can't reach the server.");
  await send.click();

  await expect(page.getByRole("heading", { name: "Verdict on this report" })).toBeVisible();
  await page.goto("/incidents");
  await expect(page.getByRole("table").getByRole("row")).toHaveCount(2); // header + one report
});
