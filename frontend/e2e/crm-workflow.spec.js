import { test, expect } from "@playwright/test";

test("staff can sign in and create a customer through the CRM workspace", async ({ page, context }) => {
  let signedIn = false;
  let customers = [];

  await context.addCookies([{
    name: "csrftoken",
    value: "e2e-csrf-token",
    domain: "127.0.0.1",
    path: "/",
    sameSite: "Lax",
  }]);

  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const method = request.method();

    if (path === "/api/auth/csrf/") {
      return route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
    }
    if (path === "/api/auth/login/" && method === "POST") {
      signedIn = true;
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ok: true }) });
    }
    if (path === "/api/auth/me/") {
      if (!signedIn) {
        return route.fulfill({ status: 401, contentType: "application/json", body: JSON.stringify({ detail: "Authentication required." }) });
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: "staff-e2e",
          username: "e2e.staff",
          display_name: "E2E Staff",
          roles: ["sales"],
          permissions: ["crm.customer.view", "crm.customer.create"],
          is_founder: false,
        }),
      });
    }
    if (path === "/api/crm-form-options/") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ divisions: [], customers: [], staff: [], enquiries: [], sources: [] }),
      });
    }
    if (path === "/api/customers/" && method === "GET") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(customers) });
    }
    if (path === "/api/customers/" && method === "POST") {
      const payload = request.postDataJSON();
      const customer = {
        id: "customer-e2e-1",
        ...payload,
        is_active: true,
        order_history: [],
      };
      customers = [customer];
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(customer) });
    }
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([]) });
  });

  await page.goto("/");
  await page.getByLabel("Username").fill("e2e.staff");
  await page.getByLabel("Password").fill("test-password");
  await page.getByRole("button", { name: "Sign in" }).click();

  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  await page.getByRole("button", { name: /Customers/ }).first().click();
  await expect(page.getByRole("heading", { name: "Customers" })).toBeVisible();
  await page.getByRole("button", { name: /Add customer/ }).click();

  await page.getByLabel("Customer ID").fill("E2E-C-001");
  await page.getByLabel("Customer name").fill("Playwright Customer");
  await page.getByRole("button", { name: "Save customer" }).click();

  await expect(page.getByText("Playwright Customer")).toBeVisible();
  expect(customers).toHaveLength(1);
  expect(customers[0].customer_code).toBe("E2E-C-001");
});
