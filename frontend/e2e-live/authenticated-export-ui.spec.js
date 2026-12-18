import { test, expect } from "@playwright/test";

test("Founder can download real report files through the React workspace UI", async ({ page }) => {
  test.setTimeout(90_000);
  const request = page.context().request;

  await test.step("create an authenticated Founder browser session", async () => {
    const csrf = await request.get("http://127.0.0.1:8000/api/auth/csrf/");
    expect(csrf.status()).toBe(200);
    const state = await request.storageState();
    const csrfCookie = state.cookies.find((item) => item.name === "csrftoken");
    expect(csrfCookie?.value).toBeTruthy();
    const login = await request.post("http://127.0.0.1:8000/api/auth/login/", {
      headers: { "X-CSRFToken": csrfCookie.value },
      data: {
        username: "live-e2e-founder",
        password: ["Live-E2E", "Founder", "2026!"].join("-"),
      },
    });
    expect(login.status()).toBe(200, await login.text());
  });

  await test.step("open the authenticated React workspace", async () => {
    await page.goto("http://127.0.0.1:4173/", { waitUntil: "domcontentloaded" });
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
