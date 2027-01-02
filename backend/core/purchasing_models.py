from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from .models import Division, StaffProfile, UUIDModel, TimeStampedModel, staff_has_division_access
from .inventory_models import InventoryMaterial


class ImmutablePurchasingQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Purchasing history is immutable; use a controlled workflow action.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Purchasing history is immutable; use a controlled workflow action.")

    def bulk_create(self, objs, **kwargs):
        raise ValidationError("Purchasing records must be created through the validated workflow service.")

    def delete(self):
        raise ValidationError("Purchasing history cannot be deleted.")


class ImmutablePurchasingManager(models.Manager.from_queryset(ImmutablePurchasingQuerySet)):
    pass


class PurchaseRequestLineQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Purchase request lines cannot be changed through bulk updates; use a controlled draft workflow.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Purchase request lines cannot be changed through bulk updates; use a controlled draft workflow.")

    def bulk_create(self, objs, **kwargs):
        raise ValidationError("Purchase request lines must be created through the validated draft workflow.")

    def delete(self):
        if self.exclude(purchase_request__status="draft").exists():
            raise ValidationError("Submitted purchase request lines cannot be deleted.")
        return super().delete()


class PurchaseRequestLineManager(models.Manager.from_queryset(PurchaseRequestLineQuerySet)):
    pass


class Supplier(UUIDModel, TimeStampedModel):
    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="suppliers")
    supplier_code = models.CharField(max_length=60)
    name = models.CharField(max_length=180)
    contact_person = models.CharField(max_length=180, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    whatsapp = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    gst_number = models.CharField(max_length=30, blank=True)
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["division__name", "name"]
        constraints = [
            models.UniqueConstraint(fields=["division", "supplier_code"], name="uq_supplier_div_code"),
        ]
        indexes = [models.Index(fields=["division", "name"], name="ix_supplier_div_name")]

    def clean(self):
        if self.supplier_code:
            self.supplier_code = self.supplier_code.strip().upper()
        if self.name:
            self.name = self.name.strip()

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.supplier_code} — {self.name}"


class PurchaseRequest(UUIDModel, TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PENDING_APPROVAL = "pending_approval", "Pending Approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        CONVERTED = "converted", "Converted to Purchase Order"
        CANCELLED = "cancelled", "Cancelled"

    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="purchase_requests")
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="purchase_requests")
    request_number = models.CharField(max_length=60)
    requested_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="purchase_requests")
    required_by = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.DRAFT)
    submitted_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, null=True, blank=True, related_name="approved_purchase_requests")
    approved_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["division", "request_number"], name="uq_purchase_request_div_number"),
        ]
        indexes = [models.Index(fields=["division", "status", "created_at"], name="ix_purchase_request_status")]

    @property
    def estimated_total(self):
        lines = list(self.lines.all())
        if not lines or any(line.estimated_unit_rate is None for line in lines):
            return None
        return sum((line.quantity * line.estimated_unit_rate for line in lines), Decimal("0"))

    objects = ImmutablePurchasingManager()

    def clean(self):
        if self.supplier_id and self.supplier.division_id != self.division_id:
            raise ValidationError({"supplier": "Supplier must belong to the purchase request division."})
        if self.requested_by_id and self.division_id and not staff_has_division_access(self.requested_by_id, self.division_id):
            raise ValidationError({"requested_by": "Requester must belong to the purchase request division."})
        if not self._state.adding:
            previous = type(self).objects.get(pk=self.pk)
            immutable = ("division_id", "supplier_id", "request_number", "requested_by_id", "required_by", "notes")
            if any(getattr(previous, field) != getattr(self, field) for field in immutable):
                raise ValidationError("Purchase request header cannot be edited after creation; retain its audit history.")
            allowed = {
                self.Status.DRAFT: {self.Status.PENDING_APPROVAL, self.Status.CANCELLED},
                self.Status.PENDING_APPROVAL: {self.Status.APPROVED, self.Status.REJECTED, self.Status.CANCELLED},
                self.Status.APPROVED: {self.Status.CONVERTED, self.Status.CANCELLED},
                self.Status.REJECTED: set(),
                self.Status.CONVERTED: set(),
                self.Status.CANCELLED: set(),
            }
            if previous.status != self.status and self.status not in allowed[previous.status]:
                raise ValidationError({"status": "Invalid purchase request status transition."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


class PurchaseRequestLine(UUIDModel, TimeStampedModel):
    objects = PurchaseRequestLineManager()

    purchase_request = models.ForeignKey(PurchaseRequest, on_delete=models.PROTECT, related_name="lines")
    material = models.ForeignKey(InventoryMaterial, on_delete=models.PROTECT, related_name="purchase_request_lines")
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    estimated_unit_rate = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="ck_purchase_request_qty_positive"),
            models.CheckConstraint(condition=Q(estimated_unit_rate__isnull=True) | Q(estimated_unit_rate__gte=0), name="ck_purchase_request_rate_nonnegative"),
        ]

    def clean(self):
        if self.purchase_request_id and self.material_id and self.purchase_request.division_id != self.material.division_id:
            raise ValidationError({"material": "Requested material must belong to the purchase request division."})
        if self.purchase_request_id and self.purchase_request.status != PurchaseRequest.Status.DRAFT:
            raise ValidationError("Purchase request lines are locked after submission.")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.purchase_request.status != PurchaseRequest.Status.DRAFT:
            raise ValidationError("Submitted purchase request lines cannot be deleted.")
        super().delete(*args, **kwargs)


class PurchaseOrder(UUIDModel, TimeStampedModel):
    class Status(models.TextChoices):
        ISSUED = "issued", "Issued"
        PARTIALLY_RECEIVED = "partially_received", "Partially Received"
        RECEIVED = "received", "Received"
        CANCELLED = "cancelled", "Cancelled"

    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="purchase_orders")
    purchase_request = models.OneToOneField(PurchaseRequest, on_delete=models.PROTECT, related_name="purchase_order")
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="purchase_orders")
    purchase_order_number = models.CharField(max_length=60)
    order_date = models.DateField(default=timezone.localdate)
    expected_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.ISSUED)
    created_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="created_purchase_orders")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-order_date", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["division", "purchase_order_number"], name="uq_purchase_order_div_number"),
        ]
        indexes = [models.Index(fields=["division", "status", "order_date"], name="ix_purchase_order_status")]

    @property
    def total_amount(self):
        return sum((line.quantity * line.unit_rate for line in self.lines.all()), Decimal("0"))

    objects = ImmutablePurchasingManager()

    def clean(self):
        if self.purchase_request_id:
            if self.purchase_request.division_id != self.division_id or self.purchase_request.supplier_id != self.supplier_id:
                raise ValidationError("Purchase order must retain its approved request division and supplier.")
            if self.purchase_request.status not in {PurchaseRequest.Status.APPROVED, PurchaseRequest.Status.CONVERTED}:
                raise ValidationError({"purchase_request": "Only an approved purchase request can be converted to an order."})
        if self.created_by_id and self.division_id and not staff_has_division_access(self.created_by_id, self.division_id):
            raise ValidationError({"created_by": "Purchase order author must belong to the division."})
        if not self._state.adding:
            previous = type(self).objects.get(pk=self.pk)
            immutable = ("division_id", "purchase_request_id", "supplier_id", "purchase_order_number", "order_date", "expected_date", "created_by_id", "notes")
            if any(getattr(previous, field) != getattr(self, field) for field in immutable):
                raise ValidationError("Issued purchase order details cannot be edited.")
            allowed = {
                self.Status.ISSUED: {self.Status.PARTIALLY_RECEIVED, self.Status.RECEIVED, self.Status.CANCELLED},
                self.Status.PARTIALLY_RECEIVED: {self.Status.RECEIVED, self.Status.CANCELLED},
                self.Status.RECEIVED: set(),
                self.Status.CANCELLED: set(),
            }
            if previous.status != self.status and self.status not in allowed[previous.status]:
                raise ValidationError({"status": "Invalid purchase order status transition."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


class PurchaseOrderLine(UUIDModel):
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name="lines")
    request_line = models.OneToOneField(PurchaseRequestLine, on_delete=models.PROTECT, related_name="purchase_order_line")
    material = models.ForeignKey(InventoryMaterial, on_delete=models.PROTECT, related_name="purchase_order_lines")
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    unit_rate = models.DecimalField(max_digits=14, decimal_places=4)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="ck_purchase_order_qty_positive"),
            models.CheckConstraint(condition=Q(unit_rate__gte=0), name="ck_purchase_order_rate_nonnegative"),
        ]

    @property
    def total_amount(self):
        return self.quantity * self.unit_rate

    objects = ImmutablePurchasingManager()

    def clean(self):
        if self.purchase_order_id and self.request_line_id:
            if self.request_line.purchase_request_id != self.purchase_order.purchase_request_id:
                raise ValidationError({"request_line": "Purchase order line must originate from its approved request."})
            if self.material_id != self.request_line.material_id:
                raise ValidationError({"material": "Purchase order material must match the approved request line."})
            if self.quantity > self.request_line.quantity:
                raise ValidationError({"quantity": "Purchase order quantity cannot exceed the approved requested quantity."})
        if not self._state.adding:
            raise ValidationError("Purchase order lines are immutable after issue.")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Purchase order lines cannot be deleted.")


class SupplierInvoice(UUIDModel):
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="invoices")
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name="invoices")
    invoice_number = models.CharField(max_length=100)
    invoice_date = models.DateField()
    due_date = models.DateField(null=True, blank=True)
    total_amount = models.DecimalField(max_digits=16, decimal_places=2)
    variance_reason = models.TextField(blank=True)
    reference = models.CharField(max_length=180, blank=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="created_supplier_invoices")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-invoice_date", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["supplier", "invoice_number"], name="uq_supplier_invoice_number"),
            models.CheckConstraint(condition=Q(total_amount__gte=0), name="ck_supplier_invoice_amount_nonnegative"),
        ]
        indexes = [models.Index(fields=["supplier", "invoice_date"], name="ix_supplier_invoice_date")]

    @property
    def amount_paid(self):
        return self.payments.aggregate(total=models.Sum("amount"))["total"] or Decimal("0")

    @property
    def balance_due(self):
        return self.total_amount - self.amount_paid

    @property
    def payment_status(self):
        if self.amount_paid == 0:
            return "unpaid"
        if self.amount_paid >= self.total_amount:
            return "paid"
        return "partially_paid"

    objects = ImmutablePurchasingManager()

    def clean(self):
        if self.purchase_order_id and (self.supplier_id != self.purchase_order.supplier_id):
            raise ValidationError({"supplier": "Invoice supplier must match the purchase order supplier."})
        if self.total_amount != self.purchase_order.total_amount and not self.variance_reason.strip():
            raise ValidationError({"variance_reason": "Explain any difference between invoice and purchase order totals."})
        if not self._state.adding:
            raise ValidationError("Supplier invoices are immutable; record corrections through an authorized credit/debit adjustment.")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Supplier invoices cannot be deleted.")


class GoodsReceiptNote(UUIDModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        POSTED = "posted", "Posted"

    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="goods_receipt_notes")
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name="goods_receipts")
    supplier_invoice = models.ForeignKey(SupplierInvoice, on_delete=models.PROTECT, related_name="goods_receipts")
    grn_number = models.CharField(max_length=60)
    received_date = models.DateField(default=timezone.localdate)
    received_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="received_goods_notes")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    posted_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, null=True, blank=True, related_name="posted_goods_notes")
    posted_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-received_date", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["division", "grn_number"], name="uq_grn_div_number"),
        ]
        indexes = [models.Index(fields=["division", "status", "received_date"], name="ix_grn_div_status")]

    objects = ImmutablePurchasingManager()

    def clean(self):
        if self.purchase_order_id:
            if self.purchase_order.division_id != self.division_id:
                raise ValidationError({"purchase_order": "Purchase order must belong to this division."})
            if self.supplier_invoice_id and self.supplier_invoice.purchase_order_id != self.purchase_order_id:
                raise ValidationError({"supplier_invoice": "Invoice must belong to the selected purchase order."})
        if self.received_by_id and self.division_id and not staff_has_division_access(self.received_by_id, self.division_id):
            raise ValidationError({"received_by": "Receiver must belong to the division."})
        if not self._state.adding:
            previous = type(self).objects.get(pk=self.pk)
            if previous.status == self.Status.POSTED:
                raise ValidationError("Posted goods receipt notes are immutable.")
            immutable = ("division_id", "purchase_order_id", "supplier_invoice_id", "grn_number", "received_date", "received_by_id", "notes")
            if any(getattr(previous, field) != getattr(self, field) for field in immutable):
                raise ValidationError("Goods receipt note header cannot be edited after creation.")
            if previous.status != self.status and self.status != self.Status.POSTED:
                raise ValidationError({"status": "Invalid goods receipt status transition."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.status == self.Status.POSTED:
            raise ValidationError("Posted goods receipt notes cannot be deleted.")
        raise ValidationError("Goods receipt notes must be retained; cancel or correct through an audited workflow.")


class GoodsReceiptLine(UUIDModel):
    goods_receipt = models.ForeignKey(GoodsReceiptNote, on_delete=models.PROTECT, related_name="lines")
    purchase_order_line = models.ForeignKey(PurchaseOrderLine, on_delete=models.PROTECT, related_name="receipt_lines")
    received_quantity = models.DecimalField(max_digits=14, decimal_places=3)
    accepted_quantity = models.DecimalField(max_digits=14, decimal_places=3)
    rejected_quantity = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    discrepancy_reason = models.TextField(blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["goods_receipt", "purchase_order_line"], name="uq_grn_po_line"),
            models.CheckConstraint(condition=Q(received_quantity__gt=0), name="ck_grn_received_positive"),
            models.CheckConstraint(condition=Q(accepted_quantity__gte=0) & Q(rejected_quantity__gte=0), name="ck_grn_accepted_rejected_nonnegative"),
        ]

    objects = ImmutablePurchasingManager()

    def clean(self):
        if self.goods_receipt_id and self.purchase_order_line_id:
            if self.goods_receipt.purchase_order_id != self.purchase_order_line.purchase_order_id:
                raise ValidationError({"purchase_order_line": "Receipt line must belong to the selected purchase order."})
            if self.goods_receipt.status != GoodsReceiptNote.Status.DRAFT:
                raise ValidationError("Posted goods receipt lines are immutable.")
        if self.accepted_quantity + self.rejected_quantity != self.received_quantity:
            raise ValidationError({"received_quantity": "Received quantity must equal accepted plus rejected quantity."})
        if self.rejected_quantity > 0 and not self.discrepancy_reason.strip():
            raise ValidationError({"discrepancy_reason": "Explain the rejected quantity and discrepancy."})
        if not self._state.adding:
            previous = type(self).objects.get(pk=self.pk)
            if previous.goods_receipt.status != GoodsReceiptNote.Status.DRAFT:
                raise ValidationError("Posted goods receipt lines are immutable.")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.goods_receipt.status != GoodsReceiptNote.Status.DRAFT:
            raise ValidationError("Posted goods receipt lines cannot be deleted.")
        super().delete(*args, **kwargs)


class SupplierPayment(UUIDModel):
    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        BANK = "bank", "Bank"
        UPI = "upi", "UPI"
        OTHER = "other", "Other"

    supplier_invoice = models.ForeignKey(SupplierInvoice, on_delete=models.PROTECT, related_name="payments")
    payment_date = models.DateField(default=timezone.localdate)
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    method = models.CharField(max_length=12, choices=Method.choices)
    reference = models.CharField(max_length=180, blank=True)
    notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="recorded_supplier_payments")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-payment_date", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="ck_supplier_payment_positive"),
        ]
        indexes = [models.Index(fields=["payment_date", "method"], name="ix_supplier_payment_date")]

    objects = ImmutablePurchasingManager()

    def clean(self):
        if self.recorded_by_id and self.supplier_invoice_id and not staff_has_division_access(
            self.recorded_by_id, self.supplier_invoice.purchase_order.division_id
        ):
            raise ValidationError({"recorded_by": "Payment recorder must belong to the purchase order division."})
        if not self._state.adding:
            raise ValidationError("Supplier payments are immutable; post a separate adjustment or reversal.")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Supplier payments cannot be deleted.")
