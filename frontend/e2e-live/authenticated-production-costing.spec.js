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
  expect((await seededResponse.json()).created_rates + (await seededResponse.json()).existing_rates).toBe(5);
});
