import { test, expect } from "@playwright/test";

test("Founder can download real report files through the React workspace UI", async ({ page }) => {
  await page.goto("http://127.0.0.1:4173/");
  await page.getByLabel("Username").fill("live-e2e-founder");
  await page.getByLabel("Password").fill("Live-E2E-Founder-2026!");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.locator("h1")).toHaveText("Overview");

  const downloadAndAssert = async (buttonName, expectedFilename) => {
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: buttonName, exact: true }).click(),
    ]);
    expect(download.suggestedFilename()).toBe(expectedFilename);
    expect(await download.failure()).toBeNull();
  };

  await page.locator("button.nav-item").filter({ hasText: "Accounts & finance" }).click();
  await expect(page.locator("h1")).toHaveText("Accounts & finance");
  await downloadAndAssert("Export report XLSX", "sadaco-profitability.xlsx");

  await page.locator("button.nav-item").filter({ hasText: "Inventory management" }).click();
  await expect(page.locator("h1")).toHaveText("Inventory management");
  await downloadAndAssert("Export rates XLSX", "sadaco-material-rates.xlsx");
  await page.getByRole("button", { name: "Stock ledger" }).click();
  await downloadAndAssert("Export stock XLSX", "sadaco-stock.xlsx");

  await page.locator("button.nav-item").filter({ hasText: "Purchasing" }).click();
  await expect(page.locator("h1")).toHaveText("Purchasing");
  await downloadAndAssert("Export XLSX", "sadaco-purchases.xlsx");

  await page.locator("button.nav-item").filter({ hasText: "Production management" }).click();
  await expect(page.locator("h1")).toHaveText("Production management");
  await downloadAndAssert("Export costing XLSX", "sadaco-job-costing.xlsx");
});
