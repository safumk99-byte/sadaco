from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.utils import timezone

from .inventory_models import InventoryMaterial, StockMovement
from .models import Division, Permission, Role, RolePermission, StaffDivision, StaffProfile, StaffRole
from .purchasing_models import Supplier, PurchaseRequest, PurchaseOrder, SupplierInvoice, GoodsReceiptNote, SupplierPayment
from .purchasing_services import (
    create_purchase_request, submit_purchase_request, decide_purchase_request,
    convert_purchase_request_to_order, create_supplier_invoice,
    create_goods_receipt, post_goods_receipt, record_supplier_payment,
)


class PurchasingWorkflowTests(TestCase):
    def setUp(self):
        self.division = Division.objects.create(
            code="purchase-a", name="Purchasing Division", manager_purchase_limit=Decimal("500.00")
        )
        user = get_user_model().objects.create_user(username="purchase-manager", password="test-password-123")
        self.staff = StaffProfile.objects.create(user=user, display_name="Purchase Manager")
        StaffDivision.objects.create(staff=self.staff, division=self.division)
        role = Role.objects.create(code="purchase-manager-role", name="Purchase Manager")
        StaffRole.objects.create(staff=self.staff, role=role, division=self.division)
        for code in [
            "purchasing.supplier.view", "purchasing.supplier.manage",
            "purchasing.request.view", "purchasing.order.view", "purchasing.receipt.view", "purchasing.request.create",
            "purchasing.request.submit", "purchasing.request.approve",
            "purchasing.order.create", "purchasing.invoice.create",
            "purchasing.receipt.create", "purchasing.receipt.post",
            "purchasing.payment.record", "purchasing.finance.view",
        ]:
            permission, _ = Permission.objects.get_or_create(code=code, defaults={"description": code})
            RolePermission.objects.get_or_create(role=role, permission=permission)
        self.supplier = Supplier.objects.create(
            division=self.division, supplier_code="SUP-001", name="Verified Sheet Supplier",
            phone="9000000000",
        )
        self.material = InventoryMaterial.objects.create(
            division=self.division, material_code="ACR-3-CLEAR", name="Acrylic 3mm",
            category="Acrylic", unit="sheet",
        )

    def create_request(self, quantity="2", estimated_rate="100"):
        return create_purchase_request(
            division_id=self.division.pk,
            supplier_id=self.supplier.pk,
            request_number="PR-001",
            required_by=None,
            notes="Material replenishment",
            lines=[{"material_id": self.material.pk, "quantity": quantity, "estimated_unit_rate": estimated_rate}],
            actor=self.staff,
        )

    def approve_and_order(self, request):
        submit_purchase_request(request_id=request.pk, actor=self.staff)
        decide_purchase_request(request_id=request.pk, actor=self.staff, approve=True)
        line = request.lines.get()
        return convert_purchase_request_to_order(
            request_id=request.pk,
            purchase_order_number="PO-001",
            order_date=timezone.localdate(),
            expected_date=None,
            rates=[{"request_line_id": str(line.pk), "unit_rate": "110.0000"}],
            notes="Approved purchase",
            actor=self.staff,
        )

    def test_request_approval_po_and_supplier_invoice_flow(self):
        request = self.create_request()
        self.assertEqual(request.estimated_total, Decimal("200"))
        submit_purchase_request(request_id=request.pk, actor=self.staff)
        request.refresh_from_db()
        self.assertEqual(request.status, PurchaseRequest.Status.PENDING_APPROVAL)
        decide_purchase_request(request_id=request.pk, actor=self.staff, approve=True)
        request.refresh_from_db()
        self.assertEqual(request.status, PurchaseRequest.Status.APPROVED)
        line = request.lines.get()
        order = convert_purchase_request_to_order(
            request_id=request.pk, purchase_order_number="PO-001",
            order_date=timezone.localdate(), expected_date=None,
            rates=[{"request_line_id": str(line.pk), "unit_rate": "110.0000"}],
            notes="", actor=self.staff,
        )
        self.assertEqual(order.total_amount, Decimal("220"))
        request.refresh_from_db()
        self.assertEqual(request.status, PurchaseRequest.Status.CONVERTED)
        invoice = create_supplier_invoice(
            purchase_order_id=order.pk, invoice_number="INV-001",
            invoice_date=timezone.localdate(), due_date=None, total_amount="220.00",
            variance_reason="", reference="INV-001", notes="", actor=self.staff,
        )
        self.assertEqual(invoice.balance_due, Decimal("220.00"))
        with self.assertRaises(ValidationError):
            SupplierInvoice.objects.filter(pk=invoice.pk).update(total_amount=Decimal("1"))
        with self.assertRaises(ValidationError):
            order.lines.filter(pk=order.lines.first().pk).update(unit_rate=Decimal("1"))
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("UPDATE core_supplierinvoice SET total_amount = %s WHERE id = %s", ["1", invoice.pk.hex])

    def test_purchase_request_requires_founder_if_estimate_missing_or_over_limit(self):
        missing = self.create_request(estimated_rate=None)
        submit_purchase_request(request_id=missing.pk, actor=self.staff)
        with self.assertRaises(ValidationError):
            decide_purchase_request(request_id=missing.pk, actor=self.staff, approve=True)
        over = create_purchase_request(
            division_id=self.division.pk, supplier_id=self.supplier.pk,
            request_number="PR-002", required_by=None, notes="Over limit",
            lines=[{"material_id": self.material.pk, "quantity": "6", "estimated_unit_rate": "100"}],
            actor=self.staff,
        )
        submit_purchase_request(request_id=over.pk, actor=self.staff)
        with self.assertRaises(ValidationError):
            decide_purchase_request(request_id=over.pk, actor=self.staff, approve=True)

    def test_purchase_order_actual_rate_cannot_exceed_manager_limit(self):
        request = self.create_request()
        submit_purchase_request(request_id=request.pk, actor=self.staff)
        decide_purchase_request(request_id=request.pk, actor=self.staff, approve=True)
        line = request.lines.get()
        with self.assertRaises(ValidationError):
            convert_purchase_request_to_order(
                request_id=request.pk, purchase_order_number="PO-OVER",
                order_date=timezone.localdate(), expected_date=None,
                rates=[{"request_line_id": str(line.pk), "unit_rate": "300"}],
                notes="", actor=self.staff,
            )
        request.refresh_from_db()
        self.assertEqual(request.status, PurchaseRequest.Status.APPROVED)

    def test_goods_receipt_posts_only_accepted_quantity_to_stock_ledger(self):
        request = self.create_request()
        order = self.approve_and_order(request)
        invoice = create_supplier_invoice(
            purchase_order_id=order.pk, invoice_number="INV-002",
            invoice_date=timezone.localdate(), due_date=None, total_amount="220",
            variance_reason="", reference="", notes="", actor=self.staff,
        )
        po_line = order.lines.get()
        receipt = create_goods_receipt(
            purchase_order_id=order.pk, supplier_invoice_id=invoice.pk,
            grn_number="GRN-001", received_date=timezone.localdate(),
            lines=[{"purchase_order_line_id": str(po_line.pk), "received_quantity": "2",
                "accepted_quantity": "1.5", "rejected_quantity": "0.5",
                "discrepancy_reason": "One damaged half sheet"}],
            notes="", actor=self.staff,
        )
        self.assertEqual(receipt.status, GoodsReceiptNote.Status.DRAFT)
        self.assertEqual(StockMovement.objects.filter(material=self.material).count(), 0)
        post_goods_receipt(receipt_id=receipt.pk, actor=self.staff)
        receipt.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(receipt.status, GoodsReceiptNote.Status.POSTED)
        self.assertEqual(order.status, PurchaseOrder.Status.RECEIVED)
        movement = StockMovement.objects.get(material=self.material)
        self.assertEqual(movement.quantity, Decimal("1.500"))
        self.assertEqual(movement.unit_rate, Decimal("110.0000"))
        self.assertEqual(movement.purchase_order_line_id, po_line.pk)
        self.assertEqual(movement.supplier_invoice_id, invoice.pk)
        self.assertEqual(movement.goods_receipt_note_id, receipt.pk)

    def test_receipt_cannot_exceed_ordered_quantity_across_grns(self):
        request = self.create_request()
        order = self.approve_and_order(request)
        invoice = create_supplier_invoice(
            purchase_order_id=order.pk, invoice_number="INV-003",
            invoice_date=timezone.localdate(), due_date=None, total_amount="220",
            variance_reason="", reference="", notes="", actor=self.staff,
        )
        po_line = order.lines.get()
        receipt = create_goods_receipt(
            purchase_order_id=order.pk, supplier_invoice_id=invoice.pk,
            grn_number="GRN-002", received_date=None,
            lines=[{"purchase_order_line_id": str(po_line.pk), "received_quantity": "1",
                "accepted_quantity": "1", "rejected_quantity": "0"}],
            notes="", actor=self.staff,
        )
        post_goods_receipt(receipt_id=receipt.pk, actor=self.staff)
        with self.assertRaises(ValidationError):
            create_goods_receipt(
                purchase_order_id=order.pk, supplier_invoice_id=invoice.pk,
                grn_number="GRN-003", received_date=None,
                lines=[{"purchase_order_line_id": str(po_line.pk), "received_quantity": "1.5",
                    "accepted_quantity": "1.5", "rejected_quantity": "0"}],
                notes="", actor=self.staff,
            )

    def test_invoice_variance_requires_explanation_and_payment_cannot_overpay(self):
        order = self.approve_and_order(self.create_request())
        with self.assertRaises(ValidationError):
            create_supplier_invoice(
                purchase_order_id=order.pk, invoice_number="INV-BAD",
                invoice_date=timezone.localdate(), due_date=None, total_amount="200",
                variance_reason="", reference="", notes="", actor=self.staff,
            )
        invoice = create_supplier_invoice(
            purchase_order_id=order.pk, invoice_number="INV-004",
            invoice_date=timezone.localdate(), due_date=None, total_amount="220",
            variance_reason="", reference="", notes="", actor=self.staff,
        )
        record_supplier_payment(invoice_id=invoice.pk, payment_date=None, amount="120",
            method="bank", reference="UTR-1", notes="", actor=self.staff)
        with self.assertRaises(ValidationError):
            record_supplier_payment(invoice_id=invoice.pk, payment_date=None, amount="101",
                method="bank", reference="UTR-2", notes="", actor=self.staff)
        invoice.refresh_from_db()
        self.assertEqual(invoice.balance_due, Decimal("100"))
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("UPDATE core_supplierpayment SET amount = %s WHERE supplier_invoice_id = %s", ["1", invoice.pk.hex])
        with self.assertRaises(ValidationError):
            SupplierPayment.objects.filter(supplier_invoice=invoice).update(amount=Decimal("1"))

    def test_supplier_and_request_are_division_scoped(self):
        other = Division.objects.create(code="purchase-b", name="Other Purchasing Division")
        other_supplier = Supplier.objects.create(division=other, supplier_code="SUP-X", name="Other Supplier")
        with self.assertRaises(ValidationError):
            create_purchase_request(
                division_id=self.division.pk, supplier_id=other_supplier.pk,
                request_number="PR-X", required_by=None, notes="",
                lines=[{"material_id": self.material.pk, "quantity": "1"}], actor=self.staff,
            )


    def test_two_draft_receipts_cannot_over_receive_when_posted(self):
        request = self.create_request()
        order = self.approve_and_order(request)
        invoice = create_supplier_invoice(
            purchase_order_id=order.pk, invoice_number="INV-DRAFTS",
            invoice_date=timezone.localdate(), due_date=None, total_amount="220",
            variance_reason="", reference="", notes="", actor=self.staff,
        )
        po_line = order.lines.get()
        def draft(number):
            return create_goods_receipt(
                purchase_order_id=order.pk, supplier_invoice_id=invoice.pk,
                grn_number=number, received_date=None,
                lines=[{"purchase_order_line_id": str(po_line.pk), "received_quantity": "1.5",
                    "accepted_quantity": "1.5", "rejected_quantity": "0"}],
                notes="", actor=self.staff,
            )
        first, second = draft("GRN-DRAFT-A"), draft("GRN-DRAFT-B")
        post_goods_receipt(receipt_id=first.pk, actor=self.staff)
        with self.assertRaises(ValidationError):
            post_goods_receipt(receipt_id=second.pk, actor=self.staff)
        second.refresh_from_db()
        self.assertEqual(second.status, GoodsReceiptNote.Status.DRAFT)
        self.assertEqual(StockMovement.objects.filter(material=self.material).count(), 1)
