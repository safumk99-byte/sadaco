import json

from django.contrib.auth.models import User
from django.test import Client, TestCase

from .models import StaffProfile


class StaffSessionAuthenticationTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.user = User.objects.create_user(username="crm.staff", password="Safe-test-pass-2026")
        self.profile = StaffProfile.objects.create(user=self.user, display_name="CRM Staff")

    def csrf_header(self):
        response = self.client.get("/api/auth/csrf/")
        self.assertEqual(response.status_code, 200)
        return {"HTTP_X_CSRFTOKEN": self.client.cookies["csrftoken"].value}

    def test_login_requires_csrf_and_returns_active_staff_identity(self):
        payload = json.dumps({"username": "crm.staff", "password": "Safe-test-pass-2026"})
        rejected = self.client.post("/api/auth/login/", data=payload, content_type="application/json")
        self.assertEqual(rejected.status_code, 403)

        headers = self.csrf_header()
        accepted = self.client.post(
            "/api/auth/login/", data=payload, content_type="application/json", **headers
        )
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(accepted.json()["id"], str(self.profile.pk))
        self.assertEqual(accepted.json()["display_name"], "CRM Staff")

        current = self.client.get("/api/auth/me/")
        self.assertEqual(current.status_code, 200)
        self.assertEqual(current.json()["username"], "crm.staff")

    def test_inactive_staff_profile_cannot_sign_in(self):
        self.profile.employment_status = StaffProfile.EmploymentStatus.INACTIVE
        self.profile.save(update_fields=["employment_status", "updated_at"])
        headers = self.csrf_header()
        response = self.client.post(
            "/api/auth/login/",
            data=json.dumps({"username": "crm.staff", "password": "Safe-test-pass-2026"}),
            content_type="application/json",
            **headers,
        )
        self.assertEqual(response.status_code, 403)

    def test_me_requires_active_staff_session_and_logout_clears_it(self):
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)
        headers = self.csrf_header()
        login_response = self.client.post(
            "/api/auth/login/",
            data=json.dumps({"username": "crm.staff", "password": "Safe-test-pass-2026"}),
            content_type="application/json",
            **headers,
        )
        self.assertEqual(login_response.status_code, 200)
        logout_headers = self.csrf_header()
        logout_response = self.client.post("/api/auth/logout/", data="{}", content_type="application/json", **logout_headers)
        self.assertEqual(logout_response.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)
