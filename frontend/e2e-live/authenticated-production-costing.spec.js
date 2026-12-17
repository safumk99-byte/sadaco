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
  const founder = await login(request, "live-e2e-founder", "Live-E2E-Founder-2026!");
  expect(founder.roles).toContain("founder");
  const ordersResponse = await request.get("/api/sales-orders/");
  expect(ordersResponse.status()).toBe(200);
  const orderPayload = await ordersResponse.json();
  const orders = Array.isArray(orderPayload) ? orderPayload : orderPayload.results;
  const order = orders.find((row) => row.order_number === "LIVE-E2E-DEPT-ALLOC");
  expect(order).toBeTruthy();
  const optionsResponse = await request.get("/api/crm-form-options/");
  expect(optionsResponse.status()).toBe(200);
  const options = await optionsResponse.json();
  const department = options.departments.find((row) => row.name === "Live E2E CNC");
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

  const seededResponse = await request.post("/api/production/machine-rates/seed-supplied/", {
    headers: await csrf(request), data: { division: order.division },
  });
  expect(seededResponse.status()).toBe(200, await seededResponse.text());
  const seeded = await seededResponse.json();
  expect(seeded.created_rates + seeded.existing_rates).toBe(5);

  const costingUrl = `/api/job-cards/${job.id}/costing/`;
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
      division: order.division,
      staff: null,
      hourly_rate: "120.0000",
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
    headers: await csrf(request),
    data: {},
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
  expect(beforeClose.estimated_cost).toBe("665.0000");
  expect(beforeClose.cost_status).toBe("incomplete");

  const closeResponse = await request.post(costingUrl, {
    headers: await csrf(request), data: { record_type: "close", notes: "CI acceptance costing review." },
  });
  expect(closeResponse.status()).toBe(200, await closeResponse.text());
  const closed = await closeResponse.json();
  expect(closed.closure.closed).toBe(true);
  expect(closed.cost_status).toBe("complete");
  const expectedActual = 600 + Number(labourSnapshot.labour.cost);
  const expectedVariance = expectedActual - 665;
  expect(Math.abs(Number(closed.actual_cost) - expectedActual)).toBeLessThan(0.0001);
  expect(Math.abs(Number(closed.cost_variance) - expectedVariance)).toBeLessThan(0.0001);
  expect(Math.abs(Number(closed.labour.cost) - Number(labourSnapshot.labour_cost))).toBeLessThan(0.0001);
  expect(closed.cost_variance_status).toBe("available");
  expect(closed.machine.cost).toBe("320.0000");
  expect(closed.additional.cost).toBe("280.0000");

  await login(request, "live-e2e-no-permission", "Live-E2E-Denied-2026!");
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

  await login(request, "live-e2e-founder", "Live-E2E-Founder-2026!");
  const afterDeniedAttemptsResponse = await request.get(costingUrl);
  expect(afterDeniedAttemptsResponse.status()).toBe(200, await afterDeniedAttemptsResponse.text());
  const afterDeniedAttempts = await afterDeniedAttemptsResponse.json();
  expect(afterDeniedAttempts.closure.closed).toBe(true);
  expect(afterDeniedAttempts.actual_cost).toBe(closed.actual_cost);
  expect(afterDeniedAttempts.cost_variance).toBe(closed.cost_variance);
  expect(afterDeniedAttempts.labour.cost).toBe(closed.labour.cost);
});
