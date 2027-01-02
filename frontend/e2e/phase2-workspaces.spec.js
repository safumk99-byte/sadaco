import { test, expect } from "@playwright/test";

async function signIn(page, context) {
  let signedIn = false;
  let postedExpense = null;
  let postedMaterial = null;
  let postedMovement = null;
  let inventoryMaterials = [];
  let inventoryMovements = [];
  let suppliers = [];
  let purchaseRequests = [];
  let purchaseOrders = [];
  let postedSupplier = null;
  let postedRequest = null;
  let postedOrder = null;
  let invoices = [];
  let receipts = [];
  let payments = [];
  let postedInvoice = null;
  let postedReceipt = null;
  let postedPayment = null;
  let postedQC = null;
  let postedDelivery = null;
  let deliveries = [];
  let qcInspections = [];
  let jobCards = [{ id: "job-e2e-1", job_number: "JOB-E2E-001", division: "division-1", stages: [
    { id: "stage-qc-e2e-1", stage_code: "final-assembly-qc", stage_name: "Final Assembly / QC", status: "completed" },
    { id: "stage-pack-e2e-1", stage_code: "packing-installation", stage_name: "Packing / Installation", status: "completed" },
    { id: "stage-polish-e2e-1", stage_code: "polishing-painting", stage_name: "Polishing / Painting", status: "completed" }
  ] }];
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
            "purchasing.receipt.post", "purchasing.payment.record", "production.qc.inspect", "production.delivery.manage", "production.stage.manage",
            "finance.cashbook.view", "finance.expense.record", "finance.expense.approve"
          ]
        })
      });
    }
    if (path === "/api/job-cards/" && request.method() === "GET") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(jobCards) });
    }
    if (path === "/api/files/upload/" && request.method() === "POST") {
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify({ id: "evidence-e2e-1", original_name: "inspection-evidence.jpg" }) });
    }
    const stageProgressMatch = path.match(/^\/api\/production-stages\/([^/]+)\/progress\/$/);
    if (stageProgressMatch && request.method() === "POST") {
      const payload = request.postDataJSON();
      jobCards = jobCards.map(job => ({ ...job, stages: job.stages.map(stage => stage.id === stageProgressMatch[1] ? { ...stage, status: payload.status } : stage) }));
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ status: payload.status }) });
    }
    if (path === "/api/production/qc-inspections/" && request.method() === "GET") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(qcInspections) });
    }
    if (path === "/api/production/qc-inspections/" && request.method() === "POST") {
      postedQC = request.postDataJSON();
      const failed = Object.values(postedQC.checklist_results).some(item => item.result === "failed");
      const created = { id: `qc-e2e-${qcInspections.length + 1}`, job_card: "job-e2e-1", job_number: "JOB-E2E-001", inspection_number: qcInspections.length + 1, status: failed ? "rework_required" : "passed", inspector_name: "Phase 2 Manager", inspected_at: new Date().toISOString(), defects: postedQC.defects || [], reinspection_number: postedQC.reinspection_of ? 1 : null };
      qcInspections = [...qcInspections, created];
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(created) });
    }
    if (path === "/api/production/deliveries/" && request.method() === "GET") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(deliveries) });
    }
    if (path === "/api/production/deliveries/" && request.method() === "POST") {
      postedDelivery = request.postDataJSON();
      const created = { id: "delivery-e2e-1", ...postedDelivery, job_card: "job-e2e-1", job_number: "JOB-E2E-001", order_number: "SO-E2E-001", division: "division-1", status: "ready", events: [], scheduled_at: null, assigned_staff_name: null };
      deliveries = [created];
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(created) });
    }
    const deliveryTransitionMatch = path.match(/^\/api\/production\/deliveries\/([^/]+)\/transition\/$/);
    if (deliveryTransitionMatch && request.method() === "POST") {
      const payload = request.postDataJSON();
      deliveries = deliveries.map(item => item.id === deliveryTransitionMatch[1] ? { ...item, status: payload.status, scheduled_at: payload.scheduled_at || item.scheduled_at, assigned_staff_name: payload.assigned_staff ? "Production Staff" : item.assigned_staff_name, events: [...item.events, { id: `event-${item.events.length + 1}`, occurred_at: new Date().toISOString(), actor_name: "Phase 2 Manager", to_status: payload.status, notes: payload.notes || payload.customer_confirmation || "" }] } : item);
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(deliveries[0]) });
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
    if (path === "/api/purchasing/suppliers/" && request.method() === "GET") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(suppliers) });
    }
    if (path === "/api/purchasing/suppliers/" && request.method() === "POST") {
      postedSupplier = request.postDataJSON();
      const created = { id: "supplier-e2e-1", ...postedSupplier, is_active: true };
      suppliers = [created];
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(created) });
    }
    if (path === "/api/purchasing/requests/" && request.method() === "GET") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(purchaseRequests) });
    }
    if (path === "/api/purchasing/requests/" && request.method() === "POST") {
      postedRequest = request.postDataJSON();
      const created = { id: "request-e2e-1", ...postedRequest, status: "draft", supplier_name: "E2E Board Supplier", estimated_total: 21250, lines: [{ id: "request-line-e2e-1", material_code: "E2E-PANEL", material_name: "E2E Test Panel", quantity: "25", estimated_unit_rate: "850" }] };
      purchaseRequests = [created];
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(created) });
    }
    const requestActionMatch = path.match(/^\/api\/purchasing\/requests\/([^/]+)\/(submit|approve)\/$/);
    if (requestActionMatch && request.method() === "POST") {
      const [, requestId, action] = requestActionMatch;
      purchaseRequests = purchaseRequests.map(item => item.id === requestId ? { ...item, status: action === "submit" ? "pending_approval" : "approved" } : item);
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(purchaseRequests[0]) });
    }
    const convertMatch = path.match(/^\/api\/purchasing\/requests\/([^/]+)\/convert-to-order\/$/);
    if (convertMatch && request.method() === "POST") {
      postedOrder = request.postDataJSON();
      const created = { id: "po-e2e-1", purchase_order_number: postedOrder.purchase_order_number, supplier_name: "E2E Board Supplier", order_date: postedOrder.order_date, expected_date: postedOrder.expected_date, total_amount: 21250, status: "issued", lines: [{ id: "po-line-e2e-1", material_code: "E2E-PANEL", quantity: "25" }] };
      purchaseOrders = [created];
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(created) });
    }
    if (path === "/api/purchasing/orders/" && request.method() === "GET") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(purchaseOrders) });
    }
    if (path === "/api/purchasing/invoices/" && request.method() === "GET") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(invoices) });
    }
    if (path === "/api/purchasing/invoices/" && request.method() === "POST") {
      postedInvoice = request.postDataJSON();
      const created = {
        id: "invoice-e2e-1", ...postedInvoice,
        purchase_order: "po-e2e-1", purchase_order_number: "PO-E2E-001",
        supplier: "supplier-e2e-1", supplier_name: "E2E Board Supplier",
        amount_paid: "0.00", balance_due: postedInvoice.total_amount,
        payment_status: "unpaid"
      };
      invoices = [created];
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(created) });
    }
    if (path === "/api/purchasing/goods-receipts/" && request.method() === "GET") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(receipts) });
    }
    if (path === "/api/purchasing/goods-receipts/" && request.method() === "POST") {
      postedReceipt = request.postDataJSON();
      const created = {
        id: "grn-e2e-1", ...postedReceipt, purchase_order: "po-e2e-1",
        purchase_order_number: "PO-E2E-001", supplier_invoice: "invoice-e2e-1",
        supplier_invoice_number: "INV-E2E-001", status: "draft",
        lines: postedReceipt.lines.map(line => ({
          ...line, id: "grn-line-e2e-1", material_code: "E2E-PANEL"
        }))
      };
      receipts = [created];
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(created) });
    }
    const postGrnMatch = path.match(/^\/api\/purchasing\/goods-receipts\/([^/]+)\/post\/$/);
    if (postGrnMatch && request.method() === "POST") {
      receipts = receipts.map(item => item.id === postGrnMatch[1] ? { ...item, status: "posted" } : item);
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(receipts[0]) });
    }
    if (path === "/api/purchasing/payments/" && request.method() === "GET") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(payments) });
    }
    if (path === "/api/purchasing/payments/" && request.method() === "POST") {
      postedPayment = request.postDataJSON();
      const paid = Number(postedPayment.amount);
      invoices = invoices.map(item => ({
        ...item,
        amount_paid: paid.toFixed(2),
        balance_due: (Number(item.total_amount) - paid).toFixed(2),
        payment_status: paid >= Number(item.total_amount) ? "paid" : "partially_paid"
      }));
      const created = {
        id: "payment-e2e-1", ...postedPayment, invoice_number: "INV-E2E-001",
        recorded_by_name: "Phase 2 Manager"
      };
      payments = [created];
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(created) });
    }
    if (path === "/api/finance/expenses/" && request.method() === "POST") {
      postedExpense = request.postDataJSON();
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify({
        id: "expense-e2e-1", ...postedExpense, approval_status: "pending"
      }) });
    }

    if (path === "/api/finance/account-statement-options/") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
        customers: [{ id: "customer-e2e-1", customer_code: "CUST-001", display_name: "E2E Customer" }],
        suppliers: [{ id: "supplier-e2e-1", supplier_code: "SUP-001", name: "E2E Supplier" }]
      }) });
    }
    if (path === "/api/finance/customer-statements/") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
        account_type: "customer", account: { id: "customer-e2e-1", code: "CUST-001", name: "E2E Customer" },
        opening_balance: null, opening_balance_status: "not_configured",
        brought_forward_balance: "500.00", period_debits: "1000.00", period_credits: "300.00",
        closing_balance: "1200.00", transaction_count: 2,
        transactions: [
          { date: "2026-12-05", transaction_type: "sales_order", reference: "SO-E2E-001", description: "Sales order", division_name: "SADACO Creatives", debit: "1000.00", credit: "0.00", balance: "1500.00" },
          { date: "2026-12-06", transaction_type: "receipt", reference: "SO-E2E-001", description: "Advance received (Cash)", division_name: "SADACO Creatives", debit: "0.00", credit: "300.00", balance: "1200.00" }
        ]
      }) });
    }
    if (path === "/api/finance/supplier-statements/") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
        account_type: "supplier", account: { id: "supplier-e2e-1", code: "SUP-001", name: "E2E Supplier" },
        opening_balance: null, opening_balance_status: "not_configured",
        brought_forward_balance: "800.00", period_debits: "0.00", period_credits: "250.00",
        closing_balance: "550.00", transaction_count: 1,
        transactions: [
          { date: "2026-12-06", transaction_type: "payment", reference: "PAY-E2E-001", description: "Supplier payment", division_name: "SADACO CNC", debit: "0.00", credit: "250.00", balance: "550.00" }
        ]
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
  return Object.assign(() => postedExpense, {
    material: () => postedMaterial, movement: () => postedMovement,
    supplier: () => postedSupplier, request: () => postedRequest, order: () => postedOrder,
    invoice: () => postedInvoice, receipt: () => postedReceipt, payment: () => postedPayment,
    qc: () => postedQC, delivery: () => postedDelivery
  });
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
  await page.getByRole("button", { name: "Suppliers", exact: true }).click();
  await page.getByRole("button", { name: /Add supplier/ }).click();
  const supplierForm = page.locator("form.create-form");
  await supplierForm.getByLabel("Division").selectOption("division-1");
  await supplierForm.getByLabel("Supplier code").fill("SUP-E2E-01");
  await supplierForm.getByLabel("Supplier name").fill("E2E Board Supplier");
  await supplierForm.getByRole("button", { name: "Save supplier" }).click();
  await expect.poll(() => getPostedExpense.supplier()).not.toBeNull();
  expect(getPostedExpense.supplier()).toMatchObject({ division: "division-1", supplier_code: "SUP-E2E-01", name: "E2E Board Supplier" });

  await page.getByRole("button", { name: "Purchase requests", exact: true }).click();
  await page.getByRole("button", { name: /New request/ }).click();
  const requestForm = page.locator("form.create-form");
  await requestForm.getByLabel("Division").selectOption("division-1");
  await requestForm.getByLabel("Supplier").selectOption("supplier-e2e-1");
  await requestForm.getByLabel("Request number").fill("PR-E2E-001");
  await requestForm.getByLabel("Material").selectOption("material-e2e-1");
  await requestForm.getByLabel("Quantity").fill("25");
  await requestForm.getByLabel("Estimated unit rate (optional)").fill("850");
  await requestForm.getByRole("button", { name: "Save draft request" }).click();
  await expect.poll(() => getPostedExpense.request()).not.toBeNull();
  expect(getPostedExpense.request()).toMatchObject({ division: "division-1", supplier: "supplier-e2e-1", request_number: "PR-E2E-001" });

  await page.getByRole("button", { name: "Submit", exact: true }).click();
  await expect(page.getByText("pending approval", { exact: false })).toBeVisible();
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await page.getByRole("button", { name: "Create PO", exact: true }).click();
  const poForm = page.locator("form.create-form");
  await poForm.getByLabel("Purchase order number").fill("PO-E2E-001");
  await poForm.getByLabel("Agreed unit rate (INR)").fill("850");
  await poForm.getByRole("button", { name: "Issue purchase order" }).click();
  await expect.poll(() => getPostedExpense.order()).not.toBeNull();
  expect(getPostedExpense.order()).toMatchObject({
    purchase_order_number: "PO-E2E-001",
    lines: [{ request_line_id: "request-line-e2e-1", unit_rate: "850" }]
  });

  await page.getByRole("button", { name: "Supplier invoices", exact: true }).click();
  await page.getByRole("button", { name: /Record invoice/ }).click();
  const invoiceForm = page.locator("form.create-form");
  await invoiceForm.getByLabel("Purchase order").selectOption("po-e2e-1");
  await invoiceForm.getByLabel("Invoice number").fill("INV-E2E-001");
  await invoiceForm.getByLabel("Invoice total (INR)").fill("21250");
  await invoiceForm.getByRole("button", { name: "Record invoice" }).click();
  await expect.poll(() => getPostedExpense.invoice()).not.toBeNull();
  expect(getPostedExpense.invoice()).toMatchObject({
    purchase_order: "po-e2e-1", invoice_number: "INV-E2E-001", total_amount: "21250"
  });

  await page.getByRole("button", { name: "Goods receipts", exact: true }).click();
  await page.getByRole("button", { name: /Create GRN/ }).click();
  const grnForm = page.locator("form.create-form");
  await grnForm.getByLabel("Purchase order").selectOption("po-e2e-1");
  await grnForm.getByLabel("Supplier invoice").selectOption("invoice-e2e-1");
  await grnForm.getByLabel("GRN number").fill("GRN-E2E-001");
  await grnForm.getByLabel("Received quantity").fill("25");
  await grnForm.getByLabel("Accepted quantity").fill("24");
  await grnForm.getByLabel("Rejected quantity").fill("1");
  await grnForm.getByLabel("Discrepancy reason").fill("One sheet damaged");
  await grnForm.getByRole("button", { name: "Save draft GRN" }).click();
  await expect.poll(() => getPostedExpense.receipt()).not.toBeNull();
  expect(getPostedExpense.receipt()).toMatchObject({
    purchase_order: "po-e2e-1", supplier_invoice: "invoice-e2e-1",
    grn_number: "GRN-E2E-001",
    lines: [{ received_quantity: "25", accepted_quantity: "24", rejected_quantity: "1" }]
  });
  await page.getByRole("button", { name: "Post to stock" }).click();
  await expect(page.getByText("posted", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Payments", exact: true }).click();
  await page.getByRole("button", { name: /Record payment/ }).click();
  const paymentForm = page.locator("form.create-form");
  await paymentForm.getByLabel("Supplier invoice").selectOption("invoice-e2e-1");
  await paymentForm.getByLabel("Amount (INR)").fill("1000");
  await paymentForm.getByLabel("Method").selectOption("bank");
  await paymentForm.getByLabel("Transaction reference").fill("UTR-E2E-001");
  await paymentForm.getByRole("button", { name: "Record payment" }).click();
  await expect.poll(() => getPostedExpense.payment()).not.toBeNull();
  expect(getPostedExpense.payment()).toMatchObject({
    supplier_invoice: "invoice-e2e-1", amount: "1000", method: "bank",
    reference: "UTR-E2E-001"
  });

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


test("QC evidence and delivery-to-installation lifecycle can be completed from the UI", async ({ page, context }) => {
  const getters = await signIn(page, context);
  await page.locator("button.nav-item").filter({ hasText: "Quality control" }).click();
  await expect(page.locator("h1")).toHaveText("Quality control");
  await page.getByLabel("Job card").selectOption("job-e2e-1");

  for (const label of [
    "Design conformity", "Measurements", "Cutting quality", "Assembly",
    "Sticking / bonding", "Polishing", "Finishing", "Colour consistency",
    "Electrical / LED", "Overall appearance", "Packing readiness"
  ]) {
    await page.locator(".qc-check-row").filter({ hasText: label }).locator("select").selectOption(label === "Polishing" ? "failed" : "passed");
  }
  await page.getByRole("button", { name: /Add defect/ }).click();
  await page.getByLabel("Checklist item").selectOption("polishing");
  await page.getByLabel("Defect type").fill("Uneven surface finish");
  await page.getByLabel("Severity").selectOption("major");
  await page.getByLabel("Rework stage").selectOption("stage-polish-e2e-1");
  await page.getByLabel("Assign to").selectOption("staff-1");
  await page.getByLabel("Description").fill("Visible uneven finish requires correction.");
  await page.getByLabel("Inspection photo / evidence (required)").setInputFiles({
    name: "qc-failed-evidence.jpg", mimeType: "image/jpeg", buffer: Buffer.from("e2e-qc-failed-evidence")
  });
  await page.getByRole("button", { name: "Save QC inspection" }).click();
  await expect.poll(() => getters.qc()).not.toBeNull();
  expect(getters.qc()).toMatchObject({
    job_card: "job-e2e-1",
    evidence_file: "evidence-e2e-1",
    defects: [{ checklist_item: "polishing", severity: "major", rework_stage: "stage-polish-e2e-1", assigned_to: "staff-1" }]
  });

  await page.locator("button.nav-item").filter({ hasText: "Production management" }).click();
  await expect(page.locator("h1")).toHaveText("Production management");
  await page.getByRole("button", { name: "Manage production" }).click();
  const polishingStage = page.locator(".revision-row").filter({ hasText: "Polishing / Painting" });
  await polishingStage.locator("select").selectOption("completed");
  await polishingStage.getByPlaceholder("Progress note").fill("Rework completed and checked by production.");
  await polishingStage.getByRole("button", { name: "Report progress" }).click();

  await page.locator("button.nav-item").filter({ hasText: "Quality control" }).click();
  await page.getByLabel("Job card").selectOption("job-e2e-1");
  await page.getByLabel("Re-inspection of").selectOption("qc-e2e-1");
  for (const label of [
    "Design conformity", "Measurements", "Cutting quality", "Assembly",
    "Sticking / bonding", "Polishing", "Finishing", "Colour consistency",
    "Electrical / LED", "Overall appearance", "Packing readiness"
  ]) {
    await page.locator(".qc-check-row").filter({ hasText: label }).locator("select").selectOption("passed");
  }
  await page.getByLabel("Inspection photo / evidence (required)").setInputFiles({
    name: "qc-reinspection-evidence.jpg", mimeType: "image/jpeg", buffer: Buffer.from("e2e-qc-reinspection-evidence")
  });
  await page.getByRole("button", { name: "Save QC inspection" }).click();
  await expect.poll(() => getters.qc()).toMatchObject({
    reinspection_of: "qc-e2e-1",
    evidence_file: "evidence-e2e-1",
    checklist_results: { polishing: { result: "passed" } }
  });
  await expect(page.getByText("passed", { exact: true })).toBeVisible();

  await page.locator("button.nav-item").filter({ hasText: "Delivery & installation" }).click();
  await expect(page.locator("h1")).toHaveText("Delivery & installation");
  await page.getByRole("button", { name: /Create delivery/ }).click();
  await page.getByLabel("Production job").selectOption("job-e2e-1");
  await page.getByLabel("Contact name").fill("E2E Customer");
  await page.getByLabel("Contact phone").fill("9000000000");
  await page.getByLabel("Delivery address").fill("SADACO E2E Test Address");
  await page.getByLabel("Installation required").check();
  await page.getByRole("button", { name: "Create delivery record" }).click();
  await expect.poll(() => getters.delivery()).not.toBeNull();
  expect(getters.delivery()).toMatchObject({
    job_card: "job-e2e-1",
    contact_name: "E2E Customer",
    contact_phone: "9000000000",
    installation_required: true
  });

  await page.getByLabel("Delivery schedule").fill("2026-12-16T10:00");
  await page.getByLabel("Delivery staff").selectOption("staff-1");
  await page.getByRole("button", { name: "Schedule" }).click();
  await expect(page.getByText("scheduled", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Dispatch" }).click();
  await expect(page.getByText("out for delivery", { exact: true })).toBeVisible();

  await page.getByLabel("Delivery or installation evidence").setInputFiles({
    name: "delivery-evidence.jpg", mimeType: "image/jpeg", buffer: Buffer.from("e2e-delivery-evidence")
  });
  await page.getByLabel("Customer delivery confirmation").fill("Received by E2E Customer");
  await page.getByRole("button", { name: "Mark delivered" }).click();
  await expect(page.getByText("delivered", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Installation pending" }).click();
  await expect(page.getByText("installation pending", { exact: true })).toBeVisible();

  await page.getByLabel("Delivery or installation evidence").setInputFiles({
    name: "installation-evidence.jpg", mimeType: "image/jpeg", buffer: Buffer.from("e2e-installation-evidence")
  });
  await page.getByLabel("Installation confirmation").fill("Installation accepted by E2E Customer");
  await page.getByRole("button", { name: "Complete installation" }).click();
  await expect(page.getByText("installation completed", { exact: true })).toBeVisible();
});


test("Finance workspace displays customer and supplier account statements", async ({ page, context }) => {
  await signIn(page, context);
  await page.locator("button.nav-item").filter({ hasText: "Accounts & finance" }).click();
  await expect(page.locator("h1")).toHaveText("Accounts & finance");

  const customerPanel = page.locator(".panel").filter({ has: page.getByRole("heading", { name: "Customer account statement" }) });
  await customerPanel.getByLabel("Customer").selectOption("customer-e2e-1");
  await customerPanel.getByRole("button", { name: "View customer statement" }).click();
  await expect(customerPanel.getByText("E2E Customer · Opening balance: Not configured", { exact: false })).toBeVisible();
  await expect(customerPanel.getByText("SO-E2E-001", { exact: true }).first()).toBeVisible();
  await expect(customerPanel.getByText("₹1,200.00", { exact: true }).first()).toBeVisible();

  const supplierPanel = page.locator(".panel").filter({ has: page.getByRole("heading", { name: "Supplier account statement" }) });
  await supplierPanel.getByLabel("Supplier").selectOption("supplier-e2e-1");
  await supplierPanel.getByRole("button", { name: "View supplier statement" }).click();
  await expect(supplierPanel.getByText("E2E Supplier · Opening balance: Not configured", { exact: false })).toBeVisible();
  await expect(supplierPanel.getByText("PAY-E2E-001")).toBeVisible();
  await expect(supplierPanel.getByText("₹550.00", { exact: true }).first()).toBeVisible();
});
