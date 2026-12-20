import { randomUUID } from "node:crypto";
import { join } from "node:path";
import { expect, test } from "@playwright/test";

test("authenticated repository indexing, cited answer, graph, and saved history", async ({ page }) => {
  const username = `browser_${randomUUID().slice(0, 12)}`;
  const password = "Browser-test-only-password";
  const screenshots = process.env.CODEBASEBRAIN_E2E_SCREENSHOTS;
  if (screenshots) await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/");
  await page.getByRole("button", { name: "Register an account" }).click();
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Repositories" })).toBeVisible();
  await page.getByRole("button", { name: "Register", exact: true }).click();
  await page.getByPlaceholder("Repository name (e.g. Flask)").fill("Browser fixture");
  await page.getByPlaceholder("Relative path under local_root").fill("browser-fixture");
  await page.getByRole("button", { name: "Create Repository" }).click();
  await expect(page.getByText("Browser fixture", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Index", exact: true }).click();
  await expect(page.getByText("100%", { exact: true })).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: "Ask & Citations" }).click();
  await page.getByPlaceholder("Ask a question about this codebase...").fill("Explain calculations.process.");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Grounded Answer" })).toBeVisible();
  await expect(page.getByText("Primary Citation")).toBeVisible();
  await expect(page.getByText("calculations.py:5-6", { exact: true })).toBeVisible();
  if (screenshots) {
    await page.screenshot({ path: join(screenshots, "cited-answer.png"), fullPage: true });
  }
  await page.getByPlaceholder("Optional note title...").fill("Process notes");
  await page.getByRole("button", { name: "Save Answer" }).click();
  await expect(page.getByText("Saved answer & citations to catalog.")).toBeVisible();
  await page.getByRole("button", { name: "Inspect Graph" }).first().click();
  await expect(page.getByRole("heading", { name: /Graph Edges/ })).toBeVisible();
  await expect(page.getByText(/^CALLS(?: |$)/).first()).toBeVisible();
  if (screenshots) {
    await page.screenshot({ path: join(screenshots, "dependency-graph.png"), fullPage: true });
  }
  await page.getByRole("button", { name: /History & Saved/ }).click();
  await expect(page.getByText("Process notes", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Query History (1)" })).toBeVisible();
  await page.getByRole("button", { name: "Update index" }).click();
  await expect(page.getByText(/^Incremental update in /)).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/2 documents reused/)).toBeVisible();
  await expect(page.getByText(/0 added.*0 modified.*0 deleted.*0 renamed/)).toBeVisible();
  await page.getByRole("button", { name: "Ask & Citations" }).click();
  await expect(page.getByRole("heading", { name: "Grounded Answer" })).toHaveCount(0);
  await page.getByRole("button", { name: /History & Saved/ }).click();
  await expect(page.getByText("Process notes", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: /Jobs \(/ }).click();
  await page.getByRole("button", { name: "Full rebuild", exact: true }).click();
  await expect(page.getByText(/^Full rebuild in /)).toHaveCount(2, { timeout: 15_000 });
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByText("Browser fixture", { exact: true })).toHaveCount(0);
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("Browser fixture", { exact: true })).toBeVisible();
});
