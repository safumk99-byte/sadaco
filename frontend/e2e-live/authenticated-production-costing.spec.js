import { test, expect } from "@playwright/test";

async function csrf(request) {
  const response = await request.get("/api/auth/csrf/");
  expect(response.status()).toBe(200);
  const state = await request.storageState();
  const cookie = state.cookies.find((item) => item.name === "csrftoken");
  expect(cookie?.value).toBeTruthy();
  return { "X-CSRFToken": cookie.value };
}

async function login(request, username, password) {
  const response = await request.post("/api/auth/login/", {
    headers: await csrf(request),
    data: { username, password },
  });
  expect(response.status()).toBe(200, await response.text());
  return response.json();
}

test("authenticated design approval and machine costing workflow", async ({ request }) => {
  const founder = await login(request, "live-e2e-founder", ["Live-E2E", "Founder", "2026!"].join("-"));
  expect(founder.roles).toContain("founder");
  const ordersResponse = await request.get("/api/sales-orders/");
  expect(ordersResponse.status()).toBe(200);
  const orderPayload = await ordersResponse.json();
  const orders = Array.isArray(orderPayload) ? orderPayload : orderPayload.results;
  const order = orders.find((row) => row.order_number === "LIVE-E2E-COSTING-GP");
  expect(order).toBeTruthy();
  const optionsResponse = await request.get("/api/crm-form-options/");
  expect(optionsResponse.status()).toBe(200);
  const options = await optionsResponse.json();
  const department = options.departments.find((row) => row.name === "Live E2E Costing CNC");
  expect(department).toBeTruthy();

  const designResponse = await request.post("/api/design-records/", {
    headers: await csrf(request),
    data: { sales_order: order.id, title: "Authenticated costing acceptance design", instructions: "CI fixture." },
  });
  expect(designResponse.status()).toBe(201, await designResponse.text());
  const design = await designResponse.json();
  const revisionResponse = await request.post("/api/design-revisions/", {
    headers: await csrf(request),
    data: { design_record: design.id, dimensions: { width_mm: 1200, height_mm: 800 }, change_summary: "Initial CI revision" },
  });
  expect(revisionResponse.status()).toBe(201, await revisionResponse.text());
  const revision = await revisionResponse.json();
  const submitResponse = await request.post(`/api/design-revisions/${revision.id}/submit/`, {
    headers: await csrf(request), data: {},
  });
  expect(submitResponse.status()).toBe(200, await submitResponse.text());
  for (const reviewer_type of ["customer", "manager"]) {
    const approval = await request.post(`/api/design-revisions/${revision.id}/approval/`, {
      headers: await csrf(request),
      data: { reviewer_type, decision: "approved", comments: "CI acceptance workflow approval." },
    });
    expect(approval.status()).toBe(201, await approval.text());
  }
  const locked = await request.get(`/api/design-revisions/${revision.id}/`);
  expect(locked.status()).toBe(200);
  const approved = await locked.json();
  expect(approved.status).toBe("approved");
  expect(approved.locked_at).toBeTruthy();

  const jobResponse = await request.post("/api/job-cards/", {
    headers: await csrf(request),
    data: {
      job_number: `LIVE-COST-${Date.now()}`, sales_order: order.id,
      approved_design_revision: revision.id, division: order.division,
      department: department.id, requirements: "Authenticated costing acceptance.",
    },
  });
  expect(jobResponse.status()).toBe(201, await jobResponse.text());
  const job = await jobResponse.json();
  expect(job.stages).toHaveLength(8);

  const initialTemplateResponse = await request.post("/api/finance/job-costing-templates/", {
    headers: await csrf(request),
    data: {
      division: order.division,
      name: "Live costing template " + Date.now(),
      product_type: "CNC cabinet",
      template_lines: [
        { cost_type: "material", description: "Board material", planned_quantity: "2", planned_unit: "sheet" },
        { cost_type: "cnc", description: "CNC operation", planned_minutes: "30" },
      ],
    },
  });
  expect(initialTemplateResponse.status()).toBe(201, await initialTemplateResponse.text());
  const initialTemplate = await initialTemplateResponse.json();
  const initialAppliedTemplate = await request.post("/api/job-cards/" + job.id + "/costing/apply-template/", {
    headers: await csrf(request),
    data: { template_id: initialTemplate.id, line_amounts: [
      { line_index: 0, amount: "200" },
      { line_index: 1, amount: "75" },
    ] },
  });
  expect(initialAppliedTemplate.status()).toBe(201, await initialAppliedTemplate.text());
  const initialApplied = await initialAppliedTemplate.json();
  expect(initialApplied.template_id).toBe(initialTemplate.id);
  expect(initialApplied.job_card_id).toBe(job.id);
  expect(initialApplied.created_count).toBe(2);
  expect(initialApplied.estimates.map((row) => Number(row.amount))).toEqual([200, 75]);

  // Exercise the live stock-to-job-cost chain, including physical reconciliation.
  const materialsResponse = await request.get("/api/inventory/materials/");
  expect(materialsResponse.status()).toBe(200);
  const materialPayload = await materialsResponse.json();
  const materials = Array.isArray(materialPayload) ? materialPayload : materialPayload.results;
  const material = materials.find((row) => row.material_code === "LIVE-E2E-COST-MAT");
  expect(material).toBeTruthy();

  // Begin with an authenticated purchase request and receive its accepted
  // goods into the stock ledger. The job below consumes this exact receipt.
  const supplierResponse = await request.get("/api/purchasing/suppliers/");
  expect(supplierResponse.status()).toBe(200);
  const supplierPayload = await supplierResponse.json();
  const suppliers = Array.isArray(supplierPayload) ? supplierPayload : supplierPayload.results;
  const supplier = suppliers.find((row) => row.supplier_code === "LIVE-E2E-COST-SUP");
  expect(supplier).toBeTruthy();

  await request.post("/api/auth/logout/", { headers: await csrf(request), data: {} });
  const manager = await login(request, "live-e2e-manager", "Live-E2E-Manager-2026!");
  expect(manager.username).toBe("live-e2e-manager");
  const purchaseRequestResponse = await request.post("/api/purchasing/requests/", {
    headers: await csrf(request),
    data: {
      division: order.division,
      supplier: supplier.id,
      request_number: `LIVE-COST-PR-${Date.now()}`,
      notes: "End-to-end purchasing to job costing acceptance.",
      lines: [{ material: material.id, quantity: "2.000", estimated_unit_rate: "100.0000" }],
    },
  });
  expect(purchaseRequestResponse.status()).toBe(201, await purchaseRequestResponse.text());
  const purchaseRequest = await purchaseRequestResponse.json();
  const submitRequest = await request.post(
    `/api/purchasing/requests/${purchaseRequest.id}/submit/`,
    { headers: await csrf(request), data: {} },
  );
  expect(submitRequest.status()).toBe(200, await submitRequest.text());

  await request.post("/api/auth/logout/", { headers: await csrf(request), data: {} });
  await login(request, "live-e2e-founder", "Live-E2E-Founder-2026!");
  const approveRequest = await request.post(
    `/api/purchasing/requests/${purchaseRequest.id}/approve/`,
    { headers: await csrf(request), data: {} },
  );
  expect(approveRequest.status()).toBe(200, await approveRequest.text());
  const purchaseOrderResponse = await request.post(
    `/api/purchasing/requests/${purchaseRequest.id}/convert-to-order/`,
    {
      headers: await csrf(request),
      data: {
        purchase_order_number: `LIVE-COST-PO-${Date.now()}`,
        lines: [{ request_line_id: purchaseRequest.lines[0].id, unit_rate: "100.0000" }],
      },
    },
  );
  expect(purchaseOrderResponse.status()).toBe(201, await purchaseOrderResponse.text());
  const purchaseOrder = await purchaseOrderResponse.json();
  expect(purchaseOrder.total_amount.startsWith("200.")).toBe(true);

  await request.post("/api/auth/logout/", { headers: await csrf(request), data: {} });
  await login(request, "live-e2e-manager", "Live-E2E-Manager-2026!");
  const invoiceResponse = await request.post("/api/purchasing/invoices/", {
    headers: await csrf(request),
    data: {
      purchase_order: purchaseOrder.id,
      invoice_number: `LIVE-COST-INV-${Date.now()}`,
      invoice_date: new Date().toISOString().slice(0, 10),
      total_amount: "200.00",
    },
  });
  expect(invoiceResponse.status()).toBe(201, await invoiceResponse.text());
  const invoice = await invoiceResponse.json();
  const receiptResponse = await request.post("/api/purchasing/goods-receipts/", {
    headers: await csrf(request),
    data: {
      purchase_order: purchaseOrder.id,
      supplier_invoice: invoice.id,
      grn_number: `LIVE-COST-GRN-${Date.now()}`,
      received_date: new Date().toISOString().slice(0, 10),
      lines: [{
        purchase_order_line: purchaseOrder.lines[0].id,
        received_quantity: "2.000",
        accepted_quantity: "2.000",
        rejected_quantity: "0.000",
      }],
    },
  });
  expect(receiptResponse.status()).toBe(201, await receiptResponse.text());
  const receipt = await receiptResponse.json();
  const postReceipt = await request.post(
    `/api/purchasing/goods-receipts/${receipt.id}/post/`,
    { headers: await csrf(request), data: {} },
  );
  expect(postReceipt.status()).toBe(200, await postReceipt.text());
  const stockAfterReceiptResponse = await request.get(
    `/api/inventory/stock-movements/?material=${material.id}`,
  );
  expect(stockAfterReceiptResponse.status()).toBe(200);
  const stockAfterReceiptPayload = await stockAfterReceiptResponse.json();
  const stockAfterReceipt = Array.isArray(stockAfterReceiptPayload)
    ? stockAfterReceiptPayload : stockAfterReceiptPayload.results;
  const receiptMovement = stockAfterReceipt.find(
    (row) => row.goods_receipt_note === receipt.id && row.movement_type === "purchase_receipt",
  );
  expect(receiptMovement).toBeTruthy();
  expect(receiptMovement.quantity).toBe("2.000");
  expect(receiptMovement.unit_rate).toBe("100.0000");

  await request.post("/api/auth/logout/", { headers: await csrf(request), data: {} });
  await login(request, "live-e2e-founder", ["Live-E2E", "Founder", "2026!"].join("-"));

  const issueResponse = await request.post("/api/inventory/stock-movements/", {
    headers: await csrf(request),
    data: {
      material: material.id, movement_type: "job_issue", quantity: "2.000",
      job_card: job.id, reference: "LIVE-COST-JOB-ISSUE",
    },
  });
  expect(issueResponse.status()).toBe(201, await issueResponse.text());
  const issue = await issueResponse.json();

  const materialLineResponse = await request.post(`/api/job-cards/${job.id}/materials/`, {
    headers: await csrf(request),
    data: {
      line_number: 1, material_name: material.name, brand: material.brand || "",
      specification: material.thickness_specification || "",
      inventory_material: material.id, source_issue: issue.id,
      unit: material.unit, planned_quantity: "2.000",
      estimated_area_sq_ft: "64.0000", layout_notes: "Live E2E material reconciliation",
    },
  });
  expect(materialLineResponse.status()).toBe(201, await materialLineResponse.text());
  const materialLine = await materialLineResponse.json();

  const actualUsageResponse = await request.patch(
    `/api/job-cards/${job.id}/materials/${materialLine.id}/`,
    { headers: await csrf(request), data: { actual_quantity: "1.500" } },
  );
  expect(actualUsageResponse.status()).toBe(200, await actualUsageResponse.text());

  const wastageResponse = await request.post("/api/inventory/stock-movements/", {
    headers: await csrf(request),
    data: {
      material: material.id, movement_type: "wastage", quantity: "0.250",
      job_card: job.id, source_issue: issue.id, reason: "Recorded unusable waste",
    },
  });
  expect(wastageResponse.status()).toBe(201, await wastageResponse.text());

  const offcutResponse = await request.post("/api/inventory/offcuts/", {
    headers: await csrf(request),
    data: {
      material: material.id, offcut_code: `LIVE-COST-OFFCUT-${Date.now()}`,
      width_mm: "300.000", height_mm: "200.000", usable_area_sq_mm: "50000.000",
      quantity: "0.250", source_job_card: job.id, source_issue: issue.id,
      storage_location: "Live E2E reusable rack",
    },
  });
  expect(offcutResponse.status()).toBe(201, await offcutResponse.text());

  const reconciledLinesResponse = await request.get(`/api/job-cards/${job.id}/materials/`);
  expect(reconciledLinesResponse.status()).toBe(200, await reconciledLinesResponse.text());
  const reconciledLines = await reconciledLinesResponse.json();
  expect(reconciledLines[0]).toMatchObject({
    actual_quantity: "1.500", issued_quantity: "2.000",
    recorded_wastage_quantity: "0.250", reusable_offcut_quantity: "0.250",
    issue_reconciliation_status: "balanced",
    actual_consumption_cost: "150.0000", recorded_wastage_cost: "25.0000",
    reusable_offcut_credit: "25.0000", unallocated_issue_value: "0.0000",
  });
  const overAllocatedUsage = await request.patch(
    `/api/job-cards/${job.id}/materials/${materialLine.id}/`,
    { headers: await csrf(request), data: { actual_quantity: "1.600" } },
  );
  expect(overAllocatedUsage.status()).toBe(400);

  const seededResponse = await request.post("/api/production/machine-rates/seed-supplied/", {
    headers: await csrf(request), data: { division: order.division },
  });
  expect(seededResponse.status()).toBe(200, await seededResponse.text());
  const seeded = await seededResponse.json();
  expect(seeded.created_rates + seeded.existing_rates).toBe(5);

  const costingUrl = `/api/job-cards/${job.id}/costing/`;
  const templateResponse = await request.post("/api/finance/job-costing-templates/", {
    headers: await csrf(request),
    data: {
      division: order.division,
      name: `Live applied template ${Date.now()}`,
      product_type: "CNC acceptance",
      description: "Template application must require verified job amounts.",
      template_lines: [
        { cost_type: "material", description: "Template board", planned_quantity: "2", planned_unit: "sheet" },
        { cost_type: "cnc", description: "Template CNC", planned_area_sq_ft: "12" },
      ],
    },
  });
  expect(templateResponse.status()).toBe(201, await templateResponse.text());
  const template = await templateResponse.json();
  const missingTemplateAmounts = await request.post(`/api/job-cards/${job.id}/costing/apply-template/`, {
    headers: await csrf(request), data: { template_id: template.id, line_amounts: [] },
  });
  expect(missingTemplateAmounts.status()).toBe(400);
  const appliedTemplate = await request.post(`/api/job-cards/${job.id}/costing/apply-template/`, {
    headers: await csrf(request),
    data: {
      template_id: template.id,
      line_amounts: [
        { line_index: 0, amount: "200.00" },
        { line_index: 1, amount: "120.00" },
      ],
    },
  });
  expect(appliedTemplate.status()).toBe(201, await appliedTemplate.text());
  const applied = await appliedTemplate.json();
  expect(applied).toMatchObject({
    template_id: template.id, job_card_id: job.id,
    estimate_revision: 2, created_count: 2,
  });
  expect(applied.estimates.map((row) => row.cost_type)).toEqual(["material", "cnc"]);
  expect(applied.estimates.map((row) => row.amount)).toEqual(["200.00", "120.00"]);
  expect(applied.estimates[0].planned_quantity).toBe("2.0000");
  expect(applied.estimates[1].planned_area_sq_ft).toBe("12.0000");

  // A template owned by another division must not be applicable to this job.
  const divisionsResponse = await request.get("/api/crm-form-options/");
  expect(divisionsResponse.status()).toBe(200, await divisionsResponse.text());
  const divisionsPayload = await divisionsResponse.json();
  const divisions = divisionsPayload.divisions;
  const foreignDivision = divisions.find((row) => row.code === "LIVE-E2E-B");
  expect(foreignDivision).toBeTruthy();
  const foreignTemplateResponse = await request.post("/api/finance/job-costing-templates/", {
    headers: await csrf(request),
    data: {
      division: foreignDivision.id,
      name: `Foreign division template ${Date.now()}`,
      product_type: "Cross-division isolation",
      description: "Must not be applied to a job in another division.",
      template_lines: [{ cost_type: "material", description: "Foreign material" }],
    },
  });
  expect(foreignTemplateResponse.status()).toBe(201, await foreignTemplateResponse.text());
  const foreignTemplate = await foreignTemplateResponse.json();
  const crossDivisionTemplateApply = await request.post(`/api/job-cards/${job.id}/costing/apply-template/`, {
    headers: await csrf(request),
    data: { template_id: foreignTemplate.id, line_amounts: [{ line_index: 0, amount: "1.00" }] },
  });
  expect(crossDivisionTemplateApply.status()).toBe(404);

  const deactivateTemplate = await request.patch("/api/finance/job-costing-templates/", {
    headers: await csrf(request),
    data: { id: template.id, is_active: false },
  });
  expect(deactivateTemplate.status()).toBe(200, await deactivateTemplate.text());
  const inactiveTemplateApply = await request.post(`/api/job-cards/${job.id}/costing/apply-template/`, {
    headers: await csrf(request),
    data: { template_id: template.id, line_amounts: [{ line_index: 0, amount: "200" }, { line_index: 1, amount: "120" }] },
  });
  expect(inactiveTemplateApply.status()).toBe(404);
  const invalidCnc = await request.post("/api/production/machine-operations/", {
    headers: await csrf(request),
    data: {
      job_card: job.id, operation_type: "cnc", area_sq_ft: "2",
      material_name: "Unconfigured Material", thickness_specification: "99 mm",
      description: "Unconfigured rate must not be accepted",
    },
  });
  expect(invalidCnc.status()).toBe(400);

  const operations = [
    { operation_type: "laser_cutting", duration_minutes: "5", description: "Acceptance laser cutting" },
    { operation_type: "laser_engraving", duration_minutes: "4", description: "Acceptance laser engraving" },
    { operation_type: "cnc", area_sq_ft: "2", material_name: "Multy Wood", thickness_specification: "8 mm", description: "Acceptance CNC" },
  ];
  const operationCosts = [];
  for (const operation of operations) {
    const response = await request.post("/api/production/machine-operations/", {
      headers: await csrf(request), data: { job_card: job.id, ...operation },
    });
    expect(response.status()).toBe(201, await response.text());
    const row = await response.json();
    operationCosts.push(row.total_cost);
  }
  expect(operationCosts).toEqual(["100.0000", "100.0000", "120.0000"]);

  const estimates = [
    ["laser_cutting", "110.00"], ["laser_engraving", "110.00"], ["cnc", "130.00"],
    ["consumables", "15.00"], ["finishing", "25.00"], ["overhead", "35.00"],
    ["packing", "45.00"], ["delivery", "55.00"], ["installation", "65.00"], ["other", "75.00"],
  ];
  for (const [cost_type, amount] of estimates) {
    const response = await request.post(costingUrl, {
      headers: await csrf(request),
      data: { record_type: "estimate", cost_type, description: `Estimate ${cost_type}`, amount, revision: 1 },
    });
    expect(response.status()).toBe(200, await response.text());
  }

  const actuals = [
    ["consumables", "10.00"], ["finishing", "20.00"], ["overhead", "30.00"],
    ["packing", "40.00"], ["delivery", "50.00"], ["installation", "60.00"], ["other", "70.00"],
  ];
  for (const [cost_type, amount] of actuals) {
    const response = await request.post(costingUrl, {
      headers: await csrf(request),
      data: { record_type: "actual", cost_type, description: `Actual ${cost_type}`, amount },
    });
    expect(response.status()).toBe(200, await response.text());
  }

  const labourRateResponse = await request.post("/api/finance/job-labour-rates/", {
    headers: await csrf(request),
    data: {
      division: order.division, staff: null, hourly_rate: "120.0000",
      effective_from: new Date().toISOString().slice(0, 10),
      notes: "Explicit test-only division fallback rate for authenticated E2E.",
    },
  });
  expect(labourRateResponse.status()).toBe(201, await labourRateResponse.text());

  const timerStartResponse = await request.post("/api/work-time/start/", {
    headers: await csrf(request),
    data: { job_card: job.id, work_description: "Authenticated labour snapshot E2E" },
  });
  expect(timerStartResponse.status()).toBe(201, await timerStartResponse.text());
  const timer = await timerStartResponse.json();
  await new Promise((resolve) => setTimeout(resolve, 1200));
  const timerStopResponse = await request.post(`/api/work-time/${timer.id}/stop/`, {
    headers: await csrf(request), data: {},
  });
  expect(timerStopResponse.status()).toBe(200, await timerStopResponse.text());

  const labourSnapshotResponse = await request.get(costingUrl);
  expect(labourSnapshotResponse.status()).toBe(200, await labourSnapshotResponse.text());
  const labourSnapshot = await labourSnapshotResponse.json();
  expect(labourSnapshot.labour.entry_count).toBe(1);
  expect(labourSnapshot.labour.open_timers).toBe(0);
  expect(Number(labourSnapshot.labour.cost)).toBeGreaterThan(0);
  expect(labourSnapshot.labour.missing_rate_count).toBe(0);

  const beforeCloseResponse = await request.get(costingUrl);
  expect(beforeCloseResponse.status()).toBe(200, await beforeCloseResponse.text());
  const beforeClose = await beforeCloseResponse.json();
  expect(beforeClose.machine).toMatchObject({ cost: "320.0000", operation_count: 3 });
  expect(beforeClose.additional.cost).toBe("280.0000");
  expect(beforeClose.estimated_cost).toBe("985.0000");
  expect(beforeClose.cost_status).toBe("incomplete");
  expect(Number(beforeClose.material.cost)).toBeCloseTo(150, 4);
  expect(Number(beforeClose.wastage.cost)).toBeCloseTo(25, 4);

  const closeResponse = await request.post(costingUrl, {
    headers: await csrf(request), data: { record_type: "close", notes: "CI acceptance costing review." },
  });
  expect(closeResponse.status()).toBe(200, await closeResponse.text());
  const closed = await closeResponse.json();
  expect(closed.closure.closed).toBe(true);
  expect(closed.cost_status).toBe("complete");
  const expectedActual = 775 + Number(labourSnapshot.labour.cost);
  const expectedVariance = expectedActual - 985;
  expect(Math.abs(Number(closed.actual_cost) - expectedActual)).toBeLessThan(0.0001);
  expect(Math.abs(Number(closed.cost_variance) - expectedVariance)).toBeLessThan(0.0001);
  expect(Math.abs(Number(closed.labour.cost) - Number(labourSnapshot.labour.cost))).toBeLessThan(0.0001);
  expect(closed.cost_variance_status).toBe("available");
  const closedJobTemplateApply = await request.post(`/api/job-cards/${job.id}/costing/apply-template/`, {
    headers: await csrf(request),
    data: { template_id: template.id, line_amounts: [{ line_index: 0, amount: "200" }, { line_index: 1, amount: "120" }] },
  });
  expect(closedJobTemplateApply.status()).toBe(400);
  expect(closed.machine.cost).toBe("320.0000");
  expect(closed.additional.cost).toBe("280.0000");
  expect(Number(closed.material.cost)).toBeCloseTo(150, 4);
  expect(Number(closed.wastage.cost)).toBeCloseTo(25, 4);

  // Verify completed job cost flows into the Founder-approved department
  // revenue allocation and management gross-profit report.
  const allocationResponse = await request.post(
    `/api/sales-orders/${order.id}/department-revenue-allocation/`,
    {
      headers: await csrf(request),
      data: {
        allocations: [{ department: department.id, amount: order.grand_total }],
        reason: "Authenticated completed-job gross-profit acceptance.",
      },
    },
  );
  expect(allocationResponse.status()).toBe(201, await allocationResponse.text());
  expect(await allocationResponse.json()).toMatchObject({
    status: "allocated", allocated_total: "1000.00",
  });

  const profitabilityResponse = await request.get("/api/finance/reports/");
  expect(profitabilityResponse.status()).toBe(200, await profitabilityResponse.text());
  const profitability = await profitabilityResponse.json();
  const departmentProfit = profitability.department_profitability.find(
    (row) => row.department_id === department.id,
  );
  expect(departmentProfit).toBeTruthy();
  expect(departmentProfit.allocation_status).toBe("complete");
  expect(departmentProfit.job_cost_status).toBe("complete");
  expect(departmentProfit.gross_profit).not.toBeNull();
  expect(
    Math.abs(
      Number(departmentProfit.gross_profit)
      - (Number(departmentProfit.allocated_revenue) - Number(departmentProfit.job_cost_total)),
    ),
  ).toBeLessThan(0.0001);
  expect(profitability.net_profit).toBeNull();

  const exportResponse = await request.get("/api/reports/exports/profitability/?export_format=csv");
  expect(exportResponse.status()).toBe(200, await exportResponse.text());
  expect(exportResponse.headers()["x-export-dataset"]).toBe("profitability");
  const exportLines = (await exportResponse.text()).trim().split("\n");
  const exportHeaders = exportLines[0].split(",");
  const exportedDepartment = exportLines
    .slice(1)
    .map((line) => line.split(","))
    .find((columns) => columns[0] === "department" && columns[2] === department.name);
  expect(exportedDepartment).toBeTruthy();
  expect(exportedDepartment[exportHeaders.indexOf("department_gross_profit")]).toBe(
    departmentProfit.gross_profit,
  );
  expect(exportedDepartment[exportHeaders.indexOf("department_job_cost")]).toBe(
    departmentProfit.job_cost_total,
  );


  // Extend the same purchase-funded job through QC clearance and delivery.
  const polishing = job.stages.find((stage) => stage.stage_code === "polishing-painting");
  const packing = job.stages.find((stage) => stage.stage_code === "packing-installation");
  expect(polishing).toBeTruthy();
  expect(packing).toBeTruthy();
  const qcChecklist = Object.fromEntries(
    ["design", "measurements", "cutting", "assembly", "sticking", "polishing",
      "finishing", "colour", "electrical_led", "appearance", "packing"]
      .map((key) => [key, { result: "passed", reason: "" }])
  );

  const evidenceResponse = await request.post("/api/files/upload/", {
    headers: await csrf(request),
    multipart: {
      context_type: "production_stage",
      context_id: polishing.id,
      file: {
        name: "integrated-qc-evidence.jpg",
        mimeType: "image/jpeg",
        buffer: Buffer.from([0xff, 0xd8, 0xff, 0xd9]),
      },
    },
  });
  expect(evidenceResponse.status()).toBe(201, await evidenceResponse.text());
  const evidence = await evidenceResponse.json();
  const qcFail = await request.post("/api/production/qc-inspections/", {
    headers: await csrf(request),
    data: {
      job_card: job.id,
      checklist_results: { ...qcChecklist, polishing: { result: "failed", reason: "Finish defect." } },
      defects: [{ checklist_item: "polishing", defect_type: "Surface", severity: "major",
        description: "Finish rework required.", rework_stage: polishing.id, assigned_to: founder.id }],
      evidence_file: evidence.id,
      remarks: "Integrated QC rework test.",
    },
  });
  const qcFailBody = await qcFail.text();
  expect(qcFail.status(), `Integrated QC inspection create returned HTTP ${qcFail.status()}: ${qcFailBody}`).toBe(201);
  const failedInspection = await qcFail.json();
  expect(failedInspection.status).toBe("rework_required");
  const blockedPacking = await request.post(`/api/production-stages/${packing.id}/progress/`, {
    headers: await csrf(request), data: { status: "completed", note: "QC gate." },
  });
  expect(blockedPacking.status()).toBe(400);
  const rework = await request.post(`/api/production-stages/${polishing.id}/progress/`, {
    headers: await csrf(request), data: { status: "completed", note: "Rework complete." },
  });
  expect(rework.status()).toBe(200, await rework.text());
  const qcPass = await request.post("/api/production/qc-inspections/", {
    headers: await csrf(request),
    data: { job_card: job.id, checklist_results: qcChecklist, defects: [],
      evidence_file: evidence.id, reinspection_of: failedInspection.id, remarks: "Reinspection passed." },
  });
  expect(qcPass.status()).toBe(201, await qcPass.text());
  expect((await qcPass.json()).status).toBe("passed");
  const packed = await request.post(`/api/production-stages/${packing.id}/progress/`, {
    headers: await csrf(request), data: { status: "completed", note: "Packing after QC." },
  });
  expect(packed.status()).toBe(200, await packed.text());
  const deliveryData = { job_card: job.id, delivery_address: "Integrated CI address",
    contact_name: "CI Customer", contact_phone: "9000000000", installation_required: true };
  const paymentBlocked = await request.post("/api/production/deliveries/", {
    headers: await csrf(request), data: deliveryData,
  });
  expect(paymentBlocked.status()).toBe(400);
  const credit = await request.post(`/api/sales-orders/${order.id}/approve-credit/`, {
    headers: await csrf(request), data: { reason: "Founder-approved integrated E2E credit exception." },
  });
  expect(credit.status()).toBe(200, await credit.text());
  const deliveryResponse = await request.post("/api/production/deliveries/", {
    headers: await csrf(request), data: deliveryData,
  });
  expect(deliveryResponse.status()).toBe(201, await deliveryResponse.text());
  const delivery = await deliveryResponse.json();
  const transition = async (status, extra = {}) => {
    const response = await request.post(`/api/production/deliveries/${delivery.id}/transition/`, {
      headers: await csrf(request), data: { status, ...extra },
    });
    expect(response.status()).toBe(200, await response.text());
    return response.json();
  };
  await transition("scheduled", { scheduled_at: new Date(Date.now() + 86400000).toISOString(),
    assigned_staff: founder.id });
  await transition("out_for_delivery");
  await transition("delivered", { customer_confirmation: "Received.", evidence_file: evidence.id });
  await transition("installation_pending");
  const installed = await transition("installation_completed", {
    customer_confirmation: "Installation completed.", evidence_file: evidence.id,
  });
  expect(installed.status).toBe("installation_completed");

  await login(request, "live-e2e-no-permission", ["Live-E2E", "Denied", "2026!"].join("-"));
  const deniedTemplateApply = await request.post(`/api/job-cards/${job.id}/costing/apply-template/`, {
    headers: await csrf(request),
    data: { template_id: template.id, line_amounts: [{ line_index: 0, amount: "200" }, { line_index: 1, amount: "120" }] },
  });
  expect(deniedTemplateApply.status()).toBe(404);
  const deniedCostingRead = await request.get(costingUrl);
  expect(deniedCostingRead.status()).toBe(404);
  const deniedCostingWrite = await request.post(costingUrl, {
    headers: await csrf(request),
    data: { record_type: "actual", cost_type: "other", description: "Unauthorized mutation attempt", amount: "999.00" },
  });
  expect(deniedCostingWrite.status()).toBe(404);
  const deniedLabourRateRead = await request.get("/api/finance/job-labour-rates/");
  expect(deniedLabourRateRead.status()).toBe(403);
  const deniedLabourRateWrite = await request.post("/api/finance/job-labour-rates/", {
    headers: await csrf(request),
    data: {
      division: order.division, staff: null, hourly_rate: "999.0000",
      effective_from: new Date().toISOString().slice(0, 10),
      notes: "Unauthorized test mutation must be rejected.",
    },
  });
  expect(deniedLabourRateWrite.status()).toBe(403);

  await login(request, "live-e2e-founder", ["Live-E2E", "Founder", "2026!"].join("-"));
  const afterDeniedAttemptsResponse = await request.get(costingUrl);
  expect(afterDeniedAttemptsResponse.status()).toBe(200, await afterDeniedAttemptsResponse.text());
  const afterDeniedAttempts = await afterDeniedAttemptsResponse.json();
  expect(afterDeniedAttempts.closure.closed).toBe(true);
  expect(afterDeniedAttempts.actual_cost).toBe(closed.actual_cost);
  expect(afterDeniedAttempts.cost_variance).toBe(closed.cost_variance);
  expect(afterDeniedAttempts.labour.cost).toBe(closed.labour.cost);
});
