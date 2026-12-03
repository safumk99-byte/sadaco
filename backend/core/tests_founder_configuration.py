from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from .models import AuditEvent, Division, Department, Permission, Role, StaffProfile, StaffRole


class FounderConfigurationAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        User = get_user_model()
        self.founder_user = User.objects.create_user(username="config-founder", password="test-password-123")
        self.staff_user = User.objects.create_user(username="config-staff", password="test-password-123")
        self.founder = StaffProfile.objects.create(user=self.founder_user, display_name="Config Founder")
        self.staff = StaffProfile.objects.create(user=self.staff_user, display_name="Config Staff")
        founder_role = Role.objects.create(code="founder", name="Founder")
        StaffRole.objects.create(staff=self.founder, role=founder_role)
        self.client.force_authenticate(self.founder_user)

    def test_founder_can_configure_divisions_departments_roles_permissions_and_assignments(self):
        division_response = self.client.post("/api/founder-configuration/", {
            "action": "save_division", "code": "config-div", "name": "Configuration Division", "manager_discount_limit_percentage": "7.50",
        }, format="json")
        self.assertEqual(division_response.status_code, 200, division_response.data)
        division = Division.objects.get(code="config-div")

        department_response = self.client.post("/api/founder-configuration/", {
            "action": "save_department", "division_id": str(division.pk),
            "name": "Design", "description": "Design department",
        }, format="json")
        self.assertEqual(department_response.status_code, 200, department_response.data)
        department = Department.objects.get(division=division, name="Design")

        role_response = self.client.post("/api/founder-configuration/", {
            "action": "save_role", "code": "config-designer", "name": "Configured Designer",
        }, format="json")
        self.assertEqual(role_response.status_code, 200, role_response.data)
        role = Role.objects.get(code="config-designer")

        permission = Permission.objects.create(code="config.design.read", description="Read design workspace")
        permission_response = self.client.post("/api/founder-configuration/", {
            "action": "set_role_permissions", "role_id": str(role.pk),
            "permission_ids": [str(permission.pk)],
        }, format="json")
        self.assertEqual(permission_response.status_code, 200, permission_response.data)

        assignment_response = self.client.post("/api/founder-configuration/", {
            "action": "assign_role", "staff_id": str(self.staff.pk),
            "role_id": str(role.pk), "division_id": str(division.pk),
            "department_id": str(department.pk),
        }, format="json")
        self.assertEqual(assignment_response.status_code, 200, assignment_response.data)
        assignment = StaffRole.objects.get(staff=self.staff, role=role, department=department)
        self.assertEqual(assignment.granted_by_id, self.founder.pk)

        snapshot = self.client.get("/api/founder-configuration/")
        self.assertEqual(snapshot.status_code, 200)
        self.assertEqual(snapshot.data["divisions"][0]["name"], "Configuration Division")
        self.assertEqual(snapshot.data["divisions"][0]["manager_discount_limit_percentage"], Decimal("7.50"))
        configured_role = next(row for row in snapshot.data["roles"] if row["code"] == "config-designer")
        self.assertEqual(configured_role["permissions"][0]["code"], "config.design.read")
        self.assertTrue(AuditEvent.objects.filter(entity_type="StaffRole", action="role_assigned").exists())

        division_assignment = self.client.post("/api/founder-configuration/", {
            "action": "assign_division", "staff_id": str(self.staff.pk),
            "division_id": str(division.pk),
        }, format="json")
        self.assertEqual(division_assignment.status_code, 200, division_assignment.data)
        department_assignment = self.client.post("/api/founder-configuration/", {
            "action": "assign_department", "staff_id": str(self.staff.pk),
            "department_id": str(department.pk), "is_primary": True,
        }, format="json")
        self.assertEqual(department_assignment.status_code, 200, department_assignment.data)
        self.assertTrue(self.staff.divisions.filter(pk=division.pk).exists())
        self.assertTrue(self.staff.departments.filter(pk=department.pk, staffdepartment__is_primary=True).exists())

        revoke = self.client.post("/api/founder-configuration/", {
            "action": "revoke_role", "assignment_id": str(assignment.pk),
        }, format="json")
        self.assertEqual(revoke.status_code, 200, revoke.data)
        assignment.refresh_from_db()
        self.assertIsNotNone(assignment.valid_until)

    def test_non_founder_cannot_read_or_change_configuration(self):
        self.client.force_authenticate(self.staff_user)
        response = self.client.get("/api/founder-configuration/")
        self.assertEqual(response.status_code, 403)
        response = self.client.post("/api/founder-configuration/", {
            "action": "save_role", "code": "unauthorized-role", "name": "Unauthorized",
        }, format="json")
        self.assertEqual(response.status_code, 403)

    def test_founder_can_activate_and_deactivate_staff_with_audit_history(self):
        response = self.client.post("/api/founder-configuration/", {
            "action": "set_staff_status", "staff_id": str(self.staff.pk),
            "employment_status": "inactive",
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.staff.refresh_from_db()
        self.assertEqual(self.staff.employment_status, "inactive")
        self.assertTrue(AuditEvent.objects.filter(
            entity_type="StaffProfile", entity_id=self.staff.pk,
            action="employment_status_updated",
        ).exists())

        response = self.client.post("/api/founder-configuration/", {
            "action": "set_staff_status", "staff_id": str(self.staff.pk),
            "employment_status": "active",
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.staff.refresh_from_db()
        self.assertEqual(self.staff.employment_status, "active")
