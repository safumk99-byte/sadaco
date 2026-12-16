import { defineConfig } from "@playwright/test";

const djangoEnv = {
  DJANGO_SECRET_KEY: "sadaco-live-e2e-only-secret-key",
  DJANGO_DEBUG: "true",
  DJANGO_ALLOWED_HOSTS: "127.0.0.1,localhost,testserver",
  DJANGO_SESSION_COOKIE_SECURE: "false",
  DJANGO_CSRF_COOKIE_SECURE: "false",
  CSRF_TRUSTED_ORIGINS: "http://127.0.0.1:5173",
};

export default defineConfig({
  testDir: "./e2e-live",
  fullyParallel: false,
  // These live workflows share the same seeded material rows; run files serially
  // to avoid cross-workflow PostgreSQL row-lock deadlocks.
  workers: 1,
  reporter: "list",
  use: {
    baseURL: "http://127.0.0.1:5173",
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: "cd ../backend && python manage.py seed_live_e2e && python manage.py runserver 127.0.0.1:8000 --noreload",
      url: "http://127.0.0.1:8000/api/auth/csrf/",
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
      env: djangoEnv,
    },
    {
      command: "npm run dev -- --host 127.0.0.1",
      url: "http://127.0.0.1:5173",
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
  ],
});
