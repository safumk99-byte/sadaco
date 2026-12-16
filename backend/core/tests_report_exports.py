from decimal import Decimal

from django.contrib.auth import get_user_model
from django.http import Http404
from django.test import TestCase
from django.urls import resolve, reverse
from rest_framework.exceptions import NotFound
from rest_framework.test import APIClient
from rest_framework.views import APIView
from unittest.mock import patch

from .inventory_models import InventoryMaterial, MaterialRate
from .models import Division, Permission, Role, RolePermission, StaffDivision, StaffProfile, StaffRole
from .report_export_views import OperationalExportView


class OperationalExportTests(TestCase):
    def setUp(self):
        self.division = Division.objects.create(code="export-a", name="Export Division A")
        self.other_division = Division.objects.create(code="export-b", name="Export Division B")
        user = get_user_model().objects.create_user(username="export-manager", password="test-password-123")
        self.staff = StaffProfile.objects.create(user=user, display_name="Export Manager")
        StaffDivision.objects.create(staff=self.staff, division=self.division)
        role = Role.objects.create(code="export-manager-role", name="Export Manager")
        StaffRole.objects.create(staff=self.staff, role=role, division=self.division)
        permission, _ = Permission.objects.get_or_create(
            code="inventory.rate.view", defaults={"description": "inventory.rate.view"}
        )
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
        self.export_url = reverse("operational-report-export", kwargs={"dataset": "material-rates"})


    def test_000_trace_export_not_found_origin(self):
        original_handle_exception = APIView.handle_exception

        def rethrow_not_found(view, exc):
            if isinstance(exc, (Http404, NotFound)):
                raise exc
            return original_handle_exception(view, exc)

        with patch.object(APIView, "handle_exception", new=rethrow_not_found):
            response = self.client.get(self.export_url, {"format": "csv"})
        self.assertEqual(response.status_code, 200, response.content[:1000])

    def test_export_url_resolves_to_operational_export_view(self):
        match = resolve(self.export_url)
        self.assertIs(match.func.view_class, OperationalExportView)

    def test_material_rate_export_supports_csv_and_xlsx_with_division_isolation(self):
        csv_response = self.client.get(self.export_url, {"format": "csv"})
        self.assertIs(
            csv_response.wsgi_request.resolver_match.func.view_class,
            OperationalExportView,
            f"Unexpected route: {csv_response.wsgi_request.resolver_match}",
        )
        self.assertEqual(csv_response.status_code, 200, csv_response.content[:1000])
        self.assertTrue(csv_response["Content-Type"].startswith("text/csv"))
        self.assertIn(b"EXP-ACR-3", csv_response.content)
        self.assertNotIn(b"OTHER-ACR-3", csv_response.content)

        xlsx_response = self.client.get(self.export_url, {"format": "xlsx"})
        self.assertEqual(xlsx_response.status_code, 200, xlsx_response.content[:1000])
        self.assertIn("spreadsheetml", xlsx_response["Content-Type"])
        self.assertTrue(xlsx_response.content.startswith(b"PK"))

    def test_export_rejects_out_of_scope_division_and_missing_permission(self):
        response = self.client.get(
            self.export_url, {"format": "csv", "division": str(self.other_division.pk)}
        )
        self.assertIs(
            response.wsgi_request.resolver_match.func.view_class,
            OperationalExportView,
            f"Unexpected route: {response.wsgi_request.resolver_match}",
        )
        self.assertEqual(response.status_code, 403, response.content[:1000])

        user = get_user_model().objects.create_user(username="export-no-access", password="test-password-123")
        no_access_staff = StaffProfile.objects.create(user=user, display_name="No Export Access")
        StaffDivision.objects.create(staff=no_access_staff, division=self.division)
        self.client.force_authenticate(user)
        denied = self.client.get(self.export_url, {"format": "csv"})
        self.assertEqual(denied.status_code, 403, denied.content[:1000])

