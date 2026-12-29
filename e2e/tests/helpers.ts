import { expect, test as base } from "@playwright/test";
import type { Page } from "@playwright/test";

export const PASSWORD = process.env.E2E_PASSWORD ?? "";
export type Account = "owner" | "nav.engineer" | "qa.engineer" | "manager";
export const email = (account: Account) => `${account}@example.com`;

/** Every page fails its test on an uncaught error, and never loads the public background
 * map: results must not depend on another server. */
export const test = base.extend({
  page: async ({ page }, use) => {
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.route("**/tiles.openfreemap.org/**", (route) => route.abort());
    await use(page);
    expect(errors).toEqual([]);
  },
});
export { expect };

/** Start already logged in. The login form itself is covered in access.spec.ts. */
export async function signIn(page: Page, account: Account, path: string): Promise<void> {
  const response = await page.request.post("/api/v1/auth/login", {
    form: { username: email(account), password: PASSWORD },
  });
  expect(response.status()).toBe(200);
  const { access_token: token } = (await response.json()) as { access_token: string };
  // Only when empty, so a test that logs in again keeps its new token.
  await page.addInitScript((value) => {
    if (sessionStorage.getItem("arrival-qa.token") === null) sessionStorage.setItem("arrival-qa.token", value);
  }, token);
  await page.goto(path);
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
}

export async function mapReady(page: Page): Promise<void> {
  await expect(page.locator(".maplibregl-canvas")).toBeVisible();
  await expect(page.locator(".maplibregl-marker").first()).toBeVisible();
}
