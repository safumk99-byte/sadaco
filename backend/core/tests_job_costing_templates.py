from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from .job_costing_models import JobLabourRate
from .models import AuditEvent, Department, Division, Permission, Role, RolePermission, StaffDivision, StaffProfile, StaffRole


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


    def test_department_finance_grant_cannot_read_division_costing_templates(self):
        template = self.client.post("/api/finance/job-costing-templates/", {
            "division": str(self.division.pk),
            "name": "Division-wide template",
            "template_lines": [{"cost_type": "material", "description": "Acrylic"}],
        }, format="json")
        self.assertEqual(template.status_code, 201, template.data)

        department = Department.objects.create(
            division=self.division, name="Template Department Scope"
        )
        user = get_user_model().objects.create_user(
            username="template-department-viewer", password="test-password-123"
        )
        staff = StaffProfile.objects.create(user=user, display_name="Department Finance Viewer")
        StaffDivision.objects.create(staff=staff, division=self.division)
        role = Role.objects.create(
            code="template-department-finance", name="Template Department Finance"
        )
        permission, _ = Permission.objects.get_or_create(
            code="finance.cashbook.view",
            defaults={"description": "View finance cashbook"},
        )
        RolePermission.objects.get_or_create(role=role, permission=permission)
        StaffRole.objects.create(
            staff=staff, role=role, division=self.division, department=department,
        )
        client = APIClient()
        client.force_authenticate(user)
        response = client.get(
            "/api/finance/job-costing-templates/",
            {"division": str(self.division.pk)},
        )
        self.assertEqual(response.status_code, 403, response.data)
        self.assertIn("restricted", str(response.data).lower())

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


    def test_fixed_profit_manual_wholesale_retail_and_bulk_modes(self):
        cases = (
            ("fixed_profit", {"fixed_profit_per_unit": "15"}, "130.00", "30.00"),
            ("manual", {"entered_unit_price": "60"}, "120.00", "20.00"),
            ("wholesale", {"entered_unit_price": "55"}, "110.00", "10.00"),
            ("retail", {"entered_unit_price": "75"}, "150.00", "50.00"),
            ("bulk", {"entered_unit_price": "52.50"}, "105.00", "5.00"),
        )
        for mode, extra, expected_revenue, expected_profit in cases:
            with self.subTest(mode=mode):
                response = self.client.post("/api/finance/pricing-calculator/", {
                    "division": str(self.division.pk), "total_cost": "100",
                    "quantity": "2", "pricing_mode": mode, **extra,
                }, format="json")
                self.assertEqual(response.status_code, 200, response.data)
                self.assertEqual(response.data["pricing_mode"], mode)
                self.assertEqual(Decimal(response.data["total_revenue"]), Decimal(expected_revenue))
                self.assertEqual(Decimal(response.data["expected_profit"]), Decimal(expected_profit))
                self.assertFalse(response.data["persisted"])


class SuppliedLabourRateSeedTests(TestCase):
    def setUp(self):
        self.division = Division.objects.create(code="labour-seed-a", name="Labour Seed Division")
        user = get_user_model().objects.create_user(username="labour-seed-founder", password="test-password-123")
        self.founder = StaffProfile.objects.create(user=user, display_name="Labour Seed Founder")
        role = Role.objects.create(code="founder", name="Founder")
        StaffRole.objects.create(staff=self.founder, role=role)
        self.client = APIClient()
        self.client.force_authenticate(user)

        for username, display_name in (
            ("labour-manager", "Abdul Basith"),
            ("labour-muhaimin", "Muhaimin Kadungapuram"),
            ("labour-junaid", "Junaid Edayur"),
            ("labour-ashiq", "Ashiq Wandoor"),
        ):
            employee_user = get_user_model().objects.create_user(username=username, password="test-password-123")
            employee = StaffProfile.objects.create(user=employee_user, display_name=display_name)
            StaffDivision.objects.create(staff=employee, division=self.division)

        for username, display_name in (
            ("labour-shibili", "Shibili"),
            ("labour-sakeer", "Sakeer NTR"),
        ):
            employee_user = get_user_model().objects.create_user(username=username, password="test-password-123")
            employee = StaffProfile.objects.create(user=employee_user, display_name=display_name)
            StaffDivision.objects.create(staff=employee, division=self.division)

    def test_supplied_salary_rates_are_seeded_once_with_source_audit(self):
        response = self.client.post("/api/finance/job-labour-rates/", {
            "action": "seed_supplied",
            "division": str(self.division.pk),
            "effective_from": "2026-12-16",
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["productive_hours_month"], "214.5")
        self.assertEqual(len(response.data["created"]), 4)
        self.assertEqual(
            JobLabourRate.objects.filter(
                division=self.division, staff__display_name__in=["Shibili", "Sakeer NTR"]
            ).count(),
            0,
        )
        rates = {
            row.staff.display_name: row.hourly_rate
            for row in JobLabourRate.objects.filter(division=self.division).select_related("staff")
        }
        self.assertEqual(rates, {
            "Abdul Basith": Decimal("116.5500"),
            "Muhaimin Kadungapuram": Decimal("69.9300"),
            "Junaid Edayur": Decimal("51.2800"),
            "Ashiq Wandoor": Decimal("46.6200"),
        })
        self.assertEqual(
            AuditEvent.objects.filter(entity_type="JobLabourRate", action="seeded_from_srs").count(),
            4,
        )

        repeated = self.client.post("/api/finance/job-labour-rates/", {
            "action": "seed_supplied",
            "division": str(self.division.pk),
            "effective_from": "2026-12-16",
        }, format="json")
        self.assertEqual(repeated.status_code, 200, repeated.data)
        self.assertEqual(repeated.data["created"], [])
        self.assertEqual(len(repeated.data["existing"]), 4)
        self.assertEqual(JobLabourRate.objects.filter(division=self.division).count(), 4)

    def test_supplied_rates_skip_staff_not_assigned_to_selected_division(self):
        staff = StaffProfile.objects.get(display_name="Abdul Basith")
        StaffDivision.objects.filter(staff=staff, division=self.division).delete()
        response = self.client.post("/api/finance/job-labour-rates/", {
            "action": "seed_supplied",
            "division": str(self.division.pk),
            "effective_from": "2026-12-16",
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        skipped = {row["employee"]: row["reason"] for row in response.data["skipped"]}
        self.assertEqual(skipped["Abdul Basith"], "employee is not assigned to this division")
        self.assertFalse(JobLabourRate.objects.filter(division=self.division, staff=staff).exists())


    def test_productive_hours_basis_is_founder_configurable(self):
        response = self.client.post("/api/finance/job-labour-rates/", {
            "action": "seed_supplied",
            "division": str(self.division.pk),
            "effective_from": "2026-12-17",
            "productive_hours_month": "200",
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["productive_hours_month"], "200")
        manager_rate = JobLabourRate.objects.get(
            division=self.division, staff__display_name="Abdul Basith",
            effective_from="2026-12-17",
        )
        self.assertEqual(manager_rate.hourly_rate, Decimal("125.0000"))
        self.assertIn("200", manager_rate.notes)


    def test_non_founder_cannot_seed_supplied_labour_rates(self):
        user = get_user_model().objects.create_user(username="labour-seed-denied", password="test-password-123")
        StaffProfile.objects.create(user=user, display_name="Labour Seed Denied")
        self.client.force_authenticate(user)
        response = self.client.post("/api/finance/job-labour-rates/", {
            "action": "seed_supplied",
            "division": str(self.division.pk),
            "effective_from": "2026-12-16",
        }, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(JobLabourRate.objects.filter(division=self.division).count(), 0)
