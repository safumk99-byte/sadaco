import { test, expect } from "@playwright/test";

async function signIn(page, context, user, options, routeApi) {
  let signedIn = false;
  await context.addCookies([{ name: "csrftoken", value: "workflow-e2e-csrf", domain: "127.0.0.1", path: "/", sameSite: "Lax" }]);
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/api/auth/csrf/") return route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
    if (path === "/api/auth/login/" && request.method() === "POST") {
      signedIn = true;
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ok: true }) });
    }
    if (path === "/api/auth/me/") {
      if (!signedIn) return route.fulfill({ status: 401, contentType: "application/json", body: JSON.stringify({ detail: "Authentication required." }) });
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(user) });
    }
    if (path === "/api/crm-form-options/") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(options) });
    return routeApi(route, path, request);
  });
  await page.goto("/");
  await page.getByLabel("Username").fill("e2e.user");
  await page.getByLabel("Password").fill("test-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.locator("h1")).toHaveText("Overview");
}

test("manager can assign a staff task with division and deadline", async ({ page, context }) => {
  let createdTask = null;
  let tasks = [];
  const user = {
    id: "manager-e2e", staff_profile_id: "manager-e2e", username: "e2e.user", display_name: "E2E Manager",
    roles: ["manager"], permissions: ["task.manage"], is_founder: false,
  };
  const options = {
    divisions: [{ id: "division-1", name: "SADACO Creatives" }],
    staff: [{ id: "staff-e2e", name: "Assigned Staff", division_ids: ["division-1"] }],
    customers: [], enquiries: [], sources: [],
  };
  await signIn(page, context, user, options, async (route, path, request) => {
    if (path === "/api/staff-tasks/" && request.method() === "GET") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(tasks) });
    if (path === "/api/staff-tasks/" && request.method() === "POST") {
      createdTask = request.postDataJSON();
      const row = { id: "task-e2e-1", ...createdTask, assigned_to_name: "Assigned Staff", status: "assigned", updates: [] };
      tasks = [row];
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(row) });
    }
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([]) });
  });

  await page.getByRole("button", { name: /Staff tasks/ }).first().click();
  await expect(page.locator("h1")).toHaveText("Staff tasks");
  await page.getByRole("button", { name: /Assign task/ }).click();
  await page.getByLabel("Task ID").fill("TASK-E2E-001");
  await page.getByLabel("Division").selectOption("division-1");
  await page.getByLabel("Assigned employee").selectOption("staff-e2e");
  await page.getByLabel("Task title").fill("Prepare reception signage");
  await page.getByLabel("Instructions").fill("Prepare the approved signage artwork.");
  await page.getByRole("button", { name: "Assign task", exact: true }).click();

  await expect(page.getByText("TASK-E2E-001")).toBeVisible();
  expect(createdTask).toMatchObject({
    task_number: "TASK-E2E-001", division: "division-1", assigned_to: "staff-e2e",
    title: "Prepare reception signage", description: "Prepare the approved signage artwork.",
  });
});

test("assigned production staff can start and stop a work timer", async ({ page, context }) => {
  const job = {
    id: "job-e2e-1", job_number: "JOB-E2E-001", sales_order: "order-e2e-1",
    division: "division-1", department_name: "Production", status: "in_progress",
    stages: [{ id: "stage-e2e-1", sequence_number: 1, stage_name: "Design", assigned_to: "staff-e2e", assigned_to_name: "E2E Staff", status: "assigned", updates: [] }],
  };
  let timer = null;
  let startPayload = null;
  let stopCalls = 0;
  const user = {
    id: "staff-e2e", staff_profile_id: "staff-e2e", username: "e2e.user", display_name: "E2E Staff",
    roles: ["production_staff"], permissions: ["production.jobcard.view", "production.stage.view"], is_founder: false,
  };
  const options = { divisions: [{ id: "division-1", name: "SADACO Creatives" }], staff: [], customers: [], enquiries: [], sources: [] };
  await signIn(page, context, user, options, async (route, path, request) => {
    if (path === "/api/job-cards/" && request.method() === "GET") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([job]) });
    if (path === "/api/work-time/" && request.method() === "GET") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(timer ? [timer] : []) });
    if (path === "/api/work-time/start/" && request.method() === "POST") {
      startPayload = request.postDataJSON();
      timer = { id: "timer-e2e-1", job_card: job.id, production_stage: "stage-e2e-1", work_description: startPayload.work_description, started_at: "2026-12-04T02:00:00Z", ended_at: null };
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(timer) });
    }
    if (path === "/api/work-time/timer-e2e-1/stop/" && request.method() === "POST") {
      stopCalls += 1;
      timer = { ...timer, ended_at: "2026-12-04T02:30:00Z", duration_seconds: 1800 };
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(timer) });
    }
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([]) });
  });

  await page.getByRole("button", { name: /Production management/ }).first().click();
  await expect(page.locator("h1")).toHaveText("Production management");
  await page.getByRole("button", { name: "Manage production" }).click();
  await page.getByLabel("Stage").selectOption("stage-e2e-1");
  await page.getByLabel("Work description").fill("Prepare cutting files");
  await page.getByRole("button", { name: "Start timer" }).click();

  await expect(page.getByText("Timer running")).toBeVisible();
  expect(startPayload).toMatchObject({ job_card: "job-e2e-1", production_stage: "stage-e2e-1", work_description: "Prepare cutting files" });
  await page.getByRole("button", { name: "Stop timer" }).click();
  await expect(page.getByText(/1800 sec/)).toBeVisible();
  expect(stopCalls).toBe(1);
});
