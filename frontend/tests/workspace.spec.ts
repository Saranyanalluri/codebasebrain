import { expect, test } from "@playwright/test";

test("keyboard selection ignores late history and keeps repository actions usable on mobile", async ({ page }) => {
  const first = { id: "first", name: "First repository", source: { kind: "local", path: "first" } };
  const second = { id: "second", name: "Second repository", source: { kind: "local", path: "second" } };
  let releaseFirst = () => {};
  const waitForSelection = new Promise<void>((resolve) => { releaseFirst = resolve; });
  await page.setViewportSize({ width: 320, height: 760 });
  await page.route("**/api/v1/auth/me", (route) => route.fulfill({ status: 404, json: { error: { code: "auth_disabled" } } }));
  await page.route("**/api/v1/repositories**", async (route) => {
    const path = new URL(route.request().url()).pathname.split("/");
    const repo = path[4] === "first" ? first : second;
    if (!path[4]) return route.fulfill({ json: { items: [first, second] } });
    if (route.request().method() === "DELETE") {
      return route.fulfill({ status: 409, json: { error: { code: "repository_busy", message: "Indexing is still running." } } });
    }
    if (!path[5]) return route.fulfill({ json: repo });
    if (path[5] !== "queries") return route.fulfill({ json: { items: [] } });
    if (repo === first) await waitForSelection;
    return route.fulfill({ json: { items: [{ id: repo.id, question: `${repo.name} question`, answer: "", top_k: 5, citation_count: 0 }] } });
  });

  const firstHistory = page.waitForRequest("**/api/v1/repositories/first/queries?**");
  await page.goto("/");
  await firstHistory;
  const secondButton = page.getByRole("button", { name: /^Second repository/ });
  await secondButton.focus();
  await page.keyboard.press("Enter");
  await expect(secondButton).toHaveAttribute("aria-current", "true");
  await page.getByRole("button", { name: /History & Saved/ }).click();
  await expect(page.getByText("Second repository question")).toBeVisible();
  const firstResponse = page.waitForResponse("**/api/v1/repositories/first/queries?**");
  releaseFirst();
  await firstResponse;
  await expect(page.getByText("First repository question")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /History & Saved/ })).toHaveAttribute("aria-current", "page");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);

  page.once("dialog", (dialog) => dialog.dismiss());
  await page.getByRole("button", { name: "Delete Second repository" }).click();
  await expect(page.getByRole("heading", { name: second.name })).toBeVisible();
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Delete Second repository" }).click();
  await expect(page.getByRole("alert")).toHaveText("Indexing is still running.");
  await page.getByRole("button", { name: "Dismiss" }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
});
