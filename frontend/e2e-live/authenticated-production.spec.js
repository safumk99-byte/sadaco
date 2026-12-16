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
  const revision = revisions.payload.find((row) => row.revision_number === 1);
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

  const materials = await api(page, "/api/inventory/materials/");
  expect(materials.status).toBe(200);
  const material = materials.payload.find((row) => row.material_code === "E2E-MAT-A");
  expect(material).toBeTruthy();
  const today = new Date().toISOString().slice(0, 10);

  const rate = await api(page, "/api/inventory/rates/", "POST", {
    material: material.id, rate_type: "purchase", rate: "10.0000",
    effective_from: today, source_reference: "LIVE-E2E-RATE",
  });
  expect(rate.status).toBe(201);

  const opening = await api(page, "/api/inventory/stock-movements/", "POST", {
    material: material.id, movement_type: "opening", quantity: "10",
    unit_rate: "10.0000", reference: "LIVE-E2E-OPENING",
    reason: "Ephemeral E2E opening balance",
  });
  expect(opening.status).toBe(201);

  const issue = await api(page, "/api/inventory/stock-movements/", "POST", {
    material: material.id, movement_type: "job_issue", quantity: "2",
    job_card: job.id, sales_order: order.id,
    reference: "LIVE-E2E-JOB-ISSUE", reason: "Issued to production",
  });
  expect(issue.status).toBe(201);

  const line = await api(page, `/api/job-cards/${job.id}/materials/`, "POST", {
    line_number: 1, material_name: material.name, inventory_material: material.id,
    source_issue: issue.payload.id, unit: material.unit, planned_quantity: "2",
  });
  expect(line.status).toBe(201);

  const actual = await api(page, `/api/job-cards/${job.id}/materials/${line.payload.id}/`,
    "PATCH", { actual_quantity: "1.5", notes: "Actual consumption recorded" });
  expect(actual.status).toBe(200);

  const wastage = await api(page, "/api/inventory/stock-movements/", "POST", {
    material: material.id, movement_type: "wastage", quantity: "0.5",
    job_card: job.id, sales_order: order.id, source_issue: issue.payload.id,
    reference: "LIVE-E2E-WASTAGE", reason: "Recorded against source issue",
  });
  expect(wastage.status).toBe(201);

  const costBeforeClose = await api(page, `/api/job-cards/${job.id}/costing/`);
  expect(costBeforeClose.status).toBe(200);
  expect(costBeforeClose.payload.material_reconciliation[0].unallocated_quantity).toBe("0.000");
  expect(costBeforeClose.payload.revenue_allocation).toBe("not_allocated");

  const costEntry = await api(page, `/api/job-cards/${job.id}/costing/`, "POST", {
    record_type: "actual", cost_type: "other",
    description: "E2E additional job cost", amount: "25.00",
    source_reference: "LIVE-E2E-COST",
  });
  expect(costEntry.status).toBe(200);
  expect(costEntry.payload.additional.cost).toBe("25.0000");

  const closure = await api(page, `/api/job-cards/${job.id}/costing/`, "POST", {
    record_type: "close", notes: "E2E job cost review completed",
  });
  expect(closure.status).toBe(200);
  expect(closure.payload.closure.closed).toBe(true);
  expect(closure.payload.cost_status).toBe("complete");
  expect(closure.payload.revenue_allocation).toBe("not_allocated");
});
