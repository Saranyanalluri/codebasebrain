import { expect, test } from "@playwright/test";

test("changing to GitHub defaults to the whole repository and clears a previously used subdirectory", async ({ page }) => {
  await page.route("**/api/v1/auth/me", (route) =>
    route.fulfill({ status: 404, json: { error: { code: "auth_disabled" } } }),
  );
  await page.route("**/api/v1/repositories**", (route) =>
    route.request().method() === "POST"
      ? route.fulfill({ status: 201, json: { id: "fixture" } })
      : route.fulfill({ json: { items: [] } }),
  );
  await page.goto("/");
  const folder = page.getByPlaceholder(/Subdirectory \(optional/);

  async function submit(name: string, url: string, subdirectory?: string, stale?: string) {
    await page.getByRole("button", { name: "Register", exact: true }).click();
    await page.getByRole("button", { name: "Public GitHub" }).click();
    await expect(folder).toHaveValue("");
    await page.getByPlaceholder("Repository name (e.g. Flask)").fill(name);
    if (stale) await folder.fill(stale);
    await page.getByPlaceholder("https://github.com/owner/repo").fill(url);
    await expect(folder).toHaveValue("");
    if (subdirectory) await folder.fill(subdirectory);
    const posted = page.waitForRequest((request) =>
      request.method() === "POST" && request.url().endsWith("/api/v1/repositories"),
    );
    await page.getByRole("button", { name: "Create Repository" }).click();
    expect((await posted).postDataJSON().source).toEqual({
      kind: "github", url, subdirectory: subdirectory ?? null,
    });
    await expect(folder).toHaveCount(0);
  }

  await submit("Flask", "https://github.com/pallets/flask", "src/flask");
  await submit("GNM", "https://github.com/google/GNM", undefined, "src/flask");
});
