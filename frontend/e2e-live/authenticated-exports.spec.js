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
  const response = await request.post("/api/auth/login/", {
    headers: await csrfHeader(request),
    data: { username, password },
  });
  expect(response.status()).toBe(200, await response.text());
  return response.json();
}

async function rows(response) {
  const payload = await response.json();
  return Array.isArray(payload) ? payload : payload.results;
}

test("Founder can download all five operational datasets in CSV, XLSX and PDF", async ({ request }) => {
  const identity = await login(request, "live-e2e-founder", "Live-E2E-Founder-2026!");
  expect(identity.roles).toContain("founder");

  const datasets = ["material-rates", "purchases", "stock", "job-costing", "profitability"];
  const formats = [
    { name: "csv", contentType: "text/csv", signature: "csv" },
    { name: "xlsx", contentType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", signature: "zip" },
    { name: "pdf", contentType: "application/pdf", signature: "pdf" },
  ];

  for (const dataset of datasets) {
    for (const format of formats) {
      const response = await request.get(
        `/api/reports/exports/${dataset}/?export_format=${format.name}`
      );
      expect(response.status(), `${dataset} ${format.name}: ${await response.text()}`).toBe(200);
      expect(response.headers()["content-type"]).toContain(format.contentType);
      expect(response.headers()["content-disposition"]).toContain(`sadaco-${dataset}.${format.name}`);
      expect(response.headers()["x-export-dataset"]).toBe(dataset);
      expect(response.headers()["x-export-rows"]).toMatch(/^\\d+$/);
      const body = await response.body();
      expect(body.length).toBeGreaterThan(20);
      if (format.signature === "zip") expect(body.subarray(0, 2).toString()).toBe("PK");
      if (format.signature === "pdf") expect(body.subarray(0, 4).toString()).toBe("%PDF");
      if (format.signature === "csv") {
        const text = body.toString("utf8");
        expect(text.split("\\n")[0]).toContain(",");
        expect(text.split("\\n")[0].length).toBeGreaterThan(10);
      }
    }
  }
});

test("operational exports enforce manager division scope and deny users without export permissions", async ({ request }) => {
  await login(request, "live-e2e-manager", "Live-E2E-Manager-2026!");

  const materialsResponse = await request.get("/api/inventory/materials/");
  expect(materialsResponse.status()).toBe(200);
  const materials = await rows(materialsResponse);
  const ownMaterial = materials.find((item) => item.material_code === "LIVE-E2E-MAT-A");
  expect(ownMaterial).toBeTruthy();
  expect(materials.some((item) => item.material_code === "LIVE-E2E-MAT-B")).toBe(false);

  const ownExport = await request.get(
    `/api/reports/exports/stock/?export_format=csv&division=${ownMaterial.division}`
  );
  expect(ownExport.status(), await ownExport.text()).toBe(200);
  expect(ownExport.headers()["x-export-dataset"]).toBe("stock");

  const foreignExport = await request.get(
    "/api/reports/exports/stock/?export_format=csv&division=22222222-2222-4222-8222-222222222222"
  );
  expect(foreignExport.status()).toBe(403);

  const scopedExport = await request.get("/api/reports/exports/stock/?export_format=csv");
  expect(scopedExport.status()).toBe(200);
  const csv = (await scopedExport.body()).toString("utf8");
  expect(csv).toContain("division,date,material_code");
  expect(csv).not.toContain("LIVE-E2E-MAT-B");

  const logout = await request.post("/api/auth/logout/", {
    headers: await csrfHeader(request), data: {},
  });
  expect(logout.status()).toBe(200);
  await login(request, "live-e2e-no-permission", "Live-E2E-Denied-2026!");

  for (const dataset of ["material-rates", "purchases", "stock", "job-costing", "profitability"]) {
    const denied = await request.get(`/api/reports/exports/${dataset}/?export_format=csv`);
    expect(denied.status(), `${dataset} export should be denied`).toBe(403);
  }
});
