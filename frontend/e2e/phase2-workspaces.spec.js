import { test, expect } from "@playwright/test";

async function signIn(page, context) {
  let signedIn = false;
  let postedExpense = null;
  let postedMaterial = null;
  let postedMovement = null;
  let inventoryMaterials = [];
  let inventoryMovements = [];
  await context.addCookies([{
    name: "csrftoken", value: "phase2-e2e-csrf",
    domain: "127.0.0.1", path: "/", sameSite: "Lax"
  }]);

  await page.route("**/api/**", async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/api/auth/csrf/") return route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
    if (path === "/api/auth/login/" && request.method() === "POST") {
      signedIn = true;
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ok: true }) });
    }
    if (path === "/api/auth/me/") {
      if (!signedIn) return route.fulfill({ status: 401, contentType: "application/json", body: JSON.stringify({ detail: "Authentication required." }) });
      return route.fulfill({
        status: 200, contentType: "application/json",
        body: JSON.stringify({
          id: "phase2-manager", staff_profile_id: "phase2-manager",
          username: "phase2.manager", display_name: "Phase 2 Manager",
          roles: ["manager"], is_founder: false,
          permissions: [
            "inventory.material.view", "inventory.material.manage", "inventory.stock.view", "inventory.stock.post",
            "inventory.stock.reverse", "inventory.rate.view", "inventory.rate.manage", "inventory.offcut.manage",
            "purchasing.supplier.view", "purchasing.supplier.manage", "purchasing.request.view", "purchasing.request.create",
            "purchasing.request.submit", "purchasing.request.approve", "purchasing.order.view", "purchasing.order.create",
            "purchasing.invoice.create", "purchasing.finance.view", "purchasing.receipt.view", "purchasing.receipt.create",
            "purchasing.receipt.post", "purchasing.payment.record", "production.qc.inspect", "production.delivery.manage",
            "finance.cashbook.view", "finance.expense.record", "finance.expense.approve"
          ]
        })
      });
    }
    if (path === "/api/crm-form-options/") {
      return route.fulfill({
        status: 200, contentType: "application/json",
        body: JSON.stringify({
          divisions: [{ id: "division-1", name: "SADACO Creatives" }],
          staff: [{ id: "staff-1", name: "Production Staff", division_ids: ["division-1"] }],
          customers: [], enquiries: [], sources: []
        })
      });
    }
    if (path === "/api/inventory/materials/" && request.method() === "GET") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(inventoryMaterials) });
    }
    if (path === "/api/inventory/materials/" && request.method() === "POST") {
      postedMaterial = request.postDataJSON();
      const created = { id: "material-e2e-1", ...postedMaterial, current_stock: 0, is_active: true, low_stock: false };
      inventoryMaterials = [created];
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(created) });
    }
    if (path === "/api/inventory/stock-movements/" && request.method() === "GET") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(inventoryMovements) });
    }
    if (path === "/api/inventory/stock-movements/" && request.method() === "POST") {
      postedMovement = request.postDataJSON();
      const created = { id: "movement-e2e-1", ...postedMovement, material_code: "E2E-PANEL", material_name: "E2E Test Panel", direction: "in", unit_rate: postedMovement.unit_rate };
      inventoryMovements = [created];
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(created) });
    }
    if (path === "/api/finance/expenses/" && request.method() === "POST") {
      postedExpense = request.postDataJSON();
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify({
        id: "expense-e2e-1", ...postedExpense, approval_status: "pending"
      }) });
    }
    if (path === "/api/finance/cashbook/") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ entries: [], account_balances: [], totals: {} }) });
    }
    if (path === "/api/finance/reports/") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ daily_summary: [], monthly_summary: [], division_summary: [], totals: {} }) });
    }
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([]) });
  });

  await page.goto("/");
  await page.getByLabel("Username").fill("phase2.manager");
  await page.getByLabel("Password").fill("test-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.locator("h1")).toHaveText("Overview");
  return Object.assign(() => postedExpense, { material: () => postedMaterial, movement: () => postedMovement });
}

test("Phase 2 operational workspaces render and expose their primary workflow controls", async ({ page, context }) => {
  const getPostedExpense = await signIn(page, context);

  await page.locator("button.nav-item").filter({ hasText: "Inventory management" }).click();
  await expect(page.locator("h1")).toHaveText("Inventory management");
  await expect(page.getByRole("button", { name: "Material master" })).toBeVisible();

  await page.getByRole("button", { name: /Add material/ }).click();
  const materialForm = page.locator("form.create-form");
  await materialForm.getByLabel("Division").selectOption("division-1");
  await materialForm.getByLabel("Material code").fill("E2E-PANEL");
  await materialForm.getByLabel("Material name").fill("E2E Test Panel");
  await materialForm.getByLabel("Category").fill("Board");
  await materialForm.getByRole("button", { name: "Save material" }).click();
  await expect.poll(() => getPostedExpense.material()).not.toBeNull();
  expect(getPostedExpense.material()).toMatchObject({
    division: "division-1", material_code: "E2E-PANEL",
    name: "E2E Test Panel", category: "Board", unit: "sheet"
  });

  await page.getByRole("button", { name: "Stock ledger" }).click();
  await page.getByRole("button", { name: /Post stock movement/ }).click();
  const movementForm = page.locator("form.create-form");
  await movementForm.getByLabel("Material").selectOption("material-e2e-1");
  await movementForm.getByLabel("Movement type").selectOption("opening");
  await movementForm.getByLabel("Quantity (sheet)").fill("25");
  await movementForm.getByLabel("Unit rate (optional)").fill("850");
  await movementForm.getByLabel("Reference / invoice").fill("OPENING-E2E-001");
  await movementForm.getByRole("button", { name: "Post movement" }).click();
  await expect.poll(() => getPostedExpense.movement()).not.toBeNull();
  expect(getPostedExpense.movement()).toMatchObject({
    material: "material-e2e-1", movement_type: "opening",
    quantity: "25", unit_rate: "850", reference: "OPENING-E2E-001"
  });
  await page.getByRole("button", { name: "Stock ledger" }).click();
  await expect(page.getByRole("heading", { name: "Stock ledger" })).toBeVisible();
  await page.getByRole("button", { name: "Reusable offcuts" }).click();
  await expect(page.getByRole("heading", { name: "Reusable offcuts" })).toBeVisible();
  await page.getByRole("button", { name: "Physical stocktake" }).click();
  await expect(page.getByRole("heading", { name: "Physical stocktake" })).toBeVisible();

  await page.locator("button.nav-item").filter({ hasText: "Purchasing" }).click();
  await expect(page.locator("h1")).toHaveText("Purchasing");
  for (const tab of ["Suppliers", "Purchase requests", "Purchase orders", "Supplier invoices", "Goods receipts", "Payments"]) {
    await page.getByRole("button", { name: tab, exact: true }).click();
    await expect(page.getByRole("heading", { name: tab })).toBeVisible();
  }

  await page.locator("button.nav-item").filter({ hasText: "Quality control" }).click();
  await expect(page.locator("h1")).toHaveText("Quality control");
  await expect(page.getByLabel("Job card")).toBeVisible();
  await expect(page.getByLabel("Inspection photo / evidence (required)")).toBeVisible();

  await page.locator("button.nav-item").filter({ hasText: "Delivery & installation" }).click();
  await expect(page.locator("h1")).toHaveText("Delivery & installation");
  await page.getByRole("button", { name: /Create delivery/ }).click();
  await expect(page.getByLabel("Production job")).toBeVisible();
  await expect(page.getByLabel("Installation required")).toBeVisible();

  await page.locator("button.nav-item").filter({ hasText: "Accounts & finance" }).click();
  await expect(page.locator("h1")).toHaveText("Accounts & finance");
  await page.getByRole("button", { name: /Record expense/ }).click();
  const expenseForm = page.locator("form.create-form");
  await expect(expenseForm.locator("select").first()).toBeVisible();
  await expect(expenseForm.locator('input[type="number"]').first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Save expense" })).toBeVisible();

  await expenseForm.locator("select").first().selectOption("division-1");
  await expenseForm.getByLabel("Category").fill("Transport");
  await expenseForm.getByLabel("Amount (INR)").fill("1250");
  await expenseForm.getByLabel("Payment method").selectOption("cash");
  await expenseForm.getByLabel("Description").fill("Delivery vehicle fuel");
  await page.getByRole("button", { name: "Save expense" }).click();

  await expect.poll(() => getPostedExpense()).not.toBeNull();
  expect(getPostedExpense()).toMatchObject({
    division: "division-1",
    category: "Transport",
    amount: 1250,
    payment_method: "cash",
    description: "Delivery vehicle fuel",
    supplier: null,
    sales_order: null
  });
});
