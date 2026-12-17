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

async function logout(request) {
  const response = await request.post("/api/auth/logout/", {
    headers: await csrf(request),
    data: {},
  });
  expect(response.status()).toBe(200, await response.text());
}

function localDate() {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

test("authenticated role matrix and finance statement reconciliation stay division-scoped", async ({ request }) => {
  const founder = await login(request, "live-e2e-founder", "Live-E2E-Founder-2026!");
  expect(founder.username).toBe("live-e2e-founder");

  const materialsResponse = await request.get("/api/inventory/materials/");
  expect(materialsResponse.status()).toBe(200);
  const materialPayload = await materialsResponse.json();
  const materials = Array.isArray(materialPayload) ? materialPayload : materialPayload.results;
  const materialA = materials.find((row) => row.material_code === "LIVE-E2E-MAT-A");
  const materialB = materials.find((row) => row.material_code === "LIVE-E2E-MAT-B");
  expect(materialA).toBeTruthy();
  expect(materialB).toBeTruthy();

  const today = localDate();
  const accountAResponse = await request.post("/api/finance/accounts/", {
    headers: await csrf(request),
    data: {
      division: materialA.division,
      account_type: "bank",
      account_name: "Live Acceptance Bank A",
      opening_balance: "500.00",
      opening_date: today,
      notes: "Authenticated role and reconciliation acceptance",
    },
  });
  expect(accountAResponse.status()).toBe(201, await accountAResponse.text());
  const accountA = await accountAResponse.json();

  const accountBResponse = await request.post("/api/finance/accounts/", {
    headers: await csrf(request),
    data: {
      division: materialB.division,
      account_type: "bank",
      account_name: "Live Acceptance Bank B",
      opening_balance: "750.00",
      opening_date: today,
    },
  });
  expect(accountBResponse.status()).toBe(201, await accountBResponse.text());
  const accountB = await accountBResponse.json();
  await logout(request);

  const manager = await login(request, "live-e2e-manager", "Live-E2E-Manager-2026!");
  expect(manager.username).toBe("live-e2e-manager");
  const identityResponse = await request.get("/api/auth/me/");
  expect(identityResponse.status()).toBe(200);
  const managerPermissions = (await identityResponse.json()).permissions;
  expect(managerPermissions).toContain("finance.cashbook.view");
  expect(managerPermissions).toContain("finance.expense.record");

  const accountsResponse = await request.get("/api/finance/accounts/");
  expect(accountsResponse.status()).toBe(200);
  const visibleAccounts = await accountsResponse.json();
  expect(visibleAccounts.some((row) => row.id === accountA.id)).toBe(true);
  expect(visibleAccounts.some((row) => row.id === accountB.id)).toBe(false);

  const crossDivisionReconciliation = await request.post("/api/finance/reconciliations/", {
    headers: await csrf(request),
    data: {
      account: accountB.id,
      period_start: today,
      period_end: today,
      statement_opening_balance: "750.00",
      statement_closing_balance: "750.00",
    },
  });
  expect(crossDivisionReconciliation.status()).toBe(403);

  const expenseResponse = await request.post("/api/finance/expenses/", {
    headers: await csrf(request),
    data: {
      division: materialA.division,
      expense_date: today,
      category: "Live E2E",
      description: "Statement reconciliation acceptance expense",
      amount: "45.00",
      payment_method: "bank",
      reference: "LIVE-E2E-RECON-EXP-001",
      notes: "Recorded by authorized manager",
    },
  });
  expect(expenseResponse.status()).toBe(201, await expenseResponse.text());
  const expense = await expenseResponse.json();
  expect(expense.approval_status).toBe("pending");
  expect(expense.approval_required).toBe(true);
  await logout(request);
  await login(request, "live-e2e-founder", "Live-E2E-Founder-2026!");
  const approvalResponse = await request.post(
    `/api/finance/expenses/${expense.id}/approval/`,
    {
      headers: await csrf(request),
      data: { decision: "approved", reason: "Founder approval for reconciliation fixture" },
    },
  );
  expect(approvalResponse.status()).toBe(200, await approvalResponse.text());
  expect((await approvalResponse.json()).approval_status).toBe("approved");
  await logout(request);
  await login(request, "live-e2e-manager", "Live-E2E-Manager-2026!");

  const reconciliationResponse = await request.post("/api/finance/reconciliations/", {
    headers: await csrf(request),
    data: {
      account: accountA.id,
      period_start: today,
      period_end: today,
      statement_opening_balance: "500.00",
      statement_closing_balance: "455.00",
      notes: "Live authenticated statement reconciliation",
    },
  });
  expect(reconciliationResponse.status()).toBe(201, await reconciliationResponse.text());
  const reconciliation = await reconciliationResponse.json();

  const lineResponse = await request.post(
    `/api/finance/reconciliations/${reconciliation.id}/lines/`,
    {
      headers: await csrf(request),
      data: {
        transaction_date: today,
        description: "Statement expense",
        reference: "BANK-EXP-45",
        direction: "debit",
        amount: "45.00",
      },
    },
  );
  expect(lineResponse.status()).toBe(201, await lineResponse.text());
  const line = await lineResponse.json();

  const matchResponse = await request.post(
    `/api/finance/reconciliations/${reconciliation.id}/lines/${line.id}/match/`,
    {
      headers: await csrf(request),
      data: { source_type: "expense", source_id: expense.id },
    },
  );
  expect(matchResponse.status()).toBe(200, await matchResponse.text());
  expect(await matchResponse.json()).toMatchObject({ matched: true });

  const completeResponse = await request.post(
    `/api/finance/reconciliations/${reconciliation.id}/complete/`,
    { headers: await csrf(request), data: {} },
  );
  expect(completeResponse.status()).toBe(200, await completeResponse.text());
  expect(await completeResponse.json()).toMatchObject({
    status: "reconciled",
    book_closing_balance: "455.00",
    variance: "0.00",
  });

  await logout(request);
  const denied = await login(request, "live-e2e-no-permission", "Live-E2E-Denied-2026!");
  expect(denied.username).toBe("live-e2e-no-permission");
  const deniedAccounts = await request.get("/api/finance/accounts/");
  expect(deniedAccounts.status()).toBe(403);
  const deniedReconciliation = await request.post("/api/finance/reconciliations/", {
    headers: await csrf(request),
    data: {
      account: accountA.id,
      period_start: today,
      period_end: today,
      statement_opening_balance: "500.00",
      statement_closing_balance: "455.00",
    },
  });
  expect(deniedReconciliation.status()).toBe(403);
});
