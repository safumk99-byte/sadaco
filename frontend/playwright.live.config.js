import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e-live",
  fullyParallel: false,
  // Live tests share one seeded PostgreSQL database and shared fixture identities.
  // Serialize workers to prevent cross-test session/data interference.
  workers: process.env.CI ? 1 : undefined,
  reporter: "list",
  use: {
    baseURL: "http://127.0.0.1:8000",
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: "cd ../backend && python manage.py runserver 127.0.0.1:8000 --noreload",
      url: "http://127.0.0.1:8000/api/auth/csrf/",
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
      env: {
        DJANGO_SECRET_KEY: "sadaco-live-e2e-only-secret-key",
        DJANGO_DEBUG: "true",
        DJANGO_ALLOWED_HOSTS: "127.0.0.1,localhost,testserver",
        CSRF_TRUSTED_ORIGINS: "http://127.0.0.1:4173",
        DJANGO_SESSION_COOKIE_SECURE: "false",
        DJANGO_CSRF_COOKIE_SECURE: "false",
      },
    },
    {
      command: "npm run dev -- --host 127.0.0.1 --port 4173",
      url: "http://127.0.0.1:4173/",
      reuseExistingServer: !process.env.CI,
      timeout: 30_000,
    },
  ],
});
