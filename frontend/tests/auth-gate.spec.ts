import { expect, test } from "@playwright/test";

test("the sign-in form displays errors, then returns to idle", async ({ page }) => {
  let finish: () => void = () => {};
  const pending = new Promise<void>((resolve) => { finish = resolve; });
  await page.route("**/api/v1/auth/me", (route) => route.fulfill({
    status: 401, json: { error: { code: "auth_required", message: "Sign in." } },
  }));
  await page.route("**/api/v1/auth/login", async (route) => {
    await pending;
    await route.fulfill({
      status: 401, json: { error: { code: "invalid_credentials", message: "Invalid username or password." } },
    });
  });
  await page.goto("/");
  await page.getByLabel("Username").fill("demo");
  await page.getByLabel("Password").fill("incorrect");
  await page.getByRole("button", { name: "Sign in" }).click();
  try {
    await expect(page.getByRole("button", { name: "Sign in" })).toBeDisabled();
  } finally {
    finish();
  }
  await expect(page.getByRole("alert")).toHaveText("Invalid username or password.");
  await expect(page.getByRole("button", { name: "Sign in" })).toBeEnabled();
});

test("auth-disabled deployments open the repository dashboard", async ({ page }) => {
  await page.route("**/api/v1/auth/me", (route) => route.fulfill({
    status: 404, json: { error: { code: "auth_disabled", message: "Authentication is disabled." } },
  }));
  await page.route("**/api/v1/repositories?**", (route) => route.fulfill({
    json: { items: [], total: 0, offset: 0, limit: 50 },
  }));
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Repositories" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Sign in" })).toHaveCount(0);
});
