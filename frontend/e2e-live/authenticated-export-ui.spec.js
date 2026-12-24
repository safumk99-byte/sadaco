import { test, expect } from "@playwright/test";

test("Founder can download real report files through the React workspace UI", async ({ page }) => {
  test.setTimeout(120_000);
  page.setDefaultTimeout(12_000);
  page.setDefaultNavigationTimeout(15_000);
  const request = page.context().request;

  page.on("console", message => console.log(`[export-ui browser console] ${message.type()}: ${message.text()}`));
  page.on("pageerror", error => console.log(`[export-ui page error] ${error.message}`));
  page.on("requestfailed", failed => console.log(`[export-ui request failed] ${failed.method()} ${failed.url()} — ${failed.failure()?.errorText || "unknown"}`));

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
    expect(login.status(), await login.text()).toBe(200);
  }, { timeout: 15_000 });

  await test.step("open authenticated React workspace and verify Overview", async () => {
    await page.goto("http://127.0.0.1:4173/", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
    await expect(page.locator("button.nav-item").filter({ hasText: "Accounts & finance" })).toBeVisible();
  }, { timeout: 20_000 });

  const navigate = async (label) => {
    const item = page.locator("button.nav-item").filter({ hasText: label });
    await expect(item, `Sidebar item should be visible: ${label}`).toBeVisible();
    await item.click();
    await expect(page.getByRole("heading", { name: label })).toBeVisible();
  };

  const downloadAndAssert = async (buttonName, expectedFilename) => {
    const button = page.getByRole("button", { name: buttonName, exact: true });
    await expect(button, `Export button should be visible: ${buttonName}`).toBeVisible();
    const [download] = await Promise.all([
      page.waitForEvent("download", { timeout: 15_000 }),
      button.click(),
    ]);
    expect(download.suggestedFilename()).toBe(expectedFilename);
    expect(await download.failure()).toBeNull();
  };

  await test.step("download Finance profitability export", async () => {
    await navigate("Accounts & finance");
    await downloadAndAssert("Export report XLSX", "sadaco-profitability.xlsx");
  }, { timeout: 25_000 });

  await test.step("download Inventory material rates and stock exports", async () => {
    await navigate("Inventory management");
    await downloadAndAssert("Export rates XLSX", "sadaco-material-rates.xlsx");
    await page.getByRole("button", { name: "Stock ledger" }).click();
    await downloadAndAssert("Export stock XLSX", "sadaco-stock.xlsx");
  }, { timeout: 30_000 });

  await test.step("download Purchasing export", async () => {
    await navigate("Purchasing");
    await downloadAndAssert("Export XLSX", "sadaco-purchases.xlsx");
  }, { timeout: 25_000 });

  await test.step("download Production costing export", async () => {
    await navigate("Production management");
    await downloadAndAssert("Export costing XLSX", "sadaco-job-costing.xlsx");
  }, { timeout: 25_000 });
});
