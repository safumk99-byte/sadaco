from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import (
    AuditEvent,
    Department,
    Customer,
    Division,
    Enquiry,
    FollowUp,
    StaffDivision,
    StaffProfile,
    Role, Permission, RolePermission, StaffRole,
)


class CRMActionAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.division = Division.objects.create(
            code="crm-actions", name="CRM Actions Division"
        )
        self.other_division = Division.objects.create(
            code="crm-other", name="CRM Other Division"
        )
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="crm-actions-user", password="test-password-123"
        )
        self.other_user = user_model.objects.create_user(
            username="crm-other-user", password="test-password-123"
        )
        self.staff = StaffProfile.objects.create(
            user=self.user, display_name="CRM Actions User"
        )
        self.other_staff = StaffProfile.objects.create(
            user=self.other_user, display_name="CRM Other User"
        )
        StaffDivision.objects.create(staff=self.staff, division=self.division)
        StaffDivision.objects.create(
            staff=self.other_staff, division=self.other_division
        )
        manager_role = Role.objects.create(code="crm-actions-manager", name="CRM Actions Manager")
        StaffRole.objects.create(staff=self.staff, role=manager_role, division=self.division)
        for code in [
            "crm.enquiry.view", "crm.enquiry.create", "crm.enquiry.update",
            "crm.enquiry.transition", "crm.enquiry.delete", "crm.followup.view", "crm.followup.create",
            "crm.followup.update", "crm.followup.delete", "crm.followup.complete",
            "crm.customer.view", "crm.customer.create", "crm.customer.update", "crm.customer.delete",
            "crm.communication.view", "crm.communication.create",
        ]:
            permission, _ = Permission.objects.get_or_create(
                code=code,
                defaults={"description": f"CRM API test grant: {code}"},
            )
            RolePermission.objects.create(role=manager_role, permission=permission)
        self.customer = Customer.objects.create(
            customer_code="CRM-ACTION-C1", display_name="CRM Action Customer"
        )
        self.enquiry = Enquiry.objects.create(
            enquiry_number="CRM-ACTION-E1",
            customer=self.customer,
            division=self.division,
            source=Enquiry.Source.PHONE,
            requested_product_service="Test service",
            created_by=self.staff,
        )
        self.follow_up = FollowUp.objects.create(
            enquiry=self.enquiry,
            due_at=timezone.now() + timezone.timedelta(days=1),
        )
        self.client.force_authenticate(self.user)

    def test_module_form_options_include_design_task_and_production_only_roles(self):
        user = get_user_model().objects.create_user(
            username="crm-options-operations-user", password="test-password-123"
        )
        staff = StaffProfile.objects.create(
            user=user, display_name="Operations Options User"
        )
        StaffDivision.objects.create(staff=staff, division=self.division)
        role = Role.objects.create(
            code="crm-options-operations-manager", name="Operations Options Manager"
        )
        StaffRole.objects.create(staff=staff, role=role, division=self.division)
        for code in (
            "design.manage", "task.manage", "production.jobcard.create",
            "production.stage.assign",
        ):
            permission, _ = Permission.objects.get_or_create(
                code=code, defaults={"description": f"Options test grant: {code}"}
            )
            RolePermission.objects.create(role=role, permission=permission)

        Department.objects.create(division=self.division, name="Operations Options Department")
        self.client.force_login(user)
        response = self.client.get("/api/crm-form-options/")

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            [row["id"] for row in response.json()["divisions"]],
            [str(self.division.pk)],
        )
        staff_ids = [row["id"] for row in response.json()["staff"]]
        self.assertIn(str(staff.pk), staff_ids)
        self.assertIn(str(self.staff.pk), staff_ids)
        self.assertNotIn(str(self.other_staff.pk), staff_ids)
        self.assertEqual(
            [row["division_id"] for row in response.json()["departments"]],
            [str(self.division.pk)],
        )

    def test_customer_update_audit_captures_all_business_contact_fields(self):
        response = self.client.patch(
            f"/api/customers/{self.customer.pk}/",
            {
                "display_name": "Updated CRM Customer",
                "mobile": "98765 43210",
                "whatsapp_mobile": "91234 56780",
                "email": "customer@example.com",
                "address": "12 Market Road",
                "location": "Kochi",
                "customer_type": "business",
                "notes": "Prefers email contact",
            },
            format="json",