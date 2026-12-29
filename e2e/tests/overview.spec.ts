import { expect, signIn, test } from "./helpers";

interface Arrivals {
  completed_trips: number;
  failed: number;
  judged_trips: number;
  failure_rate: number;
}

test("the dashboard shows the API's figures and its definition of the rate", async ({ page }) => {
  const answer = page.waitForResponse((response) => response.url().includes("/analytics/overview") && response.ok());
  await signIn(page, "manager", "/overview");
  const { arrivals, failure_rate_definition: definition } = (await (await answer).json()) as { arrivals: Arrivals; failure_rate_definition: string };

  expect(arrivals.failed).toBeGreaterThan(0);
  await expect(page.getByText(`${(arrivals.failure_rate * 100).toFixed(1)}%`, { exact: true }).first()).toBeVisible();
  await expect(page.getByText(`${arrivals.failed} failed of ${arrivals.judged_trips} judged trips`)).toBeVisible();
  await expect(page.getByText(definition)).toBeVisible();
  await expect(page.getByRole("table", { name: /software version/ }).getByRole("row")).toHaveCount(5); // header + 4 builds
});

test("without matching trips the rate is not shown as zero", async ({ page }) => {
  await signIn(page, "manager", "/overview?simulated=false");
  await expect(page.getByText("No data", { exact: true })).toBeVisible();
  await expect(page.getByText("No completed trips in this period")).toBeVisible();
});

test("pages fit a phone without sideways scrolling", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await signIn(page, "manager", "/overview");
  for (const path of ["/overview", "/incidents", "/map", "/trips", "/regression"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByText(/^(Loading|Starting)/)).toHaveCount(0);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, path).toBeLessThanOrEqual(0);
  }
});
