import csv
from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from .inventory_models import InventoryMaterial, StockMovement
from .models import Division, Permission, Role, RolePermission, StaffDivision, StaffProfile, StaffRole
from .purchasing_models import (
    PurchaseOrder, PurchaseOrderLine, PurchaseRequest, PurchaseRequestLine, Supplier,
)


class ExportLedgerReconciliationTests(TestCase):
    def setUp(self):
        self.division = Division.objects.create(code="recon-a", name="Reconciliation Division")
        user = get_user_model().objects.create_user(username="export-recon", password="test-password-123")
        self.staff = StaffProfile.objects.create(user=user, display_name="Export Reconciliation")
        StaffDivision.objects.create(staff=self.staff, division=self.division)
        role = Role.objects.create(code="export-recon-role", name="Export Reconciliation")
        StaffRole.objects.create(staff=self.staff, role=role, division=self.division)
        for code in ("purchasing.order.view", "inventory.stock.view", "finance.cashbook.view"):
            permission, _ = Permission.objects.get_or_create(
                code=code, defaults={"description": code}
            )
            RolePermission.objects.get_or_create(role=role, permission=permission)
        self.client = APIClient()
        self.client.force_authenticate(user)
        self.material_a = InventoryMaterial.objects.create(
            division=self.division, material_code="REC-A", name="Reconciliation Acrylic A",
            category="Acrylic", unit="sheet",
        )
        self.material_b = InventoryMaterial.objects.create(
            division=self.division, material_code="REC-B", name="Reconciliation Acrylic B",
            category="Acrylic", unit="sheet",
        )

    def test_purchase_export_line_totals_reconcile_to_purchase_order_ledger(self):
        supplier = Supplier.objects.create(
            division=self.division, supplier_code="REC-SUP", name="Reconciliation Supplier"
        )
        request = PurchaseRequest.objects.create(
            division=self.division, supplier=supplier, request_number="REC-REQ",
            requested_by=self.staff, status=PurchaseRequest.Status.DRAFT,
        )
        request_line_a = PurchaseRequestLine.objects.create(
            purchase_request=request, material=self.material_a, quantity=Decimal("2.000"),
            estimated_unit_rate=Decimal("10.0000"),
        )
        request_line_b = PurchaseRequestLine.objects.create(
            purchase_request=request, material=self.material_b, quantity=Decimal("3.000"),
            estimated_unit_rate=Decimal("20.0000"),
        )
        request.status = PurchaseRequest.Status.PENDING_APPROVAL
        request.submitted_at = timezone.now()
        request.save()
        request.status = PurchaseRequest.Status.APPROVED
        request.approved_by = self.staff
        request.approved_at = timezone.now()
        request.save()
        order = PurchaseOrder.objects.create(
            division=self.division, purchase_request=request, supplier=supplier,
            purchase_order_number="REC-PO", order_date="2026-12-20",
            status=PurchaseOrder.Status.ISSUED, created_by=self.staff,
        )
        PurchaseOrderLine.objects.create(
            purchase_order=order, request_line=request_line_a, material=self.material_a,
            quantity=Decimal("2.000"), unit_rate=Decimal("10.0000"),
        )
        PurchaseOrderLine.objects.create(
            purchase_order=order, request_line=request_line_b, material=self.material_b,
            quantity=Decimal("3.000"), unit_rate=Decimal("20.0000"),
        )

        response = self.client.get(
            reverse("operational-report-export", kwargs={"dataset": "purchases"}),
            {"export_format": "csv", "date_from": "2026-12-20", "date_to": "2026-12-20"},
        )
        self.assertEqual(response.status_code, 200, response.content[:1000])
        rows = list(csv.DictReader(StringIO(response.content.decode("utf-8"))))
        source_lines = list(PurchaseOrderLine.objects.filter(purchase_order=order))
        exported_total = sum((Decimal(row["line_total"]) for row in rows), Decimal("0"))
        source_total = sum((line.total_amount for line in source_lines), Decimal("0"))
        self.assertEqual(len(rows), len(source_lines))
        self.assertEqual(exported_total, source_total)
        self.assertEqual(
            {row["material_code"] for row in rows},
            {self.material_a.material_code, self.material_b.material_code},
        )

        empty = self.client.get(
            reverse("operational-report-export", kwargs={"dataset": "purchases"}),
            {"export_format": "csv", "date_from": "2027-01-01"},
        )
        self.assertEqual(empty.status_code, 200, empty.content[:1000])
        self.assertEqual(
            list(csv.reader(StringIO(empty.content.decode("utf-8")))),
            [["division", "purchase_order", "supplier", "order_date", "expected_date",
              "status", "material_code", "material", "quantity", "unit_rate", "line_total"]],
        )

    def test_stock_export_signed_quantity_and_valuation_reconcile_to_movement_ledger(self):
        source_movements = [
            StockMovement.objects.create(
                division=self.division, material=self.material_a,
                movement_type=StockMovement.MovementType.OPENING,
                direction=StockMovement.Direction.IN, quantity=Decimal("10.000"),
                unit_rate=Decimal("5.0000"), movement_date="2026-12-20",
                reference="REC-OPEN", reason="Reconciliation opening", created_by=self.staff,
            ),
            StockMovement.objects.create(
                division=self.division, material=self.material_a,
                movement_type=StockMovement.MovementType.ADJUSTMENT_OUT,
                direction=StockMovement.Direction.OUT, quantity=Decimal("2.500"),
                unit_rate=Decimal("5.0000"), movement_date="2026-12-21",
                reference="REC-ISSUE", reason="Reconciliation issue", created_by=self.staff,
            ),
            StockMovement.objects.create(
                division=self.division, material=self.material_b,
                movement_type=StockMovement.MovementType.OPENING,
                direction=StockMovement.Direction.IN, quantity=Decimal("4.000"),
                unit_rate=Decimal("7.5000"), movement_date="2026-12-22",
                reference="REC-OPEN-B", reason="Reconciliation opening B", created_by=self.staff,
            ),
        ]
        response = self.client.get(
            reverse("operational-report-export", kwargs={"dataset": "stock"}),
            {"export_format": "csv", "date_from": "2026-12-20", "date_to": "2026-12-22"},
        )
        self.assertEqual(response.status_code, 200, response.content[:1000])
        rows = list(csv.DictReader(StringIO(response.content.decode("utf-8"))))
        self.assertEqual(len(rows), len(source_movements))
        exported_signed_qty = sum(
            (Decimal(row["quantity"]) * (1 if row["direction"] == StockMovement.Direction.IN else -1)
             for row in rows),
            Decimal("0"),
        )
        source_signed_qty = sum(
            (movement.quantity * (1 if movement.direction == StockMovement.Direction.IN else -1)
             for movement in source_movements),
            Decimal("0"),
        )
        self.assertEqual(exported_signed_qty, source_signed_qty)
        exported_value = sum(
            (Decimal(row["quantity"]) * Decimal(row["unit_rate"]) for row in rows),
            Decimal("0"),
        )
        source_value = sum(
            (movement.quantity * movement.unit_rate for movement in source_movements),
            Decimal("0"),
        )
        self.assertEqual(exported_value, source_value)
        self.assertEqual(
            {row["reference"] for row in rows},
            {"REC-OPEN", "REC-ISSUE", "REC-OPEN-B"},
        )

        empty = self.client.get(
            reverse("operational-report-export", kwargs={"dataset": "stock"}),
            {"export_format": "csv", "date_from": "2027-01-01"},
        )
        self.assertEqual(empty.status_code, 200, empty.content[:1000])
        self.assertEqual(
            list(csv.reader(StringIO(empty.content.decode("utf-8")))),
            [["division", "date", "material_code", "material", "movement_type",
              "direction", "quantity", "unit_rate", "job_number", "reference", "reason"]],
        )
