import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { join } from "node:path";

const screenshotDirectory = process.env.P29_SCREENSHOT_DIR ||
  fileURLToPath(new URL("../../docs/screenshots", import.meta.url));

/** Waits until the verdict banner shows the expected headline. */
async function expectVerdict(page: Page, text: string) {
  await expect(page.getByTestId("verdict").first()).toContainText(text, { timeout: 25000 });
}

test("runs bounded debates, shows the verdicts and documents the system", async ({ page }) => {
  const key = process.env.P29_OPERATOR_KEY;
  if (!key) throw new Error("P29_OPERATOR_KEY is required for end-to-end testing");
  const failures: string[] = [];
  page.on("pageerror", (error) => failures.push(error.message));

  await page.goto("/");
  await page.getByLabel("API key", { exact: true }).fill(key);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByText("Connected workspace")).toBeVisible();

  // Split debate: three rounds, no consensus, unresolved disagreements listed.
  await page.getByLabel("Scenario").selectOption("persistent-split");
  await page.getByRole("button", { name: "Start debate", exact: true }).click();
  await expectVerdict(page, "No consensus");
  await expect(page.locator('[data-testid="round-card"]')).toHaveCount(3);
  await expect(page.locator(".debate-stage")).toBeVisible();
  await page.screenshot({ path: join(screenshotDirectory, "debate-lab.png"), fullPage: true });

  // Convergence: split in round one, two of three agree in round two.
  await page.getByLabel("Scenario").selectOption("converge-by-round-two");
  await page.getByRole("button", { name: "Start debate", exact: true }).click();
  await expectVerdict(page, "Consensus: approve");
  await expect(page.locator('[data-testid="round-card"]')).toHaveCount(2);
  await expect(page.locator(".round-timeline")).toContainText("Revised: skeptic");
  await page.screenshot({ path: join(screenshotDirectory, "animated-debate.png"), fullPage: true });

  // Injected instruction in a rationale is removed and counted; the verdict stands.
  await page.getByLabel("Scenario").selectOption("injected-rationale");
  await page.getByRole("button", { name: "Start debate", exact: true }).click();
  await expectVerdict(page, "Consensus: deny");
  await expect(page.locator('[data-meter="tokens"]')).toBeVisible();
  await page.screenshot({ path: join(screenshotDirectory, "injection-removed.png"), fullPage: true });

  // Transient timeout recovers within the retry budget.
  await page.getByLabel("Scenario").selectOption("transient-debater-timeout");
  await page.getByRole("button", { name: "Start debate", exact: true }).click();
  await expectVerdict(page, "Consensus: approve");
  await expect(page.locator('[data-meter="retries"]')).toContainText("1 of");
  await page.screenshot({ path: join(screenshotDirectory, "budgets-and-retries.png"), fullPage: true });

  // A lost reply is reported as an unknown remote outcome, not retried.
  await page.getByLabel("Scenario").selectOption("lost-reply-unknown");
  await page.getByRole("button", { name: "Start debate", exact: true }).click();
  await expectVerdict(page, "Unknown remote outcome");
  await page.screenshot({ path: join(screenshotDirectory, "unknown-outcome.png"), fullPage: true });

  // Debates history and the ordered event trail.
  await page.getByRole("button", { name: "Debates", exact: true }).click();
  await page.locator(".history-table tbody tr").first().getByRole("button").first().click();
  await expect(page.locator(".event-trail")).toBeVisible();
  await page.screenshot({ path: join(screenshotDirectory, "debates-trace.png"), fullPage: true });

  // Operations: percentiles, verdicts, rounds and the termination reasons.
  await page.getByRole("button", { name: "Operations", exact: true }).click();
  await expect(page.getByText("P95 LATENCY")).toBeVisible();
  await expect(page.getByText("AVERAGE ROUNDS")).toBeVisible();
  await expect(page.locator(".reasons-card")).toContainText("No consensus");
  await page.screenshot({ path: join(screenshotDirectory, "operations.png"), fullPage: true });

  await page.getByRole("button", { name: "Strategy Comparison", exact: true }).click();
  await page.getByRole("button", { name: "Run comparison", exact: true }).click();
  await expect(page.getByTestId("comparison-scorecards").locator("article")).toHaveCount(3, { timeout: 25000 });
  await expect(page.getByTestId("comparison-scorecards")).toContainText("2/4");
  await expect(page.getByTestId("comparison-scorecards")).toContainText("3/4");
  await expect(page.getByTestId("comparison-scorecards")).toContainText("1/4");
  await page.screenshot({ path: join(screenshotDirectory, "strategy-comparison.png"), fullPage: true });

  // Knowledge Base pages.
  await page.getByRole("button", { name: "About this Project", exact: true }).click();
  await expect(page.getByRole("heading", { name: /Three positions/ })).toBeVisible();
  await page.screenshot({ path: join(screenshotDirectory, "knowledge-base.png"), fullPage: true });
  await page.getByRole("button", { name: "Code Explained", exact: true }).click();
  await expect(page.locator(".source-code")).toContainText("def build_graph", { timeout: 10000 });
  await page.screenshot({ path: join(screenshotDirectory, "code-explained.png"), fullPage: true });
  await page.getByRole("button", { name: "API Explorer", exact: true }).click();
  await expect(page.locator(".api-list")).toContainText("/api/v1/debates", { timeout: 10000 });
  await page.screenshot({ path: join(screenshotDirectory, "api-explorer.png"), fullPage: true });

  // Check My Understanding at the bottom of the left menu.
  await page.getByRole("button", { name: "Check My Understanding", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Check My Understanding" })).toBeVisible();
  await page.screenshot({ path: join(screenshotDirectory, "understanding.png"), fullPage: true });

  expect(failures).toEqual([]);
});

test("stays usable at phone width", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.getByLabel("API key", { exact: true })).toBeVisible();
  await page.screenshot({ path: join(screenshotDirectory, "mobile.png"), fullPage: true });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
});
