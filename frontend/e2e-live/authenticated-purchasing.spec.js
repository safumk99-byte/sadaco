import { test, expect } from "@playwright/test";

async function api(page, path, method = "GET", body) {
  return page.evaluate(async ({ path, method, body }) => {
    const csrf = document.cookie.split("; ")
      .find((part) => part.startsWith("csrftoken="))?.split("=")[1];
    const headers = { Accept: "application/json" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
      headers["X-CSRFToken"] = decodeURIComponent(csrf || "");
    }
    const response = await fetch(path, {
      method, headers, credentials: "include",
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const type = response.headers.get("content-type") || "";
    const payload = type.includes("application/json") ? await response.json() : await response.text();
    return { status: response.status, payload };
  }, { path, method, body });
}

async function signIn(page) {
  await page.goto("/");
  await expect(page.getByLabel("Username")).toBeVisible();
  await page.waitForFunction(() => document.cookie.split("; ").some((part) => part.startsWith("csrftoken=")));
  await page.getByLabel("Username").fill("live-e2e-a");
  await page.getByLabel("Password").fill("test-password-123");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.locator("h1")).toHaveText("Overview");
  await expect.poll(async () => (await api(page, "/api/auth/me/")).status).toBe(200);
}

test("authenticated purchasing-to-inventory workflow enforces division boundaries", async ({ page }) => {
  await signIn(page);

  const identity = await api(page, "/api/auth/me/");
  expect(identity.payload.roles).toContain("live-e2e-manager-a");

  const suppliers = await api(page, "/api/purchasing/suppliers/");
  expect(suppliers.status).toBe(200);
  expect(suppliers.payload.map((row) => row.supplier_code)).toContain("E2E-SUP-A");
  expect(suppliers.payload.map((row) => row.supplier_code)).not.toContain("E2E-SUP-B");

  const materials = await api(page, "/api/inventory/materials/");
  expect(materials.status).toBe(200);
  expect(materials.payload.map((row) => row.material_code)).toContain("E2E-MAT-A");
  expect(materials.payload.map((row) => row.material_code)).not.toContain("E2E-MAT-B");

  const divisionB = "00000000-0000-4000-8000-00000000000b";
  const deniedSupplier = await api(page, "/api/purchasing/suppliers/", "POST", {
    division: divisionB,
    supplier_code: "E2E-CROSS-DIVISION",
    name: "Must Be Rejected",
  });
  expect(deniedSupplier.status).toBe(403);

  const deniedMaterial = await api(page, "/api/inventory/materials/", "POST", {
    division: divisionB,
    material_code: "E2E-CROSS-MATERIAL",
    name: "Must Be Rejected",
    category: "E2E Test",
    unit: "piece",
  });
  expect(deniedMaterial.status).toBe(403);

  const supplier = suppliers.payload.find((row) => row.supplier_code === "E2E-SUP-A");
  const material = materials.payload.find((row) => row.material_code === "E2E-MAT-A");
  const openingStock = Number(material.current_stock);
  const request = await api(page, "/api/purchasing/requests/", "POST", {
    division: supplier.division,
    supplier: supplier.id,
    request_number: "LIVE-E2E-PR-001",
    notes: "Authenticated live E2E purchasing flow",
    lines: [{ material: material.id, quantity: "2", estimated_unit_rate: "10.0000" }],
  });
  expect(request.status).toBe(201);
  const requestId = request.payload.id;
  const requestLineId = request.payload.lines[0].id;

  const submitted = await api(page, `/api/purchasing/requests/${requestId}/submit/`, "POST", {});
  expect(submitted.status).toBe(200);
  expect(submitted.payload.status).toBe("pending_approval");

  const approved = await api(page, `/api/purchasing/requests/${requestId}/approve/`, "POST", {});
  expect(approved.status).toBe(200);
  expect(approved.payload.status).toBe("approved");

  const order = await api(page, `/api/purchasing/requests/${requestId}/convert-to-order/`, "POST", {
    purchase_order_number: "LIVE-E2E-PO-001",
    lines: [{ request_line_id: requestLineId, unit_rate: "10.0000" }],
    notes: "Live E2E purchase order",
  });
  expect(order.status).toBe(201);
  const orderLineId = order.payload.lines[0].id;

  const today = new Date().toISOString().slice(0, 10);
  const invoice = await api(page, "/api/purchasing/invoices/", "POST", {
    purchase_order: order.payload.id,
    invoice_number: "LIVE-E2E-INV-001",
    invoice_date: today,
    total_amount: "20.00",
    reference: "LIVE-E2E-INV-REF",
  });
  expect(invoice.status).toBe(201);
  expect(Number(invoice.payload.balance_due)).toBe(20);

  const receipt = await api(page, "/api/purchasing/goods-receipts/", "POST", {
    purchase_order: order.payload.id,
    supplier_invoice: invoice.payload.id,
    grn_number: "LIVE-E2E-GRN-001",
    received_date: today,
    lines: [{
      purchase_order_line: orderLineId,
      received_quantity: "2",
      accepted_quantity: "1.5",
      rejected_quantity: "0.5",
      discrepancy_reason: "One item damaged in transit",
    }],
  });
  expect(receipt.status).toBe(201);
  const posted = await api(page, `/api/purchasing/goods-receipts/${receipt.payload.id}/post/`, "POST", {});
  expect(posted.status).toBe(200);
  expect(posted.payload.status).toBe("posted");

  const refreshed = await api(page, "/api/inventory/materials/");
  const refreshedMaterial = refreshed.payload.find((row) => row.id === material.id);
  expect(Number(refreshedMaterial.current_stock)).toBe(openingStock + 1.5);

  const movements = await api(page, "/api/inventory/stock-movements/");
  expect(movements.status).toBe(200);
  expect(movements.payload.some((row) =>
    row.material === material.id &&
    row.movement_type === "purchase_receipt" &&
    Number(row.quantity) === 1.5 &&
    row.goods_receipt_note === receipt.payload.id
  )).toBeTruthy();

  const payment = await api(page, "/api/purchasing/payments/", "POST", {
    supplier_invoice: invoice.payload.id,
    payment_date: today,
    amount: "20.00",
    method: "bank",
    reference: "LIVE-E2E-PAY-001",
    notes: "Authenticated supplier payment workflow",
  });
  expect(payment.status).toBe(201);
  expect(Number(payment.payload.amount)).toBe(20);

  const paidInvoice = await api(page, "/api/purchasing/invoices/");
  expect(paidInvoice.status).toBe(200);
  const refreshedInvoice = paidInvoice.payload.find((row) => row.id === invoice.payload.id);
  expect(Number(refreshedInvoice.amount_paid)).toBe(20);
  expect(Number(refreshedInvoice.balance_due)).toBe(0);
  expect(refreshedInvoice.payment_status).toBe("paid");

  // Expenses with no Founder-configured manager limit remain pending and stay out of cashbook totals.
  const expense = await api(page, "/api/finance/expenses/", "POST", {
    division: supplier.division,
    expense_date: today,
    category: "E2E Operating Expense",
    description: "Isolated live E2E expense awaiting Founder approval",
    amount: "12.50",
    payment_method: "bank",
    reference: "LIVE-E2E-EXP-001",
    notes: "No expense approval threshold is configured in this disposable fixture",
  });
  expect(expense.status).toBe(201);
  expect(expense.payload.approval_required).toBe(true);
  expect(expense.payload.approval_status).toBe("pending");

  const expenses = await api(page, "/api/finance/expenses/");
  expect(expenses.status).toBe(200);
  expect(expenses.payload.some((row) => row.id === expense.payload.id)).toBeTruthy();

  const cashbook = await api(page, "/api/finance/cashbook/");
  expect(cashbook.status).toBe(200);
  expect(Number(cashbook.payload.expenses_total)).toBe(0);
  expect(cashbook.payload.expense_count).toBe(0);
  expect(cashbook.payload.entries.some((row) => row.id === expense.payload.id)).toBe(false);

  const attemptedExpenseEdit = await api(
    page, `/api/finance/expenses/${expense.payload.id}/`, "PATCH",
    { description: "Attempted rewrite of immutable expense" },
  );
  expect(attemptedExpenseEdit.status).toBe(405);

  // Physical stocktake approval posts an auditable adjustment; reversal restores the ledger.
  const stockBeforeCount = Number(refreshedMaterial.current_stock);
  const stocktake = await api(page, "/api/inventory/stocktakes/", "POST", {
    material: material.id,
    counted_on: today,
    counted_quantity: (stockBeforeCount + 0.25).toFixed(3),
    reason: "Authenticated live E2E physical count variance",
  });
  expect(stocktake.status).toBe(201);
  expect(Number(stocktake.payload.book_quantity)).toBe(stockBeforeCount);
  expect(Number(stocktake.payload.variance)).toBe(0.25);
  expect(stocktake.payload.status).toBe("draft");

  const approvedStocktake = await api(
    page, `/api/inventory/stocktakes/${stocktake.payload.id}/approve/`, "POST", {},
  );
  expect(approvedStocktake.status).toBe(200);
  expect(approvedStocktake.payload.status).toBe("approved");
  expect(approvedStocktake.payload.adjustment_movement).toBeTruthy();

  const afterStocktake = await api(page, "/api/inventory/materials/");
  const countedMaterial = afterStocktake.payload.find((row) => row.id === material.id);
  expect(Number(countedMaterial.current_stock)).toBe(stockBeforeCount + 0.25);

  const reversedAdjustment = await api(
    page,
    `/api/inventory/stock-movements/${approvedStocktake.payload.adjustment_movement}/reverse/`,
    "POST",
    { reason: "Reverse the isolated E2E stocktake adjustment" },
  );
  expect(reversedAdjustment.status).toBe(201);
  expect(reversedAdjustment.payload.movement_type).toBe("reversal");

  const afterReversal = await api(page, "/api/inventory/materials/");
  const restoredMaterial = afterReversal.payload.find((row) => row.id === material.id);
  expect(Number(restoredMaterial.current_stock)).toBe(stockBeforeCount);

  const ledgerAfterReversal = await api(page, "/api/inventory/stock-movements/");
  const originalAdjustment = ledgerAfterReversal.payload.find(
    (row) => row.id === approvedStocktake.payload.adjustment_movement,
  );
  expect(originalAdjustment).toBeTruthy();
  expect(originalAdjustment.reversal_of).toBeNull();
  expect(ledgerAfterReversal.payload.some((row) =>
    row.reversal_of === approvedStocktake.payload.adjustment_movement
  )).toBeTruthy();
});
