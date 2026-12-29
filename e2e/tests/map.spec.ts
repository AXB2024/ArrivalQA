import { expect, mapReady, signIn, test } from "./helpers";

test("a cluster and its incidents can be inspected", async ({ page }) => {
  await signIn(page, "nav.engineer", "/map");
  await mapReady(page);
  await expect(page.getByText("The background map couldn't be loaded.")).toBeVisible(); // still usable

  await page.getByRole("button", { name: /^Chinese Hospital: \d+ incidents/ }).click();
  const cluster = page.locator("section", { hasText: "Selected cluster" });
  await expect(cluster).toContainText("Chinese Hospital");
  await expect(page).toHaveURL(/cluster=/);

  await cluster.locator("li button").first().click();
  const incident = page.locator("section", { hasText: "Selected incident" });
  await expect(incident).toContainText("Chinese Hospital");
  for (const place of ["Trip origin", "Intended destination", "Actual arrival"]) {
    await expect(page.locator(".maplibregl-map").getByRole("img", { name: place })).toBeAttached();
  }
  await incident.getByRole("link", { name: "Open incident" }).click();
  await expect(page.getByRole("heading", { name: "Verdict on the trip" })).toBeVisible();
});

interface Coordinate {
  lon: number;
  lat: number;
}

test("an incident's point on the map can be clicked", async ({ page }) => {
  await signIn(page, "nav.engineer", "/incidents");
  const token = await page.evaluate(() => sessionStorage.getItem("arrival-qa.token"));
  const get = async <T>(path: string) =>
    (await (await page.request.get(`/api/v1${path}`, { headers: { Authorization: `Bearer ${token}` } })).json()) as T;
  const { items: destinations } = await get<{ items: { id: string }[] }>("/destinations?q=Chinese Hospital");
  const { id } = destinations[0]!;
  const { arrival_points: points } = await get<{ arrival_points: { label: string; location: Coordinate }[] }>(`/destinations/${id}`);
  const { items: incidents } = await get<{ items: { actual_arrival: Coordinate }[] }>(`/incidents?destination_id=${id}`);

  await page.goto(`/map?destination=${id}`);
  await page.getByLabel("Show clusters").uncheck();
  const pixel = async (label: string) => {
    const box = (await page.locator(".maplibregl-map").getByRole("img", { name: label }).first().boundingBox())!;
    return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
  };
  await expect(page.locator(".maplibregl-map").getByRole("img", { name: points[0]!.label }).first()).toBeVisible();
  await page.waitForTimeout(1500); // the map's own animation

  // Two arrival points give the scale: at this zoom the map is a flat plane.
  const byLon = [...points].sort((p, q) => p.location.lon - q.location.lon);
  const [west, east] = [byLon[0]!, byLon.at(-1)!];
  const [w, e] = [await pixel(west.label), await pixel(east.label)];
  const perLon = (e.x - w.x) / (east.location.lon - west.location.lon);
  const perLat = -perLon / Math.cos((west.location.lat * Math.PI) / 180);
  const target = incidents[0]!.actual_arrival;
  await page.mouse.click(w.x + (target.lon - west.location.lon) * perLon, w.y + (target.lat - west.location.lat) * perLat);

  await expect(page.locator("section", { hasText: "Selected incident" })).toContainText("Chinese Hospital");
});

for (const moment of ["at once", "later"] as const) {
  test(`a map created without a size is corrected (${moment})`, async ({ page }) => {
    await signIn(page, "nav.engineer", "/incidents?source=auto_detected");
    await page.evaluate((atOnce) => {
      const style = document.createElement("style");
      style.textContent = ".map-canvas { display: none !important }";
      document.head.append(style);
      const observer = new MutationObserver(() => {
        if (!document.querySelector(".maplibregl-canvas")) return;
        observer.disconnect();
        if (atOnce) style.remove();
        else setTimeout(() => style.remove(), 150);
      });
      observer.observe(document.body, { childList: true, subtree: true });
    }, moment === "at once");

    await page.getByRole("table").getByRole("link").first().click();
    await mapReady(page);

    // The two places are fitted together, so their midpoint is the middle of the panel.
    await expect
      .poll(() =>
        page.evaluate(() => {
          const map = document.querySelector(".map-canvas")!.getBoundingClientRect();
          const centre = (name: string) => {
            const box = document.querySelector(`.map-canvas [aria-label="${name}"]`)!.getBoundingClientRect();
            return box.x + box.width / 2;
          };
          const middle = (centre("Intended destination") + centre("Actual arrival")) / 2;
          const canvas = document.querySelector<HTMLCanvasElement>(".maplibregl-canvas")!;
          return Math.abs(middle - (map.x + map.width / 2)) < 3 && Math.abs(canvas.clientWidth - map.width) < 2;
        }),
      )
      .toBe(true);
  });
}
