import { test, expect } from "@playwright/test";

test("authorized staff can create a quotation draft with a priced item", async ({ page, context }) => {
  let signedIn = false;
  let quotations = [];
  let submittedQuotation = null;
  await context.addCookies([{ name: "csrftoken", value: "quotation-e2e-csrf", domain: "127.0.0.1", path: "/", sameSite: "Lax" }]);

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
        roles: ["manager"], permissions: ["quotation.view", "quotation.manage"],
        is_founder: false,
      }) });
    }
    if (path === "/api/crm-form-options/") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
      divisions: [{ id: "division-1", name: "SADACO Creatives" }],
      customers: [{ id: "customer-1", customer_code: "C-001", name: "Test Customer" }],
      staff: [], enquiries: [], sources: [],
    }) });
    if (path === "/api/quotations/" && request.method() === "GET") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(quotations) });
    if (path === "/api/quotations/" && request.method() === "POST") {
      submittedQuotation = request.postDataJSON();
      const record = {
        id: "quotation-e2e-1", quotation_number: submittedQuotation.quotation_number,
        customer_name: "Test Customer", division_name: "SADACO Creatives",
        issue_date: submittedQuotation.issue_date, valid_until: null,
        total_amount: 2500, status: "draft", requires_special_discount_approval: false,
      };
      quotations = [record];
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify({ ...record, items: [{ id: "item-e2e-1" }] }) });
    }
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([]) });
  });

  await page.goto("/");
  await page.getByLabel("Username").fill("e2e.manager");
  await page.getByLabel("Password").fill("test-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.locator("h1")).toHaveText("Overview");
  await page.getByRole("button", { name: /Quotations/ }).first().click();
  await expect(page.locator("h1")).toHaveText("Quotations");
  await page.getByRole("button", { name: /Create quotation/ }).click();

  await page.getByLabel("Quotation number").locator("input").fill("QT-E2E-001");
  await page.getByLabel("Customer").selectOption("customer-1");
  await page.getByLabel("Division").selectOption("division-1");
  await page.getByLabel("Description").locator("input").fill("Reception signage");
  await page.getByLabel("Quantity").locator("input").fill("2");
  await page.getByLabel("Unit price").locator("input").fill("1250");
  await page.getByRole("button", { name: "Save draft quotation" }).click();

  await expect(page.getByText("QT-E2E-001")).toBeVisible();
  expect(submittedQuotation.quotation_number).toBe("QT-E2E-001");
  expect(submittedQuotation.items).toHaveLength(1);
  expect(submittedQuotation.items[0]).toMatchObject({ description: "Reception signage", quantity: 2, unit_price: 1250 });
  expect(quotations[0].status).toBe("draft");
});
