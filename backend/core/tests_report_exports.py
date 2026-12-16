from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from .inventory_models import InventoryMaterial, MaterialRate
from .models import Division, Permission, Role, RolePermission, StaffDivision, StaffProfile, StaffRole


class OperationalExportTests(TestCase):
    def setUp(self):
        self.division = Division.objects.create(code="export-a", name="Export Division A")
        self.other_division = Division.objects.create(code="export-b", name="Export Division B")
        user = get_user_model().objects.create_user(username="export-manager", password="test-password-123")
        self.staff = StaffProfile.objects.create(user=user, display_name="Export Manager")
        StaffDivision.objects.create(staff=self.staff, division=self.division)
        role = Role.objects.create(code="export-manager-role", name="Export Manager")
        StaffRole.objects.create(staff=self.staff, role=role, division=self.division)
        for code in ("inventory.rate.view",):
            permission, _ = Permission.objects.get_or_create(code=code, defaults={"description": code})
            RolePermission.objects.get_or_create(role=role, permission=permission)
        self.material = InventoryMaterial.objects.create(
            division=self.division, material_code="EXP-ACR-3", name="Export Acrylic",
            category="Acrylic", unit="sheet",
        )
        self.other_material = InventoryMaterial.objects.create(
            division=self.other_division, material_code="OTHER-ACR-3", name="Other Division Acrylic",
            category="Acrylic", unit="sheet",
        )
        MaterialRate.objects.create(
            material=self.material, rate_type=MaterialRate.RateType.PURCHASE,
            rate=Decimal("123.4500"), effective_from="2026-01-01",
            created_by=self.staff, source_reference="EXP-TEST",
        )
        # A separate division's rate must never leak into this user's export.
        other_user = get_user_model().objects.create_user(username="export-other", password="test-password-123")
        other_staff = StaffProfile.objects.create(user=other_user, display_name="Other Division User")
        StaffDivision.objects.create(staff=other_staff, division=self.other_division)
        MaterialRate.objects.create(
            material=self.other_material, rate_type=MaterialRate.RateType.PURCHASE,
            rate=Decimal("999.0000"), effective_from="2026-01-01",
            created_by=other_staff, source_reference="OTHER-TEST",
        )
        self.client = APIClient()
        self.client.force_authenticate(self.staff.user)

    def test_material_rate_export_supports_csv_and_xlsx_with_division_isolation(self):
        export_url = reverse("operational-report-export", kwargs={"dataset": "material-rates"})
        csv_response = self.client.get(export_url + "?format=csv")
        self.assertEqual(csv_response.status_code, 200, csv_response.content[:1000])
        self.assertEqual(csv_response["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn(b"EXP-ACR-3", csv_response.content)
        self.assertNotIn(b"OTHER-ACR-3", csv_response.content)

        xlsx_response = self.client.get(export_url + "?format=xlsx")
        self.assertEqual(xlsx_response.status_code, 200)
        self.assertIn("spreadsheetml", xlsx_response["Content-Type"])
        self.assertTrue(xlsx_response.content.startswith(b"PK"))

    def test_export_rejects_out_of_scope_division_and_missing_permission(self):
        response = self.client.get(
            f"/api/reports/exports/material-rates/?format=csv&division={self.other_division.pk}"
        )
        self.assertEqual(response.status_code, 403, response.content[:1000])

        user = get_user_model().objects.create_user(username="export-no-access", password="test-password-123")
        no_access_staff = StaffProfile.objects.create(user=user, display_name="No Export Access")
        StaffDivision.objects.create(staff=no_access_staff, division=self.division)
        self.client.force_authenticate(user)
        denied = self.client.get(export_url + "?format=csv")
        self.assertEqual(denied.status_code, 403)
