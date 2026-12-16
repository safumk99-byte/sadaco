from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.test import TestCase, TransactionTestCase
from django.test import skipUnlessDBFeature
from django.utils import timezone

from .inventory_models import InventoryMaterial, MaterialRate, StockMovement
from .models import Division, Permission, Role, RolePermission, StaffDivision, StaffProfile, StaffRole
from .purchasing_models import Supplier, PurchaseRequest, PurchaseRequestLine, PurchaseOrder, SupplierInvoice, GoodsReceiptNote, SupplierPayment
from .inventory_services import reverse_stock_movement, stock_balance
from .purchasing_services import (
    create_purchase_request, submit_purchase_request, decide_purchase_request,
    convert_purchase_request_to_order, create_supplier_invoice,
    create_goods_receipt, post_goods_receipt, record_supplier_payment,
)




@skipUnlessDBFeature("has_select_for_update")
class SupplierPaymentConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.division = Division.objects.create(
            code="payment-race", name="Payment Race Division",
            manager_purchase_limit=Decimal("500.00"),
        )
        user = get_user_model().objects.create_user(
            username="payment-race-manager", password="test-password-123",
        )
        self.staff = StaffProfile.objects.create(user=user, display_name="Payment Race Manager")
        StaffDivision.objects.create(staff=self.staff, division=self.division)
        role = Role.objects.create(code="payment-race-role", name="Payment Race Manager")
        StaffRole.objects.create(staff=self.staff, role=role, division=self.division)
        for code in [
            "purchasing.request.create", "purchasing.request.submit",
            "purchasing.request.approve", "purchasing.order.create",
            "purchasing.invoice.create", "purchasing.payment.record",
        ]:
            permission, _ = Permission.objects.get_or_create(
                code=code, defaults={"description": code},
            )
            RolePermission.objects.get_or_create(role=role, permission=permission)
        supplier = Supplier.objects.create(
            division=self.division, supplier_code="RACE-SUP",
            name="Concurrency Test Supplier",
        )
        material = InventoryMaterial.objects.create(
            division=self.division, material_code="RACE-MAT",
            name="Concurrency Test Material", category="Test", unit="piece",
        )
        request = create_purchase_request(
            division_id=self.division.pk, supplier_id=supplier.pk,
            request_number="RACE-PR", required_by=None, notes="Concurrency test",
            lines=[{"material_id": material.pk, "quantity": "2",
                    "estimated_unit_rate": "100"}],
            actor=self.staff,
        )
        submit_purchase_request(request_id=request.pk, actor=self.staff)
        decide_purchase_request(request_id=request.pk, actor=self.staff, approve=True)
        line = request.lines.get()
        order = convert_purchase_request_to_order(
            request_id=request.pk, purchase_order_number="RACE-PO",
            order_date=timezone.localdate(), expected_date=None,
            rates=[{"request_line_id": str(line.pk), "unit_rate": "110"}],
            notes="", actor=self.staff,
        )
        self.invoice = create_supplier_invoice(
            purchase_order_id=order.pk, invoice_number="RACE-INV",
            invoice_date=timezone.localdate(), due_date=None,
            total_amount="100", variance_reason="Concurrency test invoice amount",
            reference="", notes="", actor=self.staff,
        )

    def test_concurrent_payments_cannot_overpay_the_same_invoice(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import close_old_connections, connections

        barrier = Barrier(2)

        def attempt_payment(reference):
            close_old_connections()
            try:
                actor = StaffProfile.objects.get(pk=self.staff.pk)
                invoice_id = self.invoice.pk
                barrier.wait(timeout=10)
                try:
                    record_supplier_payment(
                        invoice_id=invoice_id, payment_date=timezone.localdate(),
                        amount="60", method="bank", reference=reference,
                        notes="Concurrent payment test", actor=actor,
                    )
                    return "recorded"
                except ValidationError:
                    return "rejected"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(attempt_payment, ["RACE-PAY-1", "RACE-PAY-2"]))

        self.assertCountEqual(outcomes, ["recorded", "rejected"])
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.amount_paid, Decimal("60"))
        self.assertEqual(self.invoice.balance_due, Decimal("40"))
        self.assertEqual(self.invoice.payments.count(), 1)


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

    def test_purchase_request_rejects_non_finite_quantities_and_estimates(self):
        for field, values in (
            ("quantity", {"quantity": "NaN", "estimated_unit_rate": "100"}),
            ("estimated_unit_rate", {"quantity": "1", "estimated_unit_rate": "Infinity"}),
        ):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError):
                    create_purchase_request(
                        division_id=self.division.pk, supplier_id=self.supplier.pk,
                        request_number=f"PR-NONFINITE-{field}", required_by=None, notes="",
                        lines=[{"material_id": self.material.pk, **values}], actor=self.staff,
                    )
        self.assertEqual(PurchaseRequest.objects.filter(division=self.division).count(), 0)

    def test_purchase_order_rejects_non_finite_agreed_rate(self):
        request = self.create_request()
        submit_purchase_request(request_id=request.pk, actor=self.staff)
        decide_purchase_request(request_id=request.pk, actor=self.staff, approve=True)
        line = request.lines.get()
        with self.assertRaises(ValidationError):
            convert_purchase_request_to_order(
                request_id=request.pk, purchase_order_number="PO-NONFINITE",
                order_date=timezone.localdate(), expected_date=None,
                rates=[{"request_line_id": str(line.pk), "unit_rate": "Infinity"}],
                notes="", actor=self.staff,
            )
        self.assertEqual(PurchaseOrder.objects.filter(purchase_request=request).count(), 0)

    def test_supplier_invoice_rejects_non_finite_total(self):
        order = convert_purchase_request_to_order(
            request_id=draft.pk, purchase_order_number="PO-PERMISSION",
            order_date=timezone.localdate(), expected_date=None,
            rates=[{"request_line_id": str(line.pk), "unit_rate": "110"}],
            notes="", actor=self.staff,
        )
        with self.assertRaises(ValidationError):
            create_supplier_invoice(
                purchase_order_id=order.pk, invoice_number="INV-NONFINITE",
                invoice_date=timezone.localdate(), due_date=None, total_amount="NaN",
                variance_reason="", reference="", notes="", actor=self.staff,
            )
        self.assertEqual(SupplierInvoice.objects.filter(purchase_order=order).count(), 0)

    def test_goods_receipt_rejects_non_finite_quantities(self):
        order = self.approve_and_order(self.create_request())
        invoice = create_supplier_invoice(
            purchase_order_id=order.pk, invoice_number="INV-GRN-NONFINITE",
            invoice_date=timezone.localdate(), due_date=None, total_amount="220",
            variance_reason="", reference="", notes="", actor=self.staff,
        )
        line = order.lines.get()
        with self.assertRaises(ValidationError):
            create_goods_receipt(
                purchase_order_id=order.pk, supplier_invoice_id=invoice.pk,
                grn_number="GRN-NONFINITE", received_date=None,
                lines=[{"purchase_order_line_id": str(line.pk), "received_quantity": "NaN",
                        "accepted_quantity": "1", "rejected_quantity": "0"}],
                notes="", actor=self.staff,
            )
        self.assertEqual(GoodsReceiptNote.objects.filter(purchase_order=order).count(), 0)

    def test_supplier_payment_rejects_non_finite_amount(self):
        order = self.approve_and_order(self.create_request())
        invoice = create_supplier_invoice(
            purchase_order_id=order.pk, invoice_number="INV-PAY-NONFINITE",
            invoice_date=timezone.localdate(), due_date=None, total_amount="220",
            variance_reason="", reference="", notes="", actor=self.staff,
        )
        with self.assertRaises(ValidationError):
            record_supplier_payment(
                invoice_id=invoice.pk, payment_date=None, amount="Infinity",
                method="bank", reference="", notes="", actor=self.staff,
            )
        self.assertEqual(SupplierPayment.objects.filter(supplier_invoice=invoice).count(), 0)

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

    def test_purchase_request_line_bulk_create_cannot_bypass_validation(self):
        request = self.create_request()
        submit_purchase_request(request_id=request.pk, actor=self.staff)
        with self.assertRaisesMessage(ValidationError, "must be created through the validated draft workflow"):
            PurchaseRequestLine.objects.bulk_create([
                PurchaseRequestLine(
                    purchase_request=request, material=self.material,
                    quantity=Decimal("99"), estimated_unit_rate=Decimal("1"),
                )
            ])
        self.assertEqual(request.lines.count(), 1)
        self.assertEqual(request.lines.get().quantity, Decimal("2.000"))

    def test_immutable_purchasing_records_reject_bulk_create(self):
        request = self.create_request()
        with self.assertRaisesMessage(ValidationError, "created through the validated workflow service"):
            PurchaseOrder.objects.bulk_create([
                PurchaseOrder(
                    division=self.division, purchase_request=request,
                    supplier=self.supplier, purchase_order_number="PO-BULK",
                    created_by=self.staff,
                )
            ])
        self.assertFalse(PurchaseOrder.objects.filter(purchase_order_number="PO-BULK").exists())

    def test_submitted_purchase_request_lines_reject_queryset_delete(self):
        request = self.create_request()
        submit_purchase_request(request_id=request.pk, actor=self.staff)
        with self.assertRaisesMessage(ValidationError, "Submitted purchase request lines cannot be deleted"):
            request.lines.all().delete()
        self.assertEqual(request.lines.count(), 1)

    def test_submitted_purchase_request_lines_reject_queryset_mutation(self):
        request = self.create_request()
        submit_purchase_request(request_id=request.pk, actor=self.staff)
        line = request.lines.get()
        with self.assertRaisesMessage(ValidationError, "cannot be changed through bulk updates"):
            PurchaseRequest.objects.get(pk=request.pk).lines.update(quantity=Decimal("99"))
        line.refresh_from_db()
        self.assertEqual(line.quantity, Decimal("2.000"))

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
        self.assertEqual(order.status, PurchaseOrder.Status.PARTIALLY_RECEIVED)
        movement = StockMovement.objects.get(material=self.material)
        self.assertEqual(movement.quantity, Decimal("1.500"))
        self.assertEqual(movement.unit_rate, Decimal("110.0000"))
        self.assertEqual(movement.purchase_order_line_id, po_line.pk)
        self.assertEqual(movement.supplier_invoice_id, invoice.pk)
        self.assertEqual(movement.goods_receipt_note_id, receipt.pk)

    def test_posted_goods_receipt_cannot_post_stock_twice(self):
        order = self.approve_and_order(self.create_request())
        invoice = create_supplier_invoice(
            purchase_order_id=order.pk, invoice_number="INV-IDEMPOTENT-GRN",
            invoice_date=timezone.localdate(), due_date=None, total_amount="220",
            variance_reason="", reference="", notes="", actor=self.staff,
        )
        po_line = order.lines.get()
        receipt = create_goods_receipt(
            purchase_order_id=order.pk, supplier_invoice_id=invoice.pk,
            grn_number="GRN-IDEMPOTENT", received_date=timezone.localdate(),
            lines=[{"purchase_order_line_id": str(po_line.pk), "received_quantity": "2",
                "accepted_quantity": "2", "rejected_quantity": "0"}],
            notes="", actor=self.staff,
        )

        posted = post_goods_receipt(receipt_id=receipt.pk, actor=self.staff)
        self.assertEqual(posted.status, GoodsReceiptNote.Status.POSTED)
        self.assertEqual(
            StockMovement.objects.filter(
                goods_receipt_note=receipt,
                movement_type="purchase_receipt",
            ).count(),
            1,
        )

        with self.assertRaisesMessage(ValidationError, "Only draft goods receipts can be posted"):
            post_goods_receipt(receipt_id=receipt.pk, actor=self.staff)

        self.assertEqual(
            StockMovement.objects.filter(
                goods_receipt_note=receipt,
                movement_type="purchase_receipt",
            ).count(),
            1,
        )
        self.assertEqual(stock_balance(self.material), Decimal("2.000"))

    def test_goods_receipt_rejects_duplicate_purchase_order_lines_cleanly(self):
        request = self.create_request()
        order = self.approve_and_order(request)
        invoice = create_supplier_invoice(
            purchase_order_id=order.pk, invoice_number="INV-DUP-GRN",
            invoice_date=timezone.localdate(), due_date=None, total_amount="220",
            variance_reason="", reference="", notes="", actor=self.staff,
        )
        po_line = order.lines.get()
        row = {"purchase_order_line_id": str(po_line.pk), "received_quantity": "1",
            "accepted_quantity": "1", "rejected_quantity": "0"}
        with self.assertRaisesMessage(ValidationError, "A purchase order line may appear only once"):
            create_goods_receipt(
                purchase_order_id=order.pk, supplier_invoice_id=invoice.pk,
                grn_number="GRN-DUP-LINE", received_date=None,
                lines=[row, row], notes="", actor=self.staff,
            )
        self.assertFalse(GoodsReceiptNote.objects.filter(grn_number="GRN-DUP-LINE").exists())
        self.assertFalse(GoodsReceiptNote.objects.filter(purchase_order=order).exists())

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

    def test_purchase_receipt_reversal_preserves_grn_invoice_po_and_rate_history(self):
        order = self.approve_and_order(self.create_request())
        invoice = create_supplier_invoice(
            purchase_order_id=order.pk, invoice_number="INV-REVERSAL-AUDIT",
            invoice_date=timezone.localdate(), due_date=None, total_amount="220",
            variance_reason="", reference="", notes="", actor=self.staff,
        )
        po_line = order.lines.get()
        receipt = create_goods_receipt(
            purchase_order_id=order.pk, supplier_invoice_id=invoice.pk,
            grn_number="GRN-REVERSAL-AUDIT", received_date=timezone.localdate(),
            lines=[{
                "purchase_order_line_id": str(po_line.pk),
                "received_quantity": "2", "accepted_quantity": "2",
                "rejected_quantity": "0",
            }],
            notes="", actor=self.staff,
        )
        post_goods_receipt(receipt_id=receipt.pk, actor=self.staff)
        original = StockMovement.objects.get(goods_receipt_note=receipt)
        rate_history = MaterialRate.objects.filter(
            material=self.material, rate_type=MaterialRate.RateType.PURCHASE,
        ).get()

        reversal = reverse_stock_movement(
            movement_id=original.pk, actor=self.staff,
            reason="Reverse incorrectly posted purchase receipt.",
        )

        self.assertEqual(reversal.movement_type, StockMovement.MovementType.REVERSAL)
        self.assertEqual(reversal.reversal_of_id, original.pk)
        self.assertEqual(reversal.purchase_order_line_id, po_line.pk)
        self.assertEqual(reversal.supplier_invoice_id, invoice.pk)
        self.assertEqual(reversal.goods_receipt_note_id, receipt.pk)
        self.assertEqual(stock_balance(self.material), Decimal("0"))
        self.assertTrue(MaterialRate.objects.filter(pk=rate_history.pk).exists())
        self.assertEqual(MaterialRate.objects.filter(material=self.material).count(), 1)

        with self.assertRaises(ValidationError):
            StockMovement.objects.create(
                division=self.division, material=self.material,
                movement_type=StockMovement.MovementType.REVERSAL,
                direction=StockMovement.Direction.OUT, quantity=original.quantity,
                unit_rate=original.unit_rate, reversal_of=original,
                purchase_order_line=None, supplier_invoice=invoice,
                goods_receipt_note=receipt, created_by=self.staff,
                reason="Attempt to alter original purchase references.",
            )

    def test_purchasing_actions_require_each_specific_division_permission(self):
        denied_user = get_user_model().objects.create_user(
            username="purchase-no-permission", password="test-password-123",
        )
        denied_staff = StaffProfile.objects.create(
            user=denied_user, display_name="No Purchasing Permission",
        )
        StaffDivision.objects.create(staff=denied_staff, division=self.division)
        denied_role = Role.objects.create(
            code="purchase-no-permission-role", name="No Purchasing Permission",
        )
        StaffRole.objects.create(
            staff=denied_staff, role=denied_role, division=self.division,
        )

        draft = self.create_request()
        with self.assertRaisesMessage(ValidationError, "does not grant this purchasing action"):
            submit_purchase_request(request_id=draft.pk, actor=denied_staff)
        self.assertEqual(draft.status, PurchaseRequest.Status.DRAFT)

        submit_purchase_request(request_id=draft.pk, actor=self.staff)
        with self.assertRaisesMessage(ValidationError, "does not grant this purchasing action"):
            decide_purchase_request(request_id=draft.pk, actor=denied_staff, approve=True)
        self.assertEqual(draft.status, PurchaseRequest.Status.PENDING_APPROVAL)

        decide_purchase_request(request_id=draft.pk, actor=self.staff, approve=True)
        line = draft.lines.get()
        with self.assertRaisesMessage(ValidationError, "does not grant this purchasing action"):
            convert_purchase_request_to_order(
                request_id=draft.pk, purchase_order_number="PO-DENIED",
                order_date=timezone.localdate(), expected_date=None,
                rates=[{"request_line_id": str(line.pk), "unit_rate": "110"}],
                notes="", actor=denied_staff,
            )
        self.assertFalse(PurchaseOrder.objects.filter(purchase_order_number="PO-DENIED").exists())

        order = self.approve_and_order(self.create_request())
        with self.assertRaisesMessage(ValidationError, "does not grant this purchasing action"):
            create_supplier_invoice(
                purchase_order_id=order.pk, invoice_number="INV-DENIED",
                invoice_date=timezone.localdate(), due_date=None, total_amount="220",
                variance_reason="", reference="", notes="", actor=denied_staff,
            )
        self.assertFalse(SupplierInvoice.objects.filter(invoice_number="INV-DENIED").exists())

        invoice = create_supplier_invoice(
            purchase_order_id=order.pk, invoice_number="INV-PERMISSION",
            invoice_date=timezone.localdate(), due_date=None, total_amount="220",
            variance_reason="", reference="", notes="", actor=self.staff,
        )
        po_line = order.lines.get()
        with self.assertRaisesMessage(ValidationError, "does not grant this purchasing action"):
            create_goods_receipt(
                purchase_order_id=order.pk, supplier_invoice_id=invoice.pk,
                grn_number="GRN-DENIED", received_date=None,
                lines=[{"purchase_order_line_id": str(po_line.pk),
                        "received_quantity": "1", "accepted_quantity": "1",
                        "rejected_quantity": "0"}],
                notes="", actor=denied_staff,
            )
        self.assertFalse(GoodsReceiptNote.objects.filter(grn_number="GRN-DENIED").exists())

        with self.assertRaisesMessage(ValidationError, "does not grant this purchasing action"):
            record_supplier_payment(
                invoice_id=invoice.pk, payment_date=None, amount="10",
                method="bank", reference="DENIED", notes="", actor=denied_staff,
            )
        self.assertEqual(SupplierPayment.objects.filter(supplier_invoice=invoice).count(), 0)
