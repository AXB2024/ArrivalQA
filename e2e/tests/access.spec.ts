import { email, expect, PASSWORD, signIn, test } from "./helpers";
import type { Account } from "./helpers";

const MENUS: Record<Account, string[]> = {
  owner: ["Incidents", "Trips", "Report an incident"],
  "nav.engineer": ["Overview", "Incidents", "Failure map", "Trips", "Regression testing"],
  "qa.engineer": ["Overview", "Incidents", "Failure map", "Trips", "Regression testing"],
  manager: ["Overview", "Incidents", "Failure map", "Trips", "Regression testing"],
};

for (const [account, menu] of Object.entries(MENUS) as [Account, string[]][]) {
  test(`${account} logs in and sees their own menu`, async ({ page }) => {
    await page.goto("/");
    await page.getByLabel("Email").fill(email(account));
    await page.getByLabel("Password").fill(PASSWORD);
    await page.getByRole("button", { name: "Log in" }).click();

    await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link")).toHaveText(menu);
    await expect(page).toHaveURL(account === "owner" ? /\/incidents$/ : /\/overview$/);
  });
}

test("a wrong password is refused, and a link opened before login is kept", async ({ page }) => {
  await page.goto("/trips?status=cancelled");
  await page.getByLabel("Email").fill(email("manager"));
  await page.getByLabel("Password").fill("not the password");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("alert")).toContainText("Incorrect email or password.");

  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();

  await expect(page).toHaveURL(/\/trips\?status=cancelled$/);
  await expect(page.getByRole("heading", { name: "Trip explorer" })).toBeVisible();
});

test("owners can't open staff pages by address", async ({ page }) => {
  await signIn(page, "owner", "/overview");
  await expect(page.getByText("This page isn't available for your role")).toBeVisible();
});

test("managers read incidents but get no controls", async ({ page }) => {
  await signIn(page, "manager", "/incidents");
  await page.getByRole("table").getByRole("link").first().click();
  await expect(page.getByRole("heading", { name: "Status history" })).toBeVisible();
  await expect(page.getByText("Work on this incident")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Recompute route" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Create regression test" })).toHaveCount(0);
});
