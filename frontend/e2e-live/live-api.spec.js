import { test, expect } from "@playwright/test";

test("live Django API serves CSRF and rejects anonymous session identity", async ({ request }) => {
  const csrf = await request.get("/api/auth/csrf/");
  expect(csrf.status()).toBe(200);
  expect(csrf.headers()["content-type"]).toContain("application/json");
  const csrfPayload = await csrf.json();
  expect(csrfPayload.csrfToken).toBeTruthy();

  const me = await request.get("/api/auth/me/");
  expect(me.status()).toBe(401);
  expect(await me.json()).toMatchObject({ detail: "Authentication required." });
});

test("live Django API rejects login with invalid credentials", async ({ request }) => {
  const csrf = await request.get("/api/auth/csrf/");
  expect(csrf.status()).toBe(200);

  const cookieHeader = request.storageState
    ? null
    : null;
  // APIRequestContext retains the CSRF cookie from the preceding request.
  const cookies = await request.storageState();
  const csrfCookie = cookies.cookies.find((cookie) => cookie.name === "csrftoken");
  expect(csrfCookie?.value).toBeTruthy();

  const response = await request.post("/api/auth/login/", {
    headers: { "X-CSRFToken": csrfCookie.value },
    data: { username: "missing-live-e2e-user", password: "invalid-test-password" },
  });
  expect(response.status()).toBe(400);
  expect(await response.json()).toMatchObject({ detail: "Invalid username or password." });
});
