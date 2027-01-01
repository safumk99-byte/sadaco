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

async function divisionForLiveOrder(request) {
  const response = await request.get("/api/sales-orders/");
  expect(response.status()).toBe(200, await response.text());
  const payload = await response.json();
  const orders = Array.isArray(payload) ? payload : payload.results;
  const order = orders.find((row) => row.order_number === "LIVE-E2E-DEPT-ALLOC");
  expect(order).toBeTruthy();
  return order.division;
}

test("Founder manages audited division costing templates and authorized users calculate all pricing modes", async ({ request }) => {
  const founder = await login(request, "live-e2e-founder", "Live-E2E-Founder-2026!");
  expect(founder.roles).toContain("founder");
  const division = await divisionForLiveOrder(request);

  const templatePayload = {
    division,
    name: `Live E2E template ${Date.now()}`,
    product_type: "CNC cabinet",
    description: "Reusable cost structure; rates and amounts remain job-specific.",
    template_lines: [
      { cost_type: "material", description: "Board material", planned_quantity: "2", planned_unit: "sheet" },
      { cost_type: "cnc", description: "CNC operation", planned_area_sq_ft: "12" },
      { cost_type: "labour", description: "Assembly labour", planned_hours: "3" },
      { cost_type: "delivery", description: "Delivery planning" },
    ],
  };
  const createdResponse = await request.post("/api/finance/job-costing-templates/", {
    headers: await csrf(request), data: templatePayload,
  });
  expect(createdResponse.status()).toBe(201, await createdResponse.text());
  const created = await createdResponse.json();
  expect(created.division).toBe(division);
  expect(created.template_lines).toHaveLength(4);
  expect(created.is_active).toBe(true);
  expect(JSON.stringify(created.template_lines)).not.toMatch(/"amount"|"rate"/);

  const invalidTemplate = await request.post("/api/finance/job-costing-templates/", {
    headers: await csrf(request),
    data: { ...templatePayload, name: `${templatePayload.name} invalid`, template_lines: [{ cost_type: "material", description: "Must not carry assumed rate", amount: "999" }] },
  });
  expect(invalidTemplate.status()).toBe(400);

  const jobsResponse = await request.get("/api/job-cards/");
  expect(jobsResponse.status()).toBe(200, await jobsResponse.text());
  const jobsPayload = await jobsResponse.json();
  const jobs = Array.isArray(jobsPayload) ? jobsPayload : jobsPayload.results;
  const job = jobs.find((row) => row.division === division);
  expect(job, "A live job card in the template division is required for template-application acceptance").toBeTruthy();

  const missingAmounts = await request.post("/api/finance/job-costing-templates/", {
    headers: await csrf(request),
    data: { action: "apply_to_job", template_id: created.id, job_card: job.id },
  });
  expect(missingAmounts.status()).toBe(400);

  const appliedResponse = await request.post("/api/finance/job-costing-templates/", {
    headers: await csrf(request),
    data: { action: "apply_to_job", template_id: created.id, job_card: job.id, line_amounts: ["1200", "350", "450", "200"] },
  });
  expect(appliedResponse.status()).toBe(201, await appliedResponse.text());
  const applied = await appliedResponse.json();
  expect(applied.template_id).toBe(created.id);
  expect(applied.job_card).toBe(job.id);
  expect(applied.estimates).toHaveLength(4);
  expect(applied.estimates.every((line) => line.revision === applied.revision)).toBe(true);
  expect(applied.estimates.map((line) => Number(line.amount))).toEqual([1200, 350, 450, 200]);

  const updateResponse = await request.patch("/api/finance/job-costing-templates/", {
    headers: await csrf(request),
    data: { id: created.id, description: "Updated and audited template.", is_active: false },
  });
  expect(updateResponse.status()).toBe(200, await updateResponse.text());
  const updated = await updateResponse.json();
  expect(updated.description).toBe("Updated and audited template.");
  expect(updated.is_active).toBe(false);

  const activeList = await request.get("/api/finance/job-costing-templates/");
  expect(activeList.status()).toBe(200);
  expect((await activeList.json()).some((row) => row.id === created.id)).toBe(false);
  const auditList = await request.get("/api/finance/job-costing-templates/?include_inactive=true");
  expect(auditList.status()).toBe(200);
  expect((await auditList.json()).some((row) => row.id === created.id && row.is_active === false)).toBe(true);

  const retainedDelete = await request.delete("/api/finance/job-costing-templates/", {
    headers: await csrf(request),
  });
  expect(retainedDelete.status()).toBe(400);

  const modes = [
    {
      mode: "fixed_profit",
      extra: { fixed_profit_per_unit: "100" },
      base: 600, final: 540, revenue: 1080, profit: 80,
    },
    {
      mode: "percentage_markup",
      extra: { markup_percentage: "20" },
      base: 600, final: 600, revenue: 1200, profit: 200,
    },
    {
      mode: "target_margin",
      extra: { target_margin_percentage: "25" },
      base: 666.6666666667, final: 666.6666666667, revenue: 1333.3333333334, profit: 333.3333333334,
    },
    { mode: "manual", extra: { entered_unit_price: "700" }, base: 700, final: 700, revenue: 1400, profit: 400 },
    { mode: "wholesale", extra: { entered_unit_price: "650" }, base: 650, final: 650, revenue: 1300, profit: 300 },
    { mode: "retail", extra: { entered_unit_price: "750" }, base: 750, final: 750, revenue: 1500, profit: 500 },
    { mode: "bulk", extra: { entered_unit_price: "600" }, base: 600, final: 600, revenue: 1200, profit: 200 },
  ];

  for (const item of modes) {
    const response = await request.post("/api/finance/pricing-calculator/", {
      headers: await csrf(request),
      data: {
        division, total_cost: "1000", quantity: "2",
        pricing_mode: item.mode, discount_percentage: item.mode === "fixed_profit" ? "10" : "0",
        ...item.extra,
      },
    });
    expect(response.status()).toBe(200, await response.text());
    const result = await response.json();
    expect(result.pricing_mode).toBe(item.mode);
    expect(result.persisted).toBe(false);
    expect(Math.abs(Number(result.unit_cost) - 500)).toBeLessThan(0.000001);
    expect(Math.abs(Number(result.base_unit_price) - item.base)).toBeLessThan(0.00001);
    expect(Math.abs(Number(result.final_unit_price) - item.final)).toBeLessThan(0.00001);
    expect(Math.abs(Number(result.total_revenue) - item.revenue)).toBeLessThan(0.0001);
    expect(Math.abs(Number(result.expected_profit) - item.profit)).toBeLessThan(0.0001);
  }

  const invalidMargin = await request.post("/api/finance/pricing-calculator/", {
    headers: await csrf(request),
    data: { division, total_cost: "100", quantity: "1", pricing_mode: "target_margin", target_margin_percentage: "100" },
  });
  expect(invalidMargin.status()).toBe(400);
  const invalidDiscount = await request.post("/api/finance/pricing-calculator/", {
    headers: await csrf(request),
    data: { division, total_cost: "100", quantity: "1", pricing_mode: "manual", entered_unit_price: "150", discount_percentage: "101" },
  });
  expect(invalidDiscount.status()).toBe(400);
  const invalidQuantity = await request.post("/api/finance/pricing-calculator/", {
    headers: await csrf(request),
    data: { division, total_cost: "100", quantity: "0", pricing_mode: "manual", entered_unit_price: "150" },
  });
  expect(invalidQuantity.status()).toBe(400);

  await login(request, "live-e2e-manager", "Live-E2E-Manager-2026!");
  const managerTemplates = await request.get("/api/finance/job-costing-templates/");
  expect(managerTemplates.status()).toBe(200, await managerTemplates.text());
  const managerCreate = await request.post("/api/finance/job-costing-templates/", {
    headers: await csrf(request), data: templatePayload,
  });
  expect(managerCreate.status()).toBe(403);
  const managerPricing = await request.post("/api/finance/pricing-calculator/", {
    headers: await csrf(request),
    data: { division, total_cost: "1000", quantity: "2", pricing_mode: "manual", entered_unit_price: "700" },
  });
  expect(managerPricing.status()).toBe(200, await managerPricing.text());

  await login(request, "live-e2e-no-permission", "Live-E2E-Denied-2026!");
  const deniedTemplates = await request.get("/api/finance/job-costing-templates/");
  expect(deniedTemplates.status()).toBe(403);
  const deniedPricing = await request.post("/api/finance/pricing-calculator/", {
    headers: await csrf(request),
    data: { division, total_cost: "1000", quantity: "2", pricing_mode: "manual", entered_unit_price: "700" },
  });
  expect(deniedPricing.status()).toBe(403);
});
