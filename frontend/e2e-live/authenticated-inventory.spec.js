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
