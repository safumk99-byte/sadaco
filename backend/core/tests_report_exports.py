from decimal import Decimal
import csv
from io import StringIO, BytesIO
from openpyxl import load_workbook

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import resolve, reverse
from rest_framework.test import APIClient

from .inventory_models import InventoryMaterial, MaterialRate
from .models import Customer, Department, DepartmentRevenueAllocation, Division, Permission, Role, RolePermission, SalesOrder, StaffDivision, StaffProfile, StaffRole
from .inventory_models import StockMovement
from .purchasing_models import PurchaseOrder, PurchaseOrderLine, PurchaseRequest, PurchaseRequestLine, Supplier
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
        finance_permission, _ = Permission.objects.get_or_create(
            code="finance.cashbook.view", defaults={"description": "finance.cashbook.view"}
        )
        RolePermission.objects.get_or_create(role=role, permission=finance_permission)
        for code in ("purchasing.order.view", "inventory.stock.view"):
            permission, _ = Permission.objects.get_or_create(
                code=code, defaults={"description": code}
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


    def test_export_url_resolves_to_operational_export_view(self):
        match = resolve(self.export_url)
        self.assertIs(match.func.view_class, OperationalExportView)

    def test_material_rate_export_supports_csv_and_xlsx_with_division_isolation(self):
        csv_response = self.client.get(self.export_url, {"export_format": "csv"})
        self.assertIs(
            csv_response.wsgi_request.resolver_match.func.view_class,
            OperationalExportView,
            f"Unexpected route: {csv_response.wsgi_request.resolver_match}",
        )
        self.assertEqual(csv_response.status_code, 200, csv_response.content[:1000])
        self.assertTrue(csv_response["Content-Type"].startswith("text/csv"))
        self.assertIn(b"EXP-ACR-3", csv_response.content)
        self.assertNotIn(b"OTHER-ACR-3", csv_response.content)

        xlsx_response = self.client.get(self.export_url, {"export_format": "xlsx"})
        self.assertEqual(xlsx_response.status_code, 200, xlsx_response.content[:1000])
        self.assertIn("spreadsheetml", xlsx_response["Content-Type"])
        self.assertTrue(xlsx_response.content.startswith(b"PK"))

        pdf_response = self.client.get(self.export_url, {"export_format": "pdf"})
        self.assertEqual(pdf_response.status_code, 200, pdf_response.content[:1000])
        self.assertEqual(pdf_response["Content-Type"], "application/pdf")
        self.assertTrue(pdf_response.content.startswith(b"%PDF"))

    def test_material_rate_export_values_match_source_and_empty_filter_keeps_headers(self):
        csv_response = self.client.get(self.export_url, {"export_format": "csv"})
        self.assertEqual(csv_response.status_code, 200, csv_response.content[:1000])
        rows = list(csv.DictReader(StringIO(csv_response.content.decode("utf-8"))))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["division"], "Export Division A")
        self.assertEqual(rows[0]["material_code"], "EXP-ACR-3")
        self.assertEqual(rows[0]["material"], "Export Acrylic")
        self.assertEqual(rows[0]["rate_type"], MaterialRate.RateType.PURCHASE)
        self.assertEqual(rows[0]["rate"], "123.4500")
        self.assertEqual(rows[0]["effective_from"], "2026-01-01")
        self.assertEqual(rows[0]["source_reference"], "EXP-TEST")

        xlsx_response = self.client.get(self.export_url, {"export_format": "xlsx"})
        self.assertEqual(xlsx_response.status_code, 200, xlsx_response.content[:1000])
        workbook = load_workbook(BytesIO(xlsx_response.content), read_only=True, data_only=True)
        sheet = workbook["material-rates"]
        self.assertEqual(list(sheet.iter_rows(min_row=1, max_row=2, values_only=True))[1][1], "EXP-ACR-3")
        self.assertEqual(list(sheet.iter_rows(min_row=1, max_row=2, values_only=True))[1][7], "123.4500")
        workbook.close()

        empty_response = self.client.get(
            self.export_url, {"export_format": "csv", "date_from": "2027-01-01"}
        )
        self.assertEqual(empty_response.status_code, 200, empty_response.content[:1000])
        empty_rows = list(csv.reader(StringIO(empty_response.content.decode("utf-8"))))
        self.assertEqual(len(empty_rows), 1)
        self.assertEqual(empty_rows[0], [
            "division", "material_code", "material", "brand", "thickness",
            "variant", "rate_type", "rate", "effective_from", "source_reference",
        ])

    def test_export_rejects_malformed_and_reversed_date_filters(self):
        malformed = self.client.get(self.export_url, {"export_format": "csv", "date_from": "2026-13-40"})
        self.assertEqual(malformed.status_code, 400, malformed.content[:1000])
        self.assertIn(b"YYYY-MM-DD", malformed.content)

        non_padded = self.client.get(self.export_url, {"export_format": "csv", "date_from": "2026-1-1"})
        self.assertEqual(non_padded.status_code, 400, non_padded.content[:1000])

        reversed_range = self.client.get(
            self.export_url,
            {"export_format": "csv", "date_from": "2026-02-01", "date_to": "2026-01-01"},
        )
        self.assertEqual(reversed_range.status_code, 400, reversed_range.content[:1000])
        self.assertIn(b"date_to", reversed_range.content)

    def test_export_rejects_unsupported_format(self):
        response = self.client.get(self.export_url, {"export_format": "doc"})
        self.assertEqual(response.status_code, 400)

    def test_export_rejects_out_of_scope_division_and_missing_permission(self):
        response = self.client.get(
            self.export_url, {"export_format": "csv", "division": str(self.other_division.pk)}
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
        denied = self.client.get(self.export_url, {"export_format": "csv"})
        self.assertEqual(denied.status_code, 403, denied.content[:1000])



    def test_profitability_export_includes_department_allocation_rows_and_pending_status(self):
        department = Department.objects.create(division=self.division, name="Export Department")
        customer = Customer.objects.create(customer_code="EXP-CUST-PROFIT", display_name="Export Profit Customer")
        order = SalesOrder.objects.create(
            order_number="EXP-SO-PROFIT", customer=customer, division=self.division,
            order_date="2026-12-16", grand_total=Decimal("1250.00"),
            balance_due=Decimal("1250.00"), created_by=self.staff,
        )
        DepartmentRevenueAllocation.objects.create(
            sales_order=order, department=department, revision=1,
            amount=Decimal("1250.00"), allocated_by=self.staff,
        )
        url = reverse("operational-report-export", kwargs={"dataset": "profitability"})
        response = self.client.get(url, {"export_format": "csv"})
        self.assertEqual(response.status_code, 200, response.content[:1000])
        content = response.content.decode("utf-8")
        self.assertIn("department_gross_profit", content)
        self.assertIn("Export Department", content)
        self.assertIn("1250.00", content)
        self.assertIn("department", content)
        self.assertIn("pending_job_costing", content)

        xlsx = self.client.get(url, {"export_format": "xlsx"})
        self.assertEqual(xlsx.status_code, 200, xlsx.content[:1000])
        self.assertTrue(xlsx.content.startswith(b"PK"))
        self.assertEqual(xlsx["X-Export-Rows"], "2")

        pdf = self.client.get(url, {"export_format": "pdf"})
        self.assertEqual(pdf.status_code, 200, pdf.content[:1000])
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        self.assertEqual(pdf["X-Export-Rows"], "2")

    def test_purchase_and_stock_exports_match_persisted_source_values(self):
        supplier = Supplier.objects.create(division=self.division, supplier_code="EXP-SUP-1", name="Export Source Supplier")
        request = PurchaseRequest.objects.create(
            division=self.division, supplier=supplier, request_number="EXP-REQ-1",
            requested_by=self.staff, status=PurchaseRequest.Status.DRAFT,
        )
        request_line = PurchaseRequestLine.objects.create(
            purchase_request=request, material=self.material, quantity=Decimal("3.000"),
            estimated_unit_rate=Decimal("120.0000"),
        )
        from django.utils import timezone
        request.status = PurchaseRequest.Status.PENDING_APPROVAL
        request.submitted_at = timezone.now()
        request.save()
        request.status = PurchaseRequest.Status.APPROVED
        request.approved_by = self.staff
        request.approved_at = timezone.now()
        request.save()
        purchase_order = PurchaseOrder.objects.create(
            division=self.division, purchase_request=request, supplier=supplier,
            purchase_order_number="EXP-PO-1", order_date="2026-12-20", expected_date="2026-12-28",
            status=PurchaseOrder.Status.ISSUED, created_by=self.staff,
        )
        PurchaseOrderLine.objects.create(
            purchase_order=purchase_order, request_line=request_line, material=self.material,
            quantity=Decimal("3.000"), unit_rate=Decimal("123.4500"),
        )
        StockMovement.objects.create(
            division=self.division, material=self.material,
            movement_type=StockMovement.MovementType.OPENING, direction=StockMovement.Direction.IN,
            quantity=Decimal("7.500"), unit_rate=Decimal("123.4500"), movement_date="2026-12-21",
            reference="EXP-STOCK-OPEN", reason="Source-value export acceptance", created_by=self.staff,
        )

        purchases_url = reverse("operational-report-export", kwargs={"dataset": "purchases"})
        purchase_csv = self.client.get(purchases_url, {"export_format": "csv"})
        self.assertEqual(purchase_csv.status_code, 200, purchase_csv.content[:1000])
        purchase_rows = list(csv.DictReader(StringIO(purchase_csv.content.decode("utf-8"))))
        self.assertEqual(len(purchase_rows), 1)
        self.assertEqual(purchase_rows[0]["purchase_order"], "EXP-PO-1")
        self.assertEqual(purchase_rows[0]["supplier"], "Export Source Supplier")
        self.assertEqual(purchase_rows[0]["material_code"], "EXP-ACR-3")
        self.assertEqual(purchase_rows[0]["quantity"], "3.000")
        self.assertEqual(purchase_rows[0]["unit_rate"], "123.4500")
        self.assertEqual(purchase_rows[0]["line_total"], "370.3500000")

        stock_url = reverse("operational-report-export", kwargs={"dataset": "stock"})
        stock_csv = self.client.get(stock_url, {"export_format": "csv"})
        self.assertEqual(stock_csv.status_code, 200, stock_csv.content[:1000])
        stock_rows = list(csv.DictReader(StringIO(stock_csv.content.decode("utf-8"))))
        self.assertEqual(len(stock_rows), 1)
        self.assertEqual(stock_rows[0]["material_code"], "EXP-ACR-3")
        self.assertEqual(stock_rows[0]["movement_type"], StockMovement.MovementType.OPENING)
        self.assertEqual(stock_rows[0]["direction"], StockMovement.Direction.IN)
        self.assertEqual(stock_rows[0]["quantity"], "7.500")
        self.assertEqual(stock_rows[0]["unit_rate"], "123.4500")
        self.assertEqual(stock_rows[0]["reference"], "EXP-STOCK-OPEN")

        purchase_xlsx = self.client.get(purchases_url, {"export_format": "xlsx"})
        self.assertEqual(purchase_xlsx.status_code, 200, purchase_xlsx.content[:1000])
        purchase_book = load_workbook(BytesIO(purchase_xlsx.content), read_only=True, data_only=True)
        purchase_sheet = purchase_book["purchases"]
        purchase_values = list(purchase_sheet.iter_rows(min_row=1, max_row=2, values_only=True))
        purchase_record = dict(zip(purchase_values[0], purchase_values[1]))
        self.assertEqual(purchase_record["purchase_order"], "EXP-PO-1")
        self.assertEqual(purchase_record["supplier"], "Export Source Supplier")
        self.assertEqual(purchase_record["quantity"], "3.000")
        self.assertEqual(purchase_record["unit_rate"], "123.4500")
        self.assertEqual(purchase_record["line_total"], "370.3500000")
        purchase_book.close()

        stock_xlsx = self.client.get(stock_url, {"export_format": "xlsx"})
        self.assertEqual(stock_xlsx.status_code, 200, stock_xlsx.content[:1000])
        stock_book = load_workbook(BytesIO(stock_xlsx.content), read_only=True, data_only=True)
        stock_sheet = stock_book["stock"]
        stock_values = list(stock_sheet.iter_rows(min_row=1, max_row=2, values_only=True))
        stock_record = dict(zip(stock_values[0], stock_values[1]))
        self.assertEqual(stock_record["material_code"], "EXP-ACR-3")
        self.assertEqual(stock_record["movement_type"], StockMovement.MovementType.OPENING)
        self.assertEqual(stock_record["direction"], StockMovement.Direction.IN)
        self.assertEqual(stock_record["quantity"], "7.500")
        self.assertEqual(stock_record["unit_rate"], "123.4500")
        self.assertEqual(stock_record["reference"], "EXP-STOCK-OPEN")
        stock_book.close()

    def test_all_operational_datasets_support_all_export_formats(self):
        datasets = ("material-rates", "purchases", "stock", "job-costing", "profitability")
        formats = {
            "csv": ("text/csv", None),
            "xlsx": ("spreadsheetml", b"PK"),
            "pdf": ("application/pdf", b"%PDF"),
        }
        for dataset in datasets:
            url = reverse("operational-report-export", kwargs={"dataset": dataset})
            for export_format, (content_type, signature) in formats.items():
                with self.subTest(dataset=dataset, export_format=export_format):
                    response = self.client.get(url, {"export_format": export_format})
                    self.assertEqual(response.status_code, 200, response.content[:1000])
                    self.assertIn(content_type, response["Content-Type"])
                    self.assertIn(f"sadaco-{dataset}.{export_format}", response["Content-Disposition"])
                    if signature:
                        self.assertTrue(response.content.startswith(signature))
                    else:
                        self.assertIn(b"division", response.content)

    def test_every_dataset_rejects_cross_division_export_without_data_leak(self):
        datasets = ("material-rates", "purchases", "stock", "job-costing", "profitability")
        for dataset in datasets:
            url = reverse("operational-report-export", kwargs={"dataset": dataset})
            with self.subTest(dataset=dataset):
                response = self.client.get(
                    url, {"export_format": "csv", "division": str(self.other_division.pk)}
                )
                self.assertEqual(response.status_code, 403, response.content[:1000])




class JobCostingExportDateAlignmentTests(TestCase):
    def setUp(self):
        from .tests_production_api import ProductionAPITests
        ProductionAPITests.setUp(self)
        self.production_test_case = ProductionAPITests
        self.order.order_date = "2026-01-10"
        self.order.save(update_fields=["order_date"])

    def test_job_costing_export_uses_sales_order_period_like_finance_report(self):
        created = self.production_test_case.create_job_card(self, "EXPORT-PERIOD-JOB")
        self.assertEqual(created.status_code, 201, created.data)

        finance_url = reverse("finance-reports")
        finance_response = self.client.get(
            finance_url, {"date_from": "2026-01-01", "date_to": "2026-01-31"}
        )
        self.assertEqual(finance_response.status_code, 200, finance_response.data)
        self.assertEqual(finance_response.data["job_cost_coverage"]["orders"], 1)
        self.assertEqual(finance_response.data["job_cost_coverage"]["orders_with_job_cards"], 1)

        export_url = reverse("operational-report-export", kwargs={"dataset": "job-costing"})
        export_response = self.client.get(
            export_url,
            {"export_format": "csv", "date_from": "2026-01-01", "date_to": "2026-01-31"},
        )
        self.assertEqual(export_response.status_code, 200, export_response.content[:1000])
        rows = list(csv.DictReader(StringIO(export_response.content.decode("utf-8"))))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["job_number"], "EXPORT-PERIOD-JOB")
        self.assertEqual(rows[0]["order_number"], self.order.order_number)
