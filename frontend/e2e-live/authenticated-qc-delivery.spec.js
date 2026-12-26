import { test, expect, request as playwrightRequest } from "@playwright/test";

async function csrf(request) {
  const response = await request.get("/api/auth/csrf/");
  expect(response.status()).toBe(200);
  const state = await request.storageState();
  const cookie = state.cookies.find((item) => item.name === "csrftoken");
  expect(cookie?.value).toBeTruthy();
  return { "X-CSRFToken": cookie.value };
}

async function login(request, username = "live-e2e-founder", password = "Live-E2E-Founder-2026!") {
  const headers = await csrf(request);
  const response = await request.post("/api/auth/login/", {
    headers,
    data: { username, password },
  });
  expect(response.status()).toBe(200, await response.text());
  return response.json();
}

test("authenticated QC rework, clearance, packing and delivery-installation lifecycle", async ({ request }) => {
  const founder = await login(request);
  const ordersResponse = await request.get("/api/sales-orders/");
  expect(ordersResponse.status()).toBe(200);
  const payload = await ordersResponse.json();
  const orders = Array.isArray(payload) ? payload : payload.results;
  const order = orders.find((row) => row.order_number === "LIVE-E2E-DEPT-ALLOC");
  expect(order).toBeTruthy();
  expect(Number(order.balance_due)).toBeGreaterThan(0);
  expect(order.approved_credit).toBe(false);

  const optionsResponse = await request.get("/api/crm-form-options/");
  expect(optionsResponse.status()).toBe(200);
  const options = await optionsResponse.json();
  const department = options.departments.find((row) => row.name === "Live E2E Creatives");
  expect(department).toBeTruthy();

  const designResponse = await request.post("/api/design-records/", {
    headers: await csrf(request),
    data: { sales_order: order.id, title: "QC delivery acceptance design", instructions: "CI lifecycle fixture." },
  });
  expect(designResponse.status()).toBe(201, await designResponse.text());
  const design = await designResponse.json();

  const revisionResponse = await request.post("/api/design-revisions/", {
    headers: await csrf(request),
    data: { design_record: design.id, dimensions: { width_mm: 900, height_mm: 600 }, change_summary: "Initial CI revision" },
  });
  expect(revisionResponse.status()).toBe(201, await revisionResponse.text());
  const revision = await revisionResponse.json();
  const submit = await request.post(`/api/design-revisions/${revision.id}/submit/`, { headers: await csrf(request), data: {} });
  expect(submit.status()).toBe(200, await submit.text());
  for (const reviewer_type of ["customer", "manager"]) {
    const approval = await request.post(`/api/design-revisions/${revision.id}/approval/`, {
      headers: await csrf(request),
      data: { reviewer_type, decision: "approved", comments: "Authenticated QC and delivery E2E approval." },
    });
    expect(approval.status()).toBe(201, await approval.text());
  }

  const jobResponse = await request.post("/api/job-cards/", {
    headers: await csrf(request),
    data: {
      job_number: `LIVE-QC-DELIVERY-${Date.now()}`, sales_order: order.id,
      approved_design_revision: revision.id, division: order.division,
      department: department.id, requirements: "QC and delivery lifecycle acceptance.",
    },
  });
  expect(jobResponse.status()).toBe(201, await jobResponse.text());
  const job = await jobResponse.json();
  const polishing = job.stages.find((stage) => stage.stage_code === "polishing-painting");
  const packing = job.stages.find((stage) => stage.stage_code === "packing-installation");
  expect(polishing).toBeTruthy();
  expect(packing).toBeTruthy();

  const uploadEvidence = async (stageId, name) => {
    const response = await request.post("/api/files/upload/", {
      headers: await csrf(request),
      multipart: {
        context_type: "production_stage",
        context_id: stageId,
        file: { name, mimeType: "image/jpeg", buffer: Buffer.from([0xff, 0xd8, 0xff, 0xd9]) },
      },
    });
    expect(response.status()).toBe(201, await response.text());
    return response.json();
  };
  const evidence = await uploadEvidence(polishing.id, "qc-delivery-evidence.jpg");

  const checklist = Object.fromEntries(
    ["design", "measurements", "cutting", "assembly", "sticking", "polishing",
      "finishing", "colour", "electrical_led", "appearance", "packing"]
      .map((key) => [key, { result: "passed", reason: "" }])
  );
  const failedChecklist = { ...checklist, polishing: { result: "failed", reason: "Uneven finish found." } };
  const failed = await request.post("/api/production/qc-inspections/", {
    headers: await csrf(request),
    data: {
      job_card: job.id, checklist_results: failedChecklist,
      defects: [{
        checklist_item: "polishing", defect_type: "Surface finish", severity: "major",
        description: "Visible uneven finish in inspection.",
        rework_stage: polishing.id, assigned_to: founder.id,
      }],
      evidence_file: evidence.id, remarks: "Fail and return to polishing for rework.",
    },
  });
  expect(failed.status()).toBe(201, await failed.text());
  const failedInspection = await failed.json();
  expect(failedInspection.status).toBe("rework_required");

  const blockedPacking = await request.post(`/api/production-stages/${packing.id}/progress/`, {
    headers: await csrf(request), data: { status: "completed", note: "Must remain blocked before QC pass." },
  });
  expect(blockedPacking.status()).toBe(400);

  const reworkComplete = await request.post(`/api/production-stages/${polishing.id}/progress/`, {
    headers: await csrf(request), data: { status: "completed", note: "Polishing rework completed." },
  });
  expect(reworkComplete.status()).toBe(200, await reworkComplete.text());

  const passed = await request.post("/api/production/qc-inspections/", {
    headers: await csrf(request),
    data: {
      job_card: job.id, checklist_results: checklist, defects: [],
      evidence_file: evidence.id, reinspection_of: failedInspection.id,
      remarks: "Re-inspection confirms all checklist items passed.",
    },
  });
  expect(passed.status()).toBe(201, await passed.text());
  const passedInspection = await passed.json();
  expect(passedInspection.status).toBe("passed");
  expect(passedInspection.inspection_number).toBe(2);
  expect(passedInspection.reinspection_of).toBe(failedInspection.id);

  const packingComplete = await request.post(`/api/production-stages/${packing.id}/progress/`, {
    headers: await csrf(request), data: { status: "completed", note: "Packing completed after QC clearance." },
  });
  expect(packingComplete.status()).toBe(200, await packingComplete.text());

  const blockedWithoutPaymentOrCredit = await request.post("/api/production/deliveries/", {
    headers: await csrf(request),
    data: { job_card: job.id, delivery_address: "CI Customer Address", contact_name: "CI Customer", contact_phone: "9000000000", installation_required: true },
  });
  expect(blockedWithoutPaymentOrCredit.status()).toBe(400, await blockedWithoutPaymentOrCredit.text());
  expect(await request.get("/api/production/deliveries/").then(async response => {
    expect(response.status()).toBe(200);
    const data = await response.json();
    return (Array.isArray(data) ? data : data.results).some(row => row.job_card === job.id);
  })).toBe(false);

  const creditApproval = await request.post(`/api/sales-orders/${order.id}/approve-credit/`, {
    headers: await csrf(request),
    data: { reason: "Authenticated E2E verifies Founder-approved credit exception before delivery." },
  });
  expect(creditApproval.status()).toBe(200, await creditApproval.text());
  const approvedOrder = await creditApproval.json();
  expect(approvedOrder.approved_credit).toBe(true);

  const deliveryResponse = await request.post("/api/production/deliveries/", {
    headers: await csrf(request),
    data: { job_card: job.id, delivery_address: "CI Customer Address", contact_name: "CI Customer", contact_phone: "9000000000", installation_required: true },
  });
  expect(deliveryResponse.status()).toBe(201, await deliveryResponse.text());
  const delivery = await deliveryResponse.json();
  expect(delivery.status).toBe("ready");

  // A staff account with division membership but no delivery/QC permissions
  // must not read or transition another user's delivery, nor inspect QC history.
  const deniedContext = await playwrightRequest.newContext({ baseURL: "http://127.0.0.1:8000" });
  try {
    await login(deniedContext, "live-e2e-no-permission", "Live-E2E-Denied-2026!");
    const hiddenDelivery = await deniedContext.get(`/api/production/deliveries/${delivery.id}/`);
    expect(hiddenDelivery.status()).toBe(404);
    const deniedTransition = await deniedContext.post(`/api/production/deliveries/${delivery.id}/transition/`, {
      headers: await csrf(deniedContext),
      data: { status: "scheduled", scheduled_at: new Date(Date.now() + 86_400_000).toISOString(), assigned_staff: founder.id },
    });
    expect(deniedTransition.status()).toBe(404);
    const hiddenQC = await deniedContext.get(`/api/production/qc-inspections/?job_card=${job.id}`);
    expect(hiddenQC.status()).toBe(200);
    const hiddenQCPayload = await hiddenQC.json();
    expect(Array.isArray(hiddenQCPayload) ? hiddenQCPayload : hiddenQCPayload.results).toHaveLength(0);

    const deniedInspection = await deniedContext.post("/api/production/qc-inspections/", {
      headers: await csrf(deniedContext),
      data: {
        job_card: job.id,
        checklist_results: checklist,
        defects: [],
        evidence_file: evidence.id,
        remarks: "A division member without QC permission must not create an inspection.",
      },
    });
    expect(deniedInspection.status()).toBe(400, await deniedInspection.text());
    const stillHiddenQC = await deniedContext.get(`/api/production/qc-inspections/?job_card=${job.id}`);
    expect(stillHiddenQC.status()).toBe(200);
    const stillHiddenPayload = await stillHiddenQC.json();
    expect(Array.isArray(stillHiddenPayload) ? stillHiddenPayload : stillHiddenPayload.results).toHaveLength(0);
  } finally {
    await deniedContext.dispose();
  }

  const transition = async (status, extra = {}) => {
    const response = await request.post(`/api/production/deliveries/${delivery.id}/transition/`, {
      headers: await csrf(request), data: { status, ...extra },
    });
    expect(response.status()).toBe(200, await response.text());
    return response.json();
  };

  const scheduled = await transition("scheduled", {
    scheduled_at: new Date(Date.now() + 86_400_000).toISOString(),
    assigned_staff: founder.id, notes: "Delivery scheduled by authorized Founder.",
  });
  expect(scheduled.status).toBe("scheduled");

  const dispatched = await transition("out_for_delivery", { notes: "Dispatched after schedule and assignment." });
  expect(dispatched.status).toBe("out_for_delivery");

  const delivered = await transition("delivered", {
    customer_confirmation: "Goods received and acknowledged by customer.",
    evidence_file: evidence.id,
  });
  expect(delivered.status).toBe("delivered");
  expect(delivered.delivered_at).toBeTruthy();

  const installationPending = await transition("installation_pending", { notes: "Site installation pending." });
  expect(installationPending.status).toBe("installation_pending");

  const installed = await transition("installation_completed", {
    customer_confirmation: "Installation completed and accepted by customer.",
    evidence_file: evidence.id,
  });
  expect(installed.status).toBe("installation_completed");
  expect(installed.installation_completed_at).toBeTruthy();
  expect(installed.events).toHaveLength(6);

  const history = await request.get(`/api/production/deliveries/${delivery.id}/`);
  expect(history.status()).toBe(200);
  const finalRecord = await history.json();
  expect(finalRecord.events.map((event) => event.to_status)).toEqual([
    "ready", "scheduled", "out_for_delivery", "delivered",
    "installation_pending", "installation_completed",
  ]);

  const immutableUpdate = await request.patch(`/api/production/qc-inspections/${passedInspection.id}/`, {
    headers: await csrf(request), data: { remarks: "Attempt to rewrite immutable QC history." },
  });
  expect(immutableUpdate.status()).toBe(405);
});
