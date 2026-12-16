from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from .models import AuditEvent, Division, Role, StaffProfile, StaffRole


class JobCostingTemplateAPITests(TestCase):
    def setUp(self):
        self.division = Division.objects.create(code="template-a", name="Template Division A")
        user = get_user_model().objects.create_user(username="template-founder", password="test-password-123")
        self.founder = StaffProfile.objects.create(user=user, display_name="Template Founder")
        founder_role = Role.objects.create(code="founder", name="Founder")
        StaffRole.objects.create(staff=self.founder, role=founder_role)
        self.client = APIClient()
        self.client.force_authenticate(user)

    def test_founder_can_create_and_deactivate_a_template_without_assumed_prices(self):
        payload = {
            "division": str(self.division.pk),
            "name": "Acrylic Wall Décor",
            "product_type": "Acrylic wall décor",
            "description": "Reusable planning structure; enter current approved rates on each job.",
            "template_lines": [
                {"cost_type": "material", "description": "Acrylic sheet", "planned_area_sq_ft": "4"},
                {"cost_type": "laser_cutting", "description": "Laser cutting time", "planned_minutes": "15"},
                {"cost_type": "labour", "description": "Production labour", "planned_hours": "1.5"},
            ],
        }
        response = self.client.post("/api/finance/job-costing-templates/", payload, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(response.data["template_lines"]), 3)
        self.assertTrue(AuditEvent.objects.filter(
            entity_type="JobCostingTemplate", entity_id=response.data["id"],
            action="template_created",
        ).exists())

        denied_price = {**payload, "name": "Invalid template", "template_lines": [
            {"cost_type": "material", "description": "Acrylic", "amount": "500"}
        ]}
        invalid = self.client.post("/api/finance/job-costing-templates/", denied_price, format="json")
        self.assertEqual(invalid.status_code, 400)

        deactivated = self.client.patch("/api/finance/job-costing-templates/", {
            "id": response.data["id"], "is_active": False,
        }, format="json")
        self.assertEqual(deactivated.status_code, 200)
        self.assertFalse(deactivated.data["is_active"])

    def test_non_founder_cannot_create_costing_templates(self):
        user = get_user_model().objects.create_user(username="template-manager", password="test-password-123")
        staff = StaffProfile.objects.create(user=user, display_name="Template Manager")
        role = Role.objects.create(code="template-manager", name="Template Manager")
        StaffRole.objects.create(staff=staff, role=role, division=self.division)
        self.client.force_authenticate(user)
        response = self.client.post("/api/finance/job-costing-templates/", {
            "division": str(self.division.pk), "name": "Blocked",
            "template_lines": [{"cost_type": "material", "description": "Material"}],
        }, format="json")
        self.assertEqual(response.status_code, 403)


class JobPricingCalculatorTests(TestCase):
    def setUp(self):
        division = Division.objects.create(code="pricing-a", name="Pricing Division A")
        user = get_user_model().objects.create_user(username="pricing-founder", password="test-password-123")
        staff = StaffProfile.objects.create(user=user, display_name="Pricing Founder")
        role = Role.objects.create(code="founder", name="Founder")
        StaffRole.objects.create(staff=staff, role=role)
        self.division = division
        self.client = APIClient()
        self.client.force_authenticate(user)

    def test_markup_discount_calculates_margin_and_markup_without_persisting(self):
        response = self.client.post("/api/finance/pricing-calculator/", {
            "division": str(self.division.pk), "total_cost": "100",
            "quantity": "2", "pricing_mode": "percentage_markup",
            "markup_percentage": "20", "discount_percentage": "10",
        }, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["unit_cost"], "50")
        self.assertEqual(response.data["base_unit_price"], "60.0")
        self.assertEqual(response.data["final_unit_price"], "54.00")
        self.assertEqual(response.data["total_revenue"], "108.00")
        self.assertEqual(response.data["expected_profit"], "8.00")
        self.assertFalse(response.data["persisted"])

    def test_target_margin_must_be_below_one_hundred_percent(self):
        response = self.client.post("/api/finance/pricing-calculator/", {
            "division": str(self.division.pk), "total_cost": "100",
            "quantity": "1", "pricing_mode": "target_margin",
            "target_margin_percentage": "100",
        }, format="json")
        self.assertEqual(response.status_code, 400)
