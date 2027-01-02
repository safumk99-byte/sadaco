import { test, expect } from "@playwright/test";

async function csrf(request) {
  await request.get("/api/auth/csrf/");
  const state = await request.storageState();
  const token = state.cookies.find((cookie) => cookie.name === "csrftoken")?.value;
  expect(token).toBeTruthy();
  return { "X-CSRFToken": token };
}

test("authenticated stocktake can be recorded and approved", async ({ request }) => {
  await csrf(request);
  const login = await request.post("/api/auth/login/", {
    headers: await csrf(request),
    data: { username: "live-e2e-manager", password: "Live-E2E-Manager-2026!" },
  });
  expect(login.status()).toBe(200, await login.text());

  const response = await request.get("/api/inventory/materials/");
  expect(response.status()).toBe(200);
  const payload = await response.json();
  const rows = Array.isArray(payload) ? payload : payload.results;
  const material = rows.find((row) => row.material_code === "LIVE-E2E-MAT-A");
  expect(material).toBeTruthy();

  const create = await request.post("/api/inventory/stocktakes/", {
    headers: await csrf(request),
    data: {
      material: material.id,
      counted_on: new Date().toISOString().slice(0, 10),
      counted_quantity: "0.250",
      reason: "Isolated authenticated stocktake acceptance test",
    },
  });
  expect(create.status()).toBe(201, await create.text());
  const stocktake = await create.json();
  expect(stocktake.status).toBe("draft");

  const approval = await request.post(
    `/api/inventory/stocktakes/${stocktake.id}/approve/`,
    { headers: await csrf(request), data: {} },
  );
  expect(approval.status()).toBe(200, await approval.text());
  expect((await approval.json()).status).toBe("approved");
});
