import { test, expect } from "@playwright/test";

async function csrfHeader(request) {
  const response = await request.get("/api/auth/csrf/");
  expect(response.status()).toBe(200);
  const state = await request.storageState();
  const cookie = state.cookies.find((item) => item.name === "csrftoken");
  expect(cookie?.value).toBeTruthy();
  return { "X-CSRFToken": cookie.value };
}

async function login(request) {
  const headers = await csrfHeader(request);
  const response = await request.post("/api/auth/login/", {
    headers,
    data: { username: "live-e2e-founder", password: "Live-E2E-Founder-2026!" },
  });
  expect(response.status()).toBe(200, await response.text());
  return response.json();
}

test("Founder allocates sales-order revenue by department and finance report uses latest audited revision", async ({ request }) => {
  const identity = await login(request);
  expect(identity.username).toBe("live-e2e-founder");
  expect(identity.roles).toContain("founder");

  const ordersResponse = await request.get("/api/sales-orders/");
  expect(ordersResponse.status()).toBe(200);
  const orderPayload = await ordersResponse.json();
  const orders = Array.isArray(orderPayload) ? orderPayload : orderPayload.results;
  const order = orders.find((item) => item.order_number === "LIVE-E2E-DEPT-ALLOC");
  expect(order).toBeTruthy();

  const allocationUrl = "/api/sales-orders/" + order.id + "/department-revenue-allocation/";
  const before = await request.get(allocationUrl);
  expect(before.status()).toBe(200);
  expect(await before.json()).toMatchObject({ status: "pending_allocation", allocated_total: "0.00" });

  const departmentsResponse = await request.get("/api/crm/form-options/");
  expect(departmentsResponse.status()).toBe(200);
  const options = await departmentsResponse.json();
  const creatives = options.departments.find((item) => item.name === "Live E2E Creatives");
  const cnc = options.departments.find((item) => item.name === "Live E2E CNC");
  expect(creatives).toBeTruthy();
  expect(cnc).toBeTruthy();

  const invalid = await request.post(allocationUrl, {
    headers: await csrfHeader(request),
    data: {
      allocations: [
        { department: creatives.id, amount: "600.00" },
        { department: cnc.id, amount: "399.99" },
      ],
      reason: "Invalid allocation must not be saved",
    },
  });
  expect(invalid.status()).toBe(400);
  const stillPending = await request.get(allocationUrl);
  expect(await stillPending.json()).toMatchObject({ status: "pending_allocation" });

  const first = await request.post(allocationUrl, {
    headers: await csrfHeader(request),
    data: {
      allocations: [
        { department: creatives.id, amount: "600.00" },
        { department: cnc.id, amount: "400.00" },
      ],
      reason: "Live E2E Founder-approved allocation",
    },
  });
  expect(first.status()).toBe(201, await first.text());
  expect(await first.json()).toMatchObject({ status: "allocated", revision: 1, allocated_total: "1000.00" });

  const revised = await request.post(allocationUrl, {
    headers: await csrfHeader(request),
    data: {
      allocations: [
        { department: creatives.id, amount: "700.00" },
        { department: cnc.id, amount: "300.00" },
      ],
      reason: "Live E2E audited correction",
    },
  });
  expect(revised.status()).toBe(201, await revised.text());
  expect(await revised.json()).toMatchObject({ status: "allocated", revision: 2, allocated_total: "1000.00" });

  const reportResponse = await request.get("/api/finance/reports/");
  expect(reportResponse.status()).toBe(200, await reportResponse.text());
  const report = await reportResponse.json();
  const rows = Object.fromEntries(report.department_profitability.map((row) => [row.department_name, row]));
  expect(rows["Live E2E Creatives"].allocated_revenue).toBe("700.00");
  expect(rows["Live E2E CNC"].allocated_revenue).toBe("300.00");
  expect(rows["Live E2E Creatives"].job_cost_status).toBe("pending_job_costing");
  expect(rows["Live E2E Creatives"].gross_profit).toBeNull();
  expect(report.net_profit).toBeNull();
});
