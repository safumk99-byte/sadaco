import { test, expect } from "@playwright/test";

async function api(page, path, method = "GET", body) {
  return page.evaluate(async ({ path, method, body }) => {
    const csrf = document.cookie.split("; ").find((part) => part.startsWith("csrftoken="))?.split("=")[1];
    const headers = { Accept: "application/json" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (!["GET", "HEAD", "OPTIONS"].includes(method)) headers["X-CSRFToken"] = decodeURIComponent(csrf || "");
    const response = await fetch(path, { method, headers, credentials: "include", body: body === undefined ? undefined : JSON.stringify(body) });
    const type = response.headers.get("content-type") || "";
    return { status: response.status, payload: type.includes("application/json") ? await response.json() : await response.text() };
  }, { path, method, body });
}

async function signIn(page) {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
  await page.waitForFunction(() => document.cookie.split("; ").some((part) => part.startsWith("csrftoken=")));
  await page.getByLabel("Username").fill("live-e2e-a");
  await page.getByLabel("Password").fill("test-password-123");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("SADACO", { exact: true }).first()).toBeVisible();
}

async function uploadEvidence(page, stageId) {
  return page.evaluate(async ({ stageId }) => {
    const csrf = document.cookie.split("; ").find((part) => part.startsWith("csrftoken="))?.split("=")[1];
    const form = new FormData();
    form.append("file", new Blob([new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10])], { type: "image/png" }), "live-e2e.png");
    form.append("context_type", "production_stage");
    form.append("context_id", stageId);
    const response = await fetch("/api/files/upload/", {
      method: "POST", credentials: "include",
      headers: { "X-CSRFToken": decodeURIComponent(csrf || "") }, body: form,
    });
    return { status: response.status, payload: await response.json() };
  }, { stageId });
}

test("authenticated production, costing, QC and delivery workflow", async ({ page }) => {
  await signIn(page);
  const identity = await api(page, "/api/auth/me/");
  expect(identity.status).toBe(200);
  expect(identity.payload.roles).toContain("live-e2e-manager-a");

  const orders = await api(page, "/api/sales-orders/");
  expect(orders.status).toBe(200);
  const order = orders.payload.find((row) => row.order_number === "LIVE-E2E-SALES-ORDER");
  expect(order).toBeTruthy();

  const revisions = await api(page, "/api/design-revisions/");
  expect(revisions.status).toBe(200);
  const revision = revisions.payload.find((row) => row.revision_number === 1 &&
    (row.design_record?.sales_order === order.id || row.design_record?.sales_order_id === order.id));
  expect(revision).toBeTruthy();

  const options = await api(page, "/api/crm-form-options/");
  expect(options.status).toBe(200);
  const department = options.payload.departments.find((row) =>
    row.name === "Live E2E Production" && row.division_id === order.division);
  expect(department).toBeTruthy();

  const created = await api(page, "/api/job-cards/", "POST", {
    job_number: "LIVE-E2E-JOB-001", sales_order: order.id,
    approved_design_revision: revision.id, division: order.division,
    department: department.id, requirements: "Authenticated production workflow fixture",
  });
  expect(created.status).toBe(201);
  const job = created.payload;
  const stages = Object.fromEntries(job.stages.map((stage) => [stage.stage_code, stage]));
  expect(Object.keys(stages)).toHaveLength(8);
});
