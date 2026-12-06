import { test, expect } from "@playwright/test";

test("authorized staff can convert an accepted quotation into a sales order", async ({ page, context }) => {
  let signedIn = false;
  let createdOrder = null;
  const acceptedQuote = {
    id: "quotation-accepted-1", quotation_number: "QT-ACCEPTED-01",
    customer: "customer-1", customer_name: "Test Customer",
    division: "division-1", division_name: "SADACO Creatives",
    status: "accepted", total_amount: 12500,
  };
  let orders = [];
  await context.addCookies([{ name: "csrftoken", value: "order-e2e-csrf", domain: "127.0.0.1", path: "/", sameSite: "Lax" }]);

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
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
        id: "manager-e2e", username: "e2e.manager", display_name: "E2E Manager",
        roles: ["manager"], permissions: ["sales_order.view", "sales_order.manage"],
        is_founder: false,
      }) });
    }
    if (path === "/api/crm-form-options/") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
      divisions: [{ id: "division-1", name: "SADACO Creatives" }],
      customers: [{ id: "customer-1", customer_code: "C-001", name: "Test Customer" }],
      staff: [], enquiries: [], sources: [],
    }) });
    if (path === "/api/quotations/" && request.method() === "GET") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([acceptedQuote]) });
    if (path === "/api/sales-orders/" && request.method() === "GET") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(orders) });
    if (path === "/api/sales-orders/" && request.method() === "POST") {
      createdOrder = request.postDataJSON();
      const row = {
        id: "order-e2e-1", order_number: createdOrder.order_number,
        customer_name: "Test Customer", quotation_number: "QT-ACCEPTED-01",
        order_date: createdOrder.order_date, delivery_due_date: createdOrder.delivery_due_date,
        grand_total: 12500, advance_received: 0, balance_due: 12500,
        assignments: [], status: "advance_pending",
      };
      orders = [row];
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(row) });
    }
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([]) });
  });

  await page.goto("/");
  await page.getByLabel("Username").fill("e2e.manager");
  await page.getByLabel("Password").fill("test-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.locator("h1")).toHaveText("Overview");
  await page.getByRole("button", { name: /Sales orders/ }).first().click();
  await expect(page.locator("h1")).toHaveText("Sales orders");
  await page.getByRole("button", { name: /Create sales order/ }).click();

  await page.getByLabel("Order number").fill("SO-E2E-001");
  await page.getByLabel("Accepted quotation").selectOption("quotation-accepted-1");
  await page.getByRole("button", { name: "Create sales order", exact: true }).click();

  await expect(page.getByText("SO-E2E-001")).toBeVisible();
  expect(createdOrder).toMatchObject({ order_number: "SO-E2E-001", quotation: "quotation-accepted-1" });
  expect(orders[0].status).toBe("advance_pending");
});
