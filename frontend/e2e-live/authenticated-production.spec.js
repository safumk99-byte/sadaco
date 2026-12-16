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
  await expect(page.getByLabel("Username")).toBeVisible();
  await page.waitForFunction(() => document.cookie.split("; ").some((part) => part.startsWith("csrftoken=")));
  await page.getByLabel("Username").fill("live-e2e-a");
  await page.getByLabel("Password").fill("test-password-123");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.locator("h1")).toHaveText("Overview");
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

async function uploadDesignFile(page, revisionId) {
  return page.evaluate(async ({ revisionId }) => {
    const csrf = document.cookie.split("; ").find((part) => part.startsWith("csrftoken="))?.split("=")[1];
    const form = new FormData();
    form.append("file", new Blob([new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10])], { type: "image/png" }), "live-e2e-cutting.png");
    form.append("context_type", "design_revision");
    form.append("context_id", revisionId);
    const response = await fetch("/api/files/upload/", {
      method: "POST", credentials: "include",
      headers: { "X-CSRFToken": decodeURIComponent(csrf || "") }, body: form,
    });
    return { status: response.status, payload: await response.json() };
  }, { revisionId });
}

test("authenticated production, costing, QC and delivery workflow", async ({ page }) => {
  await signIn(page);
  const identity = await api(page, "/api/auth/me/");
  expect(identity.status).toBe(200);
  expect(identity.payload.roles).toContain("live-e2e-manager-a");
  const staffId = identity.payload.id;

  const orders = await api(page, "/api/sales-orders/");
  expect(orders.status).toBe(200);
  const order = orders.payload.find((row) => row.order_number === "LIVE-E2E-SALES-ORDER");
  expect(order).toBeTruthy();

  const revisions = await api(page, "/api/design-revisions/");
  expect(revisions.status).toBe(200);
  const revision = revisions.payload.find((row) => row.revision_number === 1);
  expect(revision).toBeTruthy();

  const cuttingFile = await uploadDesignFile(page, revision.id);
  expect(cuttingFile.status).toBe(201);
  const customerApproval = await api(page,
    `/api/design-revisions/${revision.id}/approval/`, "POST", {
      reviewer_type: "customer", decision: "approved",
      comments: "Customer approval captured for live CNC schedule test",
    });
  expect(customerApproval.status).toBe(201);
  const managerApproval = await api(page,
    `/api/design-revisions/${revision.id}/approval/`, "POST", {
      reviewer_type: "manager", decision: "approved",
      comments: "Manager confirmation captured for live CNC schedule test",
    });
  expect(managerApproval.status).toBe(201);
  const lockedRevisions = await api(page, "/api/design-revisions/");
  const lockedRevision = lockedRevisions.payload.find((row) => row.id === revision.id);
  expect(lockedRevision.status).toBe("approved");
  expect(lockedRevision.locked_at).toBeTruthy();
  expect(lockedRevision.files.map((file) => file.id)).toContain(cuttingFile.payload.id);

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

  const offcut = await api(page, "/api/inventory/offcuts/", "POST", {
    material: material.id,
    offcut_code: "LIVE-E2E-OFFCUT-001",
    width_mm: "500",
    height_mm: "500",
    usable_area_sq_mm: "200000",
    quantity: "0.25",
    source_job_card: job.id,
    source_issue: issue.payload.id,
    storage_location: "E2E reusable offcut rack",
    notes: "Reusable remnant returned from authenticated production workflow",
  });
  expect(offcut.status).toBe(201);
  expect(offcut.payload.status).toBe("available");
  expect(offcut.payload.source_job_card).toBe(job.id);

  const offcutMovement = await api(
    page, `/api/inventory/offcuts/${offcut.payload.id}/consume/`, "POST",
    { job_card: job.id, reason: "Reuse offcut in authenticated E2E" },
  );
  expect(offcutMovement.status).toBe(201);
  expect(offcutMovement.payload.movement_type).toBe("offcut_issue");
  expect(offcutMovement.payload.offcut).toBe(offcut.payload.id);

  const consumedOffcuts = await api(page, "/api/inventory/offcuts/?status=consumed");
  expect(consumedOffcuts.status).toBe(200);
  expect(consumedOffcuts.payload.some((row) => row.id === offcut.payload.id)).toBeTruthy();

  const line = await api(page, `/api/job-cards/${job.id}/materials/`, "POST", {
    line_number: 1, material_name: material.name, inventory_material: material.id,
    source_issue: issue.payload.id, unit: material.unit, planned_quantity: "2",
  });
  expect(line.status).toBe(201);

  const actual = await api(page, `/api/job-cards/${job.id}/materials/${line.payload.id}/`,
    "PATCH", { actual_quantity: "1.25", notes: "Actual consumption excluding the returned reusable offcut" });
  expect(actual.status).toBe(200);

  const wastage = await api(page, "/api/inventory/stock-movements/", "POST", {
    material: material.id, movement_type: "wastage", quantity: "0.5",
    job_card: job.id, sales_order: order.id, source_issue: issue.payload.id,
    reference: "LIVE-E2E-WASTAGE", reason: "Recorded against source issue",
  });
  expect(wastage.status).toBe(201);

  const laserOperation = await api(page, "/api/production/machine-operations/", "POST", {
    job_card: job.id,
    operation_type: "laser_cutting",
    duration_minutes: "12.5",
    description: "Live E2E laser cutting operation",
    notes: "Actual machine time recorded",
  });
  expect(laserOperation.status).toBe(201);
  expect(laserOperation.payload.rate_code).toBe("LASER-CUTTING-MIN");
  expect(Number(laserOperation.payload.rate_snapshot)).toBe(20);
  expect(Number(laserOperation.payload.total_cost)).toBe(250);

  const cncOperation = await api(page, "/api/production/machine-operations/", "POST", {
    job_card: job.id,
    operation_type: "cnc",
    area_sq_ft: "2",
    material_name: "Multy Wood",
    thickness_specification: "5 mm",
    description: "Live E2E CNC operation",
    notes: "Actual processed area recorded",
  });
  expect(cncOperation.status).toBe(201);
  expect(cncOperation.payload.rate_code).toBe("CNC-MULTY-WOOD-5MM");
  expect(Number(cncOperation.payload.rate_snapshot)).toBe(50);
  expect(Number(cncOperation.payload.total_cost)).toBe(100);

  const machineOperations = await api(page, "/api/production/machine-operations/");
  expect(machineOperations.status).toBe(200);
  expect(machineOperations.payload.map((row) => row.id)).toEqual(
    expect.arrayContaining([laserOperation.payload.id, cncOperation.payload.id]),
  );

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
  for (const stageCode of [
    "design", "acrylic-laser-cutting", "assembly-sticking",
    "polishing-painting", "electrical-led",
  ]) {
    const progress = await api(page,
      `/api/production-stages/${stages[stageCode].id}/progress/`,
      "POST", { status: "completed", note: "Completed in authenticated E2E" });
    expect(progress.status).toBe(200);
  }

  const evidence = await uploadEvidence(page, stages["wood-cnc-cutting"].id);
  expect(evidence.status).toBe(201);

  const machines = await api(page, "/api/production/machines/");
  expect(machines.status).toBe(200);
  const cncMachine = machines.payload.find((row) => row.asset_code === "E2E-CNC-001");
  expect(cncMachine).toBeTruthy();
  const scheduledStart = new Date(Date.now() + 86400000);
  const scheduledEnd = new Date(scheduledStart.getTime() + 60 * 60 * 1000);
  const machineSchedule = await api(page, "/api/production/machine-schedules/", "POST", {
    machine: cncMachine.id,
    job_card: job.id,
    production_stage: stages["wood-cnc-cutting"].id,
    cutting_file: cuttingFile.payload.id,
    assigned_to: staffId,
    scheduled_start: scheduledStart.toISOString(),
    scheduled_end: scheduledEnd.toISOString(),
    notes: "Live authenticated CNC schedule",
  });
  expect(machineSchedule.status).toBe(201);
  expect(machineSchedule.payload.status).toBe("scheduled");

  const machineStarted = await api(page,
    `/api/production/machine-schedules/${machineSchedule.payload.id}/transition/`,
    "POST", { action: "start" });
  expect(machineStarted.status).toBe(200);
  expect(machineStarted.payload.status).toBe("in_progress");

  const machineHeld = await api(page,
    `/api/production/machine-schedules/${machineSchedule.payload.id}/transition/`,
    "POST", { action: "hold" });
  expect(machineHeld.status).toBe(200);
  expect(machineHeld.payload.status).toBe("on_hold");

  const machineResumed = await api(page,
    `/api/production/machine-schedules/${machineSchedule.payload.id}/transition/`,
    "POST", { action: "resume" });
  expect(machineResumed.status).toBe(200);
  expect(machineResumed.payload.status).toBe("in_progress");

  const machineCompleted = await api(page,
    `/api/production/machine-schedules/${machineSchedule.payload.id}/transition/`,
    "POST", {
      action: "complete",
      downtime_minutes: 10,
      downtime_reason: "Live E2E scheduled maintenance pause",
      waste_quantity: "0.25",
      waste_unit: "sq_ft",
      waste_reason: "Recorded CNC material waste",
      completion_evidence: evidence.payload.id,
      notes: "CNC job completed with actual downtime and waste",
    });
  expect(machineCompleted.status).toBe(200);
  expect(machineCompleted.payload.status).toBe("completed");
  expect(machineCompleted.payload.downtime_minutes).toBe(10);
  expect(Number(machineCompleted.payload.waste_quantity)).toBe(0.25);
  expect(machineCompleted.payload.completion_evidence).toBe(evidence.payload.id);
  const checklist = {
    design: { result: "passed" },
    measurements: { result: "passed" },
    cutting: { result: "failed" },
    assembly: { result: "passed" },
    sticking: { result: "passed" },
    polishing: { result: "passed" },
    finishing: { result: "passed" },
    colour: { result: "passed" },
    electrical_led: { result: "passed" },
    appearance: { result: "passed" },
    packing: { result: "passed" },
  };
  const failedInspection = await api(page, "/api/production/qc-inspections/", "POST", {
    job_card: job.id, checklist_results: checklist,
    defects: [{
      checklist_item: "cutting", defect_type: "dimension correction",
      severity: "major", description: "Cutting dimension requires rework",
      rework_stage: stages["wood-cnc-cutting"].id, assigned_to: staffId,
    }],
    evidence_file: evidence.payload.id,
    remarks: "First inspection requires production rework",
  });
  expect(failedInspection.status).toBe(201);
  expect(failedInspection.payload.status).toBe("rework_required");

  const rework = await api(page,
    `/api/production-stages/${stages["wood-cnc-cutting"].id}/progress/`,
    "POST", { status: "completed", note: "QC rework completed" });
  expect(rework.status).toBe(200);
  expect(rework.payload.status).toBe("completed");

  const passedChecklist = Object.fromEntries(Object.keys(checklist).map((key) =>
    [key, { result: "passed" }]));
  const passedInspection = await api(page, "/api/production/qc-inspections/", "POST", {
    job_card: job.id, checklist_results: passedChecklist, defects: [],
    reinspection_of: failedInspection.payload.id,
    evidence_file: evidence.payload.id,
    remarks: "Reinspection passed after completed rework",
  });
  expect(passedInspection.status).toBe(201);
  expect(passedInspection.payload.status).toBe("passed");

  const packing = await api(page,
    `/api/production-stages/${stages["packing-installation"].id}/progress/`,
    "POST", { status: "completed", note: "Packing completed after QC pass" });
  expect(packing.status).toBe(200);

  const delivery = await api(page, "/api/production/deliveries/", "POST", {
    job_card: job.id, delivery_address: "Live E2E Test Address",
    contact_name: "E2E Customer", contact_phone: "9000000000",
    installation_required: true,
  });
  expect(delivery.status).toBe(201);
  const deliveryId = delivery.payload.id;
  const scheduledAt = new Date(Date.now() + 86400000).toISOString();

  const scheduled = await api(page,
    `/api/production/deliveries/${deliveryId}/transition/`,
    "POST", { status: "scheduled", scheduled_at: scheduledAt, assigned_staff: staffId });
  expect(scheduled.status).toBe(200);
  expect(scheduled.payload.status).toBe("scheduled");

  const dispatched = await api(page,
    `/api/production/deliveries/${deliveryId}/transition/`,
    "POST", { status: "out_for_delivery" });
  expect(dispatched.status).toBe(200);
  expect(dispatched.payload.status).toBe("out_for_delivery");

  const delivered = await api(page,
    `/api/production/deliveries/${deliveryId}/transition/`,
    "POST", {
      status: "delivered",
      customer_confirmation: "Customer confirmed receipt in E2E",
      evidence_file: evidence.payload.id,
    });
  expect(delivered.status).toBe(200);
  expect(delivered.payload.status).toBe("delivered");

  const installationPending = await api(page,
    `/api/production/deliveries/${deliveryId}/transition/`,
    "POST", { status: "installation_pending" });
  expect(installationPending.status).toBe(200);

  const installed = await api(page,
    `/api/production/deliveries/${deliveryId}/transition/`,
    "POST", {
      status: "installation_completed",
      customer_confirmation: "Customer accepted installation and handover",
      evidence_file: evidence.payload.id,
    });
  expect(installed.status).toBe(200);
  expect(installed.payload.status).toBe("installation_completed");

});
