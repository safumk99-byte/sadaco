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

test("authenticated production API starts with real session", async ({ page }) => {
  await signIn(page);
  const identity = await api(page, "/api/auth/me/");
  expect(identity.status).toBe(200);
  expect(identity.payload.roles).toContain("live-e2e-manager-a");
});
