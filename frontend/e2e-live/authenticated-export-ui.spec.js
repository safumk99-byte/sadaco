import { test, expect } from "@playwright/test";

test("Founder can download real report files through the React workspace UI", async ({ page }) => {
  test.setTimeout(60_000);
  await test.step("load the React login page and CSRF cookie", async () => {
    await page.goto("http://127.0.0.1:4173/", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
    await page.waitForFunction(() =>
      document.cookie.split("; ").some((item) => item.startsWith("csrftoken="))
    );
  });

  await test.step("authenticate the Founder session", async () => {
    await page.locator('input[autocomplete="username"]').fill("live-e2e-founder");
    await page.locator('input[autocomplete="current-password"]').fill(
      ["Live-E2E", "Founder", "2026!"].join("-")
    );
    const loginResponse = page.waitForResponse((response) =>
      response.url().endsWith("/api/auth/login/") &&
      response.request().method() === "POST"
    );
    await page.getByRole("button", { name: "Sign in" }).click();
    expect((await loginResponse).status()).toBe(200);
    await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  });

  const downloadAndAssert = async (buttonName, expectedFilename) => {
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: buttonName, exact: true }).click(),
    ]);
    expect(download.suggestedFilename()).toBe(expectedFilename);
    expect(await download.failure()).toBeNull();
  };

  await test.step("download Finance profitability export", async () => {
    await page.locator("button.nav-item").filter({ hasText: "Accounts & finance" }).click();
    await expect(page.getByRole("heading", { name: "Accounts & finance" })).toBeVisible();
    await downloadAndAssert("Export report XLSX", "sadaco-profitability.xlsx");
  });

  await test.step("download Inventory material rates and stock exports", async () => {
    await page.locator("button.nav-item").filter({ hasText: "Inventory management" }).click();
    await expect(page.getByRole("heading", { name: "Inventory management" })).toBeVisible();
    await downloadAndAssert("Export rates XLSX", "sadaco-material-rates.xlsx");
    await page.getByRole("button", { name: "Stock ledger" }).click();
    await downloadAndAssert("Export stock XLSX", "sadaco-stock.xlsx");
  });

  await test.step("download Purchasing export", async () => {
    await page.locator("button.nav-item").filter({ hasText: "Purchasing" }).click();
    await expect(page.getByRole("heading", { name: "Purchasing" })).toBeVisible();
    await downloadAndAssert("Export XLSX", "sadaco-purchases.xlsx");
  });

  await test.step("download Production costing export", async () => {
    await page.locator("button.nav-item").filter({ hasText: "Production management" }).click();
    await expect(page.getByRole("heading", { name: "Production management" })).toBeVisible();
    await downloadAndAssert("Export costing XLSX", "sadaco-job-costing.xlsx");
  });
});
