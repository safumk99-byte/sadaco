import { test, expect } from "@playwright/test";

async function csrfHeader(request) {
  const response = await request.get("/api/auth/csrf/");
  expect(response.status()).toBe(200);
  const state = await request.storageState();
  const cookie = state.cookies.find((item) => item.name === "csrftoken");
  expect(cookie?.value).toBeTruthy();
  return { "X-CSRFToken": cookie.value };
}

async function login(request, username, password) {
  const headers = await csrfHeader(request);
  const response = await request.post("/api/auth/login/", {
    headers,
    data: { username, password },
  });
  expect(response.status()).toBe(200, await response.text());
  return response.json();
}

test("live Django API serves CSRF and rejects anonymous session identity", async ({ request }) => {
  const csrf = await request.get("/api/auth/csrf/");
  expect(csrf.status()).toBe(200);
  expect(csrf.headers()["content-type"]).toContain("application/json");
  const csrfPayload = await csrf.json();
  expect(csrfPayload.csrfToken).toBeTruthy();

  const me = await request.get("/api/auth/me/");
  expect(me.status()).toBe(401);
  expect(await me.json()).toMatchObject({ detail: "Authentication required." });
});

test("live Django API rejects login with invalid credentials", async ({ request }) => {
  const headers = await csrfHeader(request);
  const response = await request.post("/api/auth/login/", {
    headers,
    data: { username: "missing-live-e2e-user", password: "invalid-test-password" },
  });
  expect(response.status()).toBe(400);
  expect(await response.json()).toMatchObject({ detail: "Invalid username or password." });
});

test("authenticated live inventory workflow persists stock and enforces division and permission boundaries", async ({ request }) => {
  const identity = await login(request, "live-e2e-manager", "Live-E2E-Manager-2026!");
  expect(identity.username).toBe("live-e2e-manager");
  expect(identity.roles).toContain("live-e2e-inventory-manager");

  const me = await request.get("/api/auth/me/");
  expect(me.status()).toBe(200);
  const mePayload = await me.json();
  expect(mePayload.permissions).toContain("inventory.stock.post");

  const materialsResponse = await request.get("/api/inventory/materials/");
  expect(materialsResponse.status()).toBe(200);
  const materialsPayload = await materialsResponse.json();
  const materials = Array.isArray(materialsPayload) ? materialsPayload : materialsPayload.results;
  const ownMaterial = materials.find((item) => item.material_code === "LIVE-E2E-MAT-A");
  expect(ownMaterial).toBeTruthy();
  expect(materials.some((item) => item.material_code === "LIVE-E2E-MAT-B")).toBe(false);

  const postHeaders = await csrfHeader(request);
  const movementResponse = await request.post("/api/inventory/stock-movements/", {
    headers: postHeaders,
    data: {
      material: ownMaterial.id,
      movement_type: "opening",
      quantity: "3.000",
      reason: "Verified live E2E opening count",
    },
  });
  expect(movementResponse.status()).toBe(201, await movementResponse.text());
  const movement = await movementResponse.json();
  expect(movement.material).toBe(ownMaterial.id);
  expect(movement.quantity).toBe("3.000");

  // Reversal is an immutable compensating ledger entry, not an edit/delete.
  const missingReason = await request.post(
    `/api/inventory/stock-movements/${movement.id}/reverse/`,
    { headers: await csrfHeader(request), data: { reason: "   " } },
  );
  expect(missingReason.status()).toBe(400);

  const reversalResponse = await request.post(
    `/api/inventory/stock-movements/${movement.id}/reverse/`,
    { headers: await csrfHeader(request), data: { reason: "Live E2E reversal control check" } },
  );
  expect(reversalResponse.status()).toBe(201, await reversalResponse.text());
  const reversal = await reversalResponse.json();
  expect(reversal).toMatchObject({
    material: ownMaterial.id,
    movement_type: "reversal",
    direction: "out",
    quantity: "3.000",
    reversal_of: movement.id,
    reason: "Live E2E reversal control check",
  });

  const duplicateReversal = await request.post(
    `/api/inventory/stock-movements/${movement.id}/reverse/`,
    { headers: await csrfHeader(request), data: { reason: "Duplicate reversal must fail" } },
  );
  expect(duplicateReversal.status()).toBe(400);

  const movementsResponse = await request.get(
    `/api/inventory/stock-movements/?material=${ownMaterial.id}`
  );
  expect(movementsResponse.status()).toBe(200);
  const movementsPayload = await movementsResponse.json();
  const movements = Array.isArray(movementsPayload) ? movementsPayload : movementsPayload.results;
  expect(movements.some((item) => item.id === movement.id)).toBe(true);

  const foreignMaterialAttempt = await request.post("/api/inventory/stock-movements/", {
    headers: await csrfHeader(request),
    data: {
      material: "22222222-2222-4222-8222-222222222222",
      movement_type: "opening",
      quantity: "1.000",
      reason: "Cross-division access must not mutate stock",
    },
  });
  expect(foreignMaterialAttempt.status()).toBe(403);

  const foreignLedger = await request.get(
    "/api/inventory/stock-movements/?material=22222222-2222-4222-8222-222222222222"
  );
  expect(foreignLedger.status()).toBe(200);
  const foreignLedgerPayload = await foreignLedger.json();
  const foreignRows = Array.isArray(foreignLedgerPayload) ? foreignLedgerPayload : foreignLedgerPayload.results;
  expect(foreignRows).toHaveLength(0);

  const logout = await request.post("/api/auth/logout/", {
    headers: await csrfHeader(request),
    data: {},
  });
  expect(logout.status()).toBe(200);

  await login(request, "live-e2e-no-permission", "Live-E2E-Denied-2026!");
  const denied = await request.post("/api/inventory/stock-movements/", {
    headers: await csrfHeader(request),
    data: {
      material: ownMaterial.id,
      movement_type: "opening",
      quantity: "1.000",
      reason: "Permission denial regression",
    },
  });
  expect(denied.status()).toBe(403);
});


test("authenticated live purchasing workflow completes PR to payment and posts accepted stock", async ({ request }) => {
  const identity = await login(request, "live-e2e-manager", "Live-E2E-Manager-2026!");
  expect(identity.username).toBe("live-e2e-manager");
  const me = await request.get("/api/auth/me/");
  expect(me.status()).toBe(200);
  const permissions = (await me.json()).permissions;
  for (const code of ["purchasing.supplier.view", "purchasing.request.create", "purchasing.request.submit", "purchasing.request.approve", "purchasing.order.create", "purchasing.invoice.create", "purchasing.receipt.create", "purchasing.receipt.post", "purchasing.payment.record"]) {
    expect(permissions).toContain(code);
  }

  const supplierResponse = await request.get("/api/purchasing/suppliers/");
  expect(supplierResponse.status()).toBe(200);
  const supplierPayload = await supplierResponse.json();
  const suppliers = Array.isArray(supplierPayload) ? supplierPayload : supplierPayload.results;
  const supplier = suppliers.find((item) => item.supplier_code === "LIVE-E2E-SUP");
  expect(supplier).toBeTruthy();

  const materialResponse = await request.get("/api/inventory/materials/");
  expect(materialResponse.status()).toBe(200);
  const materialPayload = await materialResponse.json();
  const materials = Array.isArray(materialPayload) ? materialPayload : materialPayload.results;
  const material = materials.find((item) => item.material_code === "LIVE-E2E-MAT-A");
  expect(material).toBeTruthy();

  const requestResponse = await request.post("/api/purchasing/requests/", {
    headers: await csrfHeader(request),
    data: {
      division: material.division,
      supplier: supplier.id,
      request_number: "LIVE-E2E-PR-001",
      notes: "Authenticated live purchasing workflow",
      lines: [{ material: material.id, quantity: "2.000", estimated_unit_rate: "100.0000" }],
    },
  });
  expect(requestResponse.status()).toBe(201, await requestResponse.text());
  const purchaseRequest = await requestResponse.json();

  const submitResponse = await request.post("/api/purchasing/requests/" + purchaseRequest.id + "/submit/", {
    headers: await csrfHeader(request), data: {},
  });
  expect(submitResponse.status()).toBe(200, await submitResponse.text());
  const managerLogout = await request.post("/api/auth/logout/", {
    headers: await csrfHeader(request), data: {},
  });
  expect(managerLogout.status()).toBe(200);
  const founderIdentity = await login(request, "live-e2e-founder", "Live-E2E-Founder-2026!");
  expect(founderIdentity.username).toBe("live-e2e-founder");
  const approveResponse = await request.post("/api/purchasing/requests/" + purchaseRequest.id + "/approve/", {
    headers: await csrfHeader(request), data: {},
  });
  expect(approveResponse.status()).toBe(200, await approveResponse.text());
  const orderResponse = await request.post("/api/purchasing/requests/" + purchaseRequest.id + "/convert-to-order/", {
    headers: await csrfHeader(request),
    data: {
      purchase_order_number: "LIVE-E2E-PO-001",
      lines: [{ request_line_id: purchaseRequest.lines[0].id, unit_rate: "110.0000" }],
    },
  });
  expect(orderResponse.status()).toBe(201, await orderResponse.text());
  const purchaseOrder = await orderResponse.json();
  expect(purchaseOrder.total_amount.startsWith("220.")).toBe(true);
  const founderLogout = await request.post("/api/auth/logout/", {
    headers: await csrfHeader(request), data: {},
  });
  expect(founderLogout.status()).toBe(200);
  await login(request, "live-e2e-manager", "Live-E2E-Manager-2026!");


  const invoiceResponse = await request.post("/api/purchasing/invoices/", {
    headers: await csrfHeader(request),
    data: {
      purchase_order: purchaseOrder.id,
      invoice_number: "LIVE-E2E-INV-001",
      invoice_date: "2026-12-16",
      total_amount: "220.00",
    },
  });
  expect(invoiceResponse.status()).toBe(201, await invoiceResponse.text());
  const invoice = await invoiceResponse.json();

  const receiptResponse = await request.post("/api/purchasing/goods-receipts/", {
    headers: await csrfHeader(request),
    data: {
      purchase_order: purchaseOrder.id,
      supplier_invoice: invoice.id,
      grn_number: "LIVE-E2E-GRN-001",
      received_date: "2026-12-16",
      lines: [{
        purchase_order_line: purchaseOrder.lines[0].id,
        received_quantity: "2.000",
        accepted_quantity: "1.500",
        rejected_quantity: "0.500",
        discrepancy_reason: "Rejected quantity in E2E fixture",
      }],
    },
  });
  expect(receiptResponse.status()).toBe(201, await receiptResponse.text());
  const receipt = await receiptResponse.json();
  const postResponse = await request.post("/api/purchasing/goods-receipts/" + receipt.id + "/post/", {
    headers: await csrfHeader(request), data: {},
  });
  expect(postResponse.status()).toBe(200, await postResponse.text());

  const movementsResponse = await request.get("/api/inventory/stock-movements/?material=" + material.id);
  expect(movementsResponse.status()).toBe(200);
  const movementPayload = await movementsResponse.json();
  const movements = Array.isArray(movementPayload) ? movementPayload : movementPayload.results;
  const receiptMovement = movements.find((item) => item.goods_receipt_note === receipt.id && item.movement_type === "purchase_receipt");
  expect(receiptMovement).toBeTruthy();
  expect(receiptMovement.quantity).toBe("1.500");

  const paymentResponse = await request.post("/api/purchasing/payments/", {
    headers: await csrfHeader(request),
    data: {
      supplier_invoice: invoice.id,
      payment_date: "2026-12-16",
      amount: "100.00",
      method: "bank",
      reference: "LIVE-E2E-PAY-001",
    },
  });
  expect(paymentResponse.status()).toBe(201, await paymentResponse.text());
  const invoicesResponse = await request.get("/api/purchasing/invoices/");
  expect(invoicesResponse.status()).toBe(200);
  const invoicePayload = await invoicesResponse.json();
  const invoices = Array.isArray(invoicePayload) ? invoicePayload : invoicePayload.results;
  const savedInvoice = invoices.find((item) => item.id === invoice.id);
  expect(savedInvoice.amount_paid).toBe("100.00");
  expect(savedInvoice.balance_due).toBe("120.00");
  expect(savedInvoice.payment_status).toBe("partially_paid");
});


test("authenticated live expense approval and rejection controls cashbook inclusion", async ({ request }) => {
  const manager = await login(request, "live-e2e-manager", "Live-E2E-Manager-2026!");
  expect(manager.username).toBe("live-e2e-manager");

  const materialsResponse = await request.get("/api/inventory/materials/");
  expect(materialsResponse.status()).toBe(200);
  const materialPayload = await materialsResponse.json();
  const materials = Array.isArray(materialPayload) ? materialPayload : materialPayload.results;
  const material = materials.find((item) => item.material_code === "LIVE-E2E-MAT-A");
  expect(material).toBeTruthy();

  const expensePayload = {
    division: material.division,
    expense_date: new Date().toISOString().slice(0, 10),
    category: "Live E2E",
    description: "Pending approval cashbook verification",
    amount: "45.00",
    payment_method: "cash",
    reference: "LIVE-E2E-EXP-APPROVE-001",
    notes: "Authenticated approval acceptance test",
  };
  expect(expensePayload.division).toBeTruthy();

  const pendingResponse = await request.post("/api/finance/expenses/", {
    headers: await csrfHeader(request),
    data: expensePayload,
  });
  expect(pendingResponse.status()).toBe(201, await pendingResponse.text());
  const pendingExpense = await pendingResponse.json();
  expect(pendingExpense.approval_status).toBe("pending");
  expect(pendingExpense.approval_required).toBe(true);

  const pendingCashbook = await request.get("/api/finance/cashbook/");
  expect(pendingCashbook.status()).toBe(200);
  const pendingEntries = (await pendingCashbook.json()).entries;
  expect(pendingEntries.some((entry) => entry.reference === expensePayload.reference)).toBe(false);

  const managerApproval = await request.post(
    `/api/finance/expenses/${pendingExpense.id}/approval/`,
    { headers: await csrfHeader(request), data: { decision: "approved", reason: "Manager must not approve" } },
  );
  expect(managerApproval.status()).toBe(400);

  await request.post("/api/auth/logout/", {
    headers: await csrfHeader(request), data: {},
  });
  await login(request, "live-e2e-founder", "Live-E2E-Founder-2026!");

  const approvedResponse = await request.post(
    `/api/finance/expenses/${pendingExpense.id}/approval/`,
    { headers: await csrfHeader(request), data: { decision: "approved", reason: "Founder approved verified expense" } },
  );
  expect(approvedResponse.status()).toBe(200, await approvedResponse.text());
  expect((await approvedResponse.json()).approval_status).toBe("approved");

  const approvedCashbook = await request.get("/api/finance/cashbook/");
  expect(approvedCashbook.status()).toBe(200);
  const approvedEntries = (await approvedCashbook.json()).entries;
  expect(approvedEntries.some((entry) => entry.reference === expensePayload.reference)).toBe(true);

  await request.post("/api/auth/logout/", { headers: await csrfHeader(request), data: {} });
  await login(request, "live-e2e-manager", "Live-E2E-Manager-2026!");
  const rejectedPendingResponse = await request.post("/api/finance/expenses/", {
    headers: await csrfHeader(request),
    data: { ...expensePayload, description: "Rejected expense cashbook verification", reference: "LIVE-E2E-EXP-REJECT-001" },
  });
  expect(rejectedPendingResponse.status()).toBe(201, await rejectedPendingResponse.text());
  const rejectedPending = await rejectedPendingResponse.json();
  expect(rejectedPending.approval_status).toBe("pending");

  await request.post("/api/auth/logout/", { headers: await csrfHeader(request), data: {} });
  await login(request, "live-e2e-founder", "Live-E2E-Founder-2026!");
  const rejectedResponse = await request.post(
    `/api/finance/expenses/${rejectedPending.id}/approval/`,
    { headers: await csrfHeader(request), data: { decision: "rejected", reason: "Founder rejected E2E expense" } },
  );
  expect(rejectedResponse.status()).toBe(200, await rejectedResponse.text());
  expect((await rejectedResponse.json()).approval_status).toBe("rejected");

  const finalCashbook = await request.get("/api/finance/cashbook/");
  expect(finalCashbook.status()).toBe(200);
  expect((await finalCashbook.json()).entries.some(
    (entry) => entry.reference === "LIVE-E2E-EXP-REJECT-001"
  )).toBe(false);
});
