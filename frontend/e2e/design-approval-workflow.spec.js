import { test, expect } from "@playwright/test";

test("design revision requires customer and manager approval before it is locked", async ({ page, context }) => {
  let signedIn = false;
  let revision = null;
  const user = {
    id: "manager-design-e2e", staff_profile_id: "manager-design-e2e",
    username: "design.manager", display_name: "Design Manager",
    roles: ["manager"], permissions: ["design.manage"], is_founder: false,
  };
  const design = {
    id: "design-e2e-1", sales_order: "order-e2e-1", title: "Reception signage",
    assigned_to_name: "Designer", status: "in_progress",
  };
  const order = {
    id: "order-e2e-1", order_number: "SO-E2E-001", customer_name: "E2E Customer",
    division: "division-e2e-1",
  };
  const options = {
    divisions: [{ id: "division-e2e-1", name: "SADACO Creatives" }],
    staff: [{ id: "designer-e2e-1", name: "Designer", division_ids: ["division-e2e-1"] }],
    customers: [], enquiries: [], sources: [],
  };
  await context.addCookies([{
    name: "csrftoken", value: "design-workflow-csrf",
    domain: "127.0.0.1", path: "/", sameSite: "Lax",
  }]);
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const method = request.method();
    const json = (body, status = 200) => route.fulfill({
      status, contentType: "application/json", body: JSON.stringify(body),
    });
    if (path === "/api/auth/csrf/") return json({});
    if (path === "/api/auth/login/" && method === "POST") {
      signedIn = true;
      return json({ ok: true });
    }
    if (path === "/api/auth/me/") {
      return signedIn ? json(user) : json({ detail: "Authentication required." }, 401);
    }
    if (path === "/api/crm-form-options/") return json(options);
    if (path === "/api/design-records/" && method === "GET") return json([design]);
    if (path === "/api/sales-orders/" && method === "GET") return json([order]);
    if (path === "/api/design-revisions/" && method === "GET") return json(revision ? [revision] : []);
    if (path === "/api/design-revisions/" && method === "POST") {
      revision = {
        id: "revision-e2e-1", design_record: design.id, revision_number: 1,
        status: "draft", locked_at: null, files: [],
        ...request.postDataJSON(),
      };
      return json(revision, 201);
    }
    if (path === "/api/design-revisions/revision-e2e-1/submit/" && method === "POST") {
      revision = { ...revision, status: "submitted" };
      return json(revision);
    }
    if (path === "/api/design-revisions/revision-e2e-1/approval/" && method === "POST") {
      const approval = request.postDataJSON();
      revision = {
        ...revision,
        customer_approved: approval.reviewer_type === "customer" || revision.customer_approved,
        manager_approved: approval.reviewer_type === "manager" || revision.manager_approved,
      };
      if (revision.customer_approved && revision.manager_approved) {
        revision = { ...revision, status: "approved", locked_at: "2026-12-04T02:00:00Z" };
      }
      return json(revision);
    }
    return json([]);
  });

  await page.goto("/");
  await page.getByLabel("Username").fill("design.manager");
  await page.getByLabel("Password").fill("test-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.locator("h1")).toHaveText("Overview");

  await page.getByRole("button", { name: /Design management/ }).first().click();
  await expect(page.locator("h1")).toHaveText("Design management");
  await page.getByRole("button", { name: "Revisions" }).click();
  await page.getByLabel("Change summary").fill("Initial approved production artwork");
  await page.getByRole("button", { name: "Create revision" }).click();
  await expect(page.getByText("Revision 1")).toBeVisible();

  await page.getByRole("table").getByRole("button", { name: "Submit", exact: true }).click();
  await page.getByLabel("Reviewer type").selectOption("customer");
  await page.getByRole("button", { name: "Record decision" }).click();
  await expect(page.getByText("Revision 1")).toBeVisible();

  await page.getByLabel("Reviewer type").selectOption("manager");
  await page.getByRole("button", { name: "Record decision" }).click();
  await expect(page.getByText("Approved", { exact: true })).toBeVisible();
  expect(revision).toMatchObject({ status: "approved", customer_approved: true, manager_approved: true });
  expect(revision.locked_at).toBeTruthy();
});
