from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from .models import (
    AuditEvent,
    Division,
    JobCard,
    SalesOrder,
    StaffProfile,
    UUIDModel,
    TimeStampedModel,
    staff_has_division_access,
)


class InventoryMaterialQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Material master changes must pass model validation; use save().")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Material master changes must pass model validation; use save().")

    def bulk_create(self, objs, **kwargs):
        raise ValidationError("Materials must be created through the validated material workflow.")

    def delete(self):
        raise ValidationError("Material records cannot be bulk deleted; deactivate them through the material workflow.")


class InventoryMaterialManager(models.Manager.from_queryset(InventoryMaterialQuerySet)):
    pass


class InventoryMaterial(UUIDModel, TimeStampedModel):
    objects = InventoryMaterialManager()
    """Division-owned material master. Stock is derived only from the movement ledger."""

    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="inventory_materials")
    material_code = models.CharField(max_length=60)
    name = models.CharField(max_length=180)
    category = models.CharField(max_length=100)
    brand = models.CharField(max_length=120, blank=True)
    thickness_specification = models.CharField(max_length=180, blank=True)
    variant_colour = models.CharField(max_length=120, blank=True)
    unit = models.CharField(max_length=30)
    sheet_width_mm = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    sheet_height_mm = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    minimum_stock = models.DecimalField(max_digits=14, decimal_places=3, null=True, blank=True)
    storage_location = models.CharField(max_length=180, blank=True)
    is_active = models.BooleanField(default=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["division__name", "name", "material_code"]
        constraints = [
            models.UniqueConstraint(fields=["division", "material_code"], name="uq_inventory_material_div_code"),
            models.CheckConstraint(condition=Q(minimum_stock__isnull=True) | Q(minimum_stock__gte=0), name="ck_inventory_min_stock_nonnegative"),
            models.CheckConstraint(condition=Q(sheet_width_mm__isnull=True) | Q(sheet_width_mm__gt=0), name="ck_inventory_sheet_width_positive"),
            models.CheckConstraint(condition=Q(sheet_height_mm__isnull=True) | Q(sheet_height_mm__gt=0), name="ck_inventory_sheet_height_positive"),
        ]
        indexes = [
            models.Index(fields=["division", "category", "is_active"], name="ix_inv_material_div_cat"),
            models.Index(fields=["division", "name"], name="ix_inv_material_div_name"),
        ]

    def clean(self):
        if self.pk and InventoryMaterial.objects.filter(pk=self.pk).exclude(division_id=self.division_id).exists():
            if StockMovement.objects.filter(material_id=self.pk).exists() or MaterialRate.objects.filter(material_id=self.pk).exists():
                raise ValidationError({"division": "A material with stock movements or rate history cannot be moved to another division."})
        if bool(self.sheet_width_mm) != bool(self.sheet_height_mm):
            raise ValidationError("Both sheet dimensions must be supplied together.")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.material_code} — {self.name}"


class MaterialRateQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Material rate history is append-only; add a new effective-dated rate.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Material rate history is append-only; add a new effective-dated rate.")

    def bulk_create(self, objs, **kwargs):
        raise ValidationError("Material rates must be created through the validated rate workflow.")

    def delete(self):
        raise ValidationError("Material rate history cannot be deleted.")


class MaterialRateManager(models.Manager.from_queryset(MaterialRateQuerySet)):
    pass


class MaterialRate(UUIDModel):
    """Append-only, effective-dated rate history; existing movements retain their snapshots."""

    class RateType(models.TextChoices):
        PURCHASE = "purchase", "Purchase"
        RETAIL = "retail", "Retail"

    material = models.ForeignKey(InventoryMaterial, on_delete=models.PROTECT, related_name="rate_history")
    rate_type = models.CharField(max_length=16, choices=RateType.choices)
    rate = models.DecimalField(max_digits=14, decimal_places=4)
    effective_from = models.DateField()
    source_reference = models.CharField(max_length=180, blank=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="created_material_rates")
    created_at = models.DateTimeField(default=timezone.now)

    objects = MaterialRateManager()

    class Meta:
        ordering = ["-effective_from", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(rate__gte=0), name="ck_material_rate_nonnegative"),
        ]
        indexes = [models.Index(fields=["material", "rate_type", "-effective_from"], name="ix_material_rate_lookup")]

    def clean(self):
        if self.created_by_id and self.material_id and not staff_has_division_access(self.created_by_id, self.material.division_id):
            raise ValidationError({"created_by": "Rate author must have access to the material division."})
        if not self._state.adding:
            raise ValidationError("Material rate history is append-only. Add a new effective-dated rate instead.")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Material rate history cannot be deleted.")


class StockMovementQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Stock movements are immutable; use a reversal.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Stock movements are immutable; use a reversal.")

    def delete(self):
        raise ValidationError("Stock movements cannot be deleted; use a reversal.")

    def bulk_create(self, objs, **kwargs):
        raise ValidationError("Stock movements must be posted through the inventory service.")


class StockMovementManager(models.Manager.from_queryset(StockMovementQuerySet)):
    pass


class OffcutRecordQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Offcut records must be changed through controlled offcut workflows.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Offcut records must be changed through controlled offcut workflows.")

    def bulk_create(self, objs, **kwargs):
        raise ValidationError("Offcuts must be created through the validated offcut workflow.")

    def delete(self):
        raise ValidationError("Offcut records cannot be deleted; retain their history.")


class OffcutRecordManager(models.Manager.from_queryset(OffcutRecordQuerySet)):
    pass


class OffcutRecord(UUIDModel, TimeStampedModel):
    class Status(models.TextChoices):
        AVAILABLE = "available", "Available"
        CONSUMED = "consumed", "Consumed"
        SCRAPPED = "scrapped", "Scrapped"

    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="inventory_offcuts")
    material = models.ForeignKey(InventoryMaterial, on_delete=models.PROTECT, related_name="offcuts")
    offcut_code = models.CharField(max_length=60)
    width_mm = models.DecimalField(max_digits=12, decimal_places=3)
    height_mm = models.DecimalField(max_digits=12, decimal_places=3)
    usable_area_sq_mm = models.DecimalField(max_digits=16, decimal_places=3)
    quantity = models.DecimalField(max_digits=14, decimal_places=3, default=1)
    unit_rate_snapshot = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    storage_location = models.CharField(max_length=180, blank=True)
    source_job_card = models.ForeignKey(JobCard, on_delete=models.PROTECT, null=True, blank=True, related_name="returned_offcuts")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.AVAILABLE)
    notes = models.TextField(blank=True)

    objects = OffcutRecordManager()

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["division", "offcut_code"], name="uq_offcut_div_code"),
            models.CheckConstraint(condition=Q(width_mm__gt=0) & Q(height_mm__gt=0) & Q(usable_area_sq_mm__gt=0) & Q(quantity__gt=0), name="ck_offcut_dimensions_positive"),
            models.CheckConstraint(condition=Q(usable_area_sq_mm__lte=models.F("width_mm") * models.F("height_mm")), name="ck_offcut_area_within_bounds"),
        ]
        indexes = [models.Index(fields=["division", "status", "created_at"], name="ix_offcut_div_status")]

    def clean(self):
        errors = {}
        if not self._state.adding:
            previous = type(self).objects.filter(pk=self.pk).first()
            if previous:
                immutable_fields = (
                    "division_id", "material_id", "offcut_code", "width_mm",
                    "height_mm", "usable_area_sq_mm", "quantity",
                    "unit_rate_snapshot", "source_job_card_id",
                )
                if any(getattr(previous, field) != getattr(self, field) for field in immutable_fields):
                    errors["offcut_code"] = "Offcut identity, dimensions and source cost cannot be edited."
                allowed = {
                    OffcutRecord.Status.AVAILABLE: {OffcutRecord.Status.CONSUMED, OffcutRecord.Status.SCRAPPED},
                    OffcutRecord.Status.CONSUMED: {OffcutRecord.Status.AVAILABLE},
                    OffcutRecord.Status.SCRAPPED: set(),
                }
                if previous.status != self.status and self.status not in allowed[previous.status]:
                    errors["status"] = "Invalid offcut status transition."
        if self.material_id and self.division_id != self.material.division_id:
            errors["division"] = "Offcut and material must belong to the same division."
        if self.source_job_card_id and self.division_id != self.source_job_card.division_id:
            errors["source_job_card"] = "Source job card must belong to the offcut division."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Offcut records cannot be deleted; retain their history.")


class StockMovement(UUIDModel):
    """Immutable stock ledger row. Quantity is always positive; direction controls its sign."""

    class MovementType(models.TextChoices):
        OPENING = "opening", "Opening"
        PURCHASE_RECEIPT = "purchase_receipt", "Purchase Receipt"
        JOB_ISSUE = "job_issue", "Job Issue"
        RETURN = "return", "Return"
        OFFCUT_RETURN = "offcut_return", "Reusable Offcut Return"
        OFFCUT_ISSUE = "offcut_issue", "Offcut Issue"
        WASTAGE = "wastage", "Wastage"
        ADJUSTMENT_IN = "adjustment_in", "Adjustment In"
        ADJUSTMENT_OUT = "adjustment_out", "Adjustment Out"
        CLOSING_IN = "closing_in", "Closing In"
        CLOSING_OUT = "closing_out", "Closing Out"
        REVERSAL = "reversal", "Reversal"

    class Direction(models.TextChoices):
        IN = "in", "In"
        OUT = "out", "Out"

    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="stock_movements")
    material = models.ForeignKey(InventoryMaterial, on_delete=models.PROTECT, related_name="stock_movements")
    movement_type = models.CharField(max_length=24, choices=MovementType.choices)
    direction = models.CharField(max_length=3, choices=Direction.choices)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    unit_rate = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    movement_date = models.DateField(default=timezone.localdate)
    job_card = models.ForeignKey(JobCard, on_delete=models.PROTECT, null=True, blank=True, related_name="stock_movements")
    sales_order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, null=True, blank=True, related_name="stock_movements")
    purchase_order_line = models.ForeignKey("core.PurchaseOrderLine", on_delete=models.PROTECT, null=True, blank=True, related_name="stock_movements")
    supplier_invoice = models.ForeignKey("core.SupplierInvoice", on_delete=models.PROTECT, null=True, blank=True, related_name="stock_movements")
    goods_receipt_note = models.ForeignKey("core.GoodsReceiptNote", on_delete=models.PROTECT, null=True, blank=True, related_name="stock_movements")
    employee = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, null=True, blank=True, related_name="stock_movements")
    offcut = models.ForeignKey(OffcutRecord, on_delete=models.PROTECT, null=True, blank=True, related_name="stock_movements")
    source_issue = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="derived_wastage_and_offcut_returns")
    reference = models.CharField(max_length=180, blank=True)
    reason = models.TextField(blank=True)
    created_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="created_stock_movements")
    created_at = models.DateTimeField(default=timezone.now)
    reversal_of = models.OneToOneField("self", on_delete=models.PROTECT, null=True, blank=True, related_name="reversed_by")

    objects = StockMovementManager()

    class Meta:
        ordering = ["-movement_date", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="ck_stock_movement_quantity_positive"),
            models.CheckConstraint(condition=Q(unit_rate__isnull=True) | Q(unit_rate__gte=0), name="ck_stock_movement_rate_nonnegative"),
        ]
        indexes = [
            models.Index(fields=["division", "material", "movement_date"], name="ix_stock_div_material_date"),
            models.Index(fields=["job_card", "movement_date"], name="ix_stock_job_date"),
            models.Index(fields=["movement_type", "movement_date"], name="ix_stock_type_date"),
        ]

    def clean(self):
        errors = {}
        if self.material_id and self.division_id != self.material.division_id:
            errors["division"] = "Stock movement and material must belong to the same division."
        if self.job_card_id and self.division_id != self.job_card.division_id:
            errors["job_card"] = "Job card must belong to the stock movement division."
        if self.sales_order_id and self.division_id != self.sales_order.division_id:
            errors["sales_order"] = "Sales order must belong to the stock movement division."
        if self.purchase_order_line_id:
            po_line = self.purchase_order_line
            if po_line.purchase_order.division_id != self.division_id or po_line.material_id != self.material_id:
                errors["purchase_order_line"] = "Purchase order line must match the movement division and material."
        if self.supplier_invoice_id:
            invoice = self.supplier_invoice
            if invoice.purchase_order.division_id != self.division_id:
                errors["supplier_invoice"] = "Supplier invoice must belong to the movement division."
            if self.purchase_order_line_id and invoice.purchase_order_id != self.purchase_order_line.purchase_order_id:
                errors["supplier_invoice"] = "Supplier invoice must belong to the same purchase order as the receipt line."
        if self.goods_receipt_note_id:
            grn = self.goods_receipt_note
            if grn.division_id != self.division_id:
                errors["goods_receipt_note"] = "Goods receipt note must belong to the movement division."
            if self.purchase_order_line_id and grn.purchase_order_id != self.purchase_order_line.purchase_order_id:
                errors["goods_receipt_note"] = "Goods receipt note must belong to the same purchase order as the receipt line."
            if self.supplier_invoice_id and grn.supplier_invoice_id != self.supplier_invoice_id:
                errors["goods_receipt_note"] = "Goods receipt note and supplier invoice must match."
        if self.movement_type == self.MovementType.PURCHASE_RECEIPT:
            if self.direction != self.Direction.IN or not (self.purchase_order_line_id and self.supplier_invoice_id and self.goods_receipt_note_id):
                errors["purchase_order_line"] = "Purchase receipts must be posted from a goods receipt note, invoice and purchase order line."
        elif self.movement_type == self.MovementType.REVERSAL and self.reversal_of_id:
            original_purchase_refs = (
                self.reversal_of.purchase_order_line_id,
                self.reversal_of.supplier_invoice_id,
                self.reversal_of.goods_receipt_note_id,
            )
            reversal_purchase_refs = (
                self.purchase_order_line_id,
                self.supplier_invoice_id,
                self.goods_receipt_note_id,
            )
            if reversal_purchase_refs != original_purchase_refs:
                errors["purchase_order_line"] = "A reversal must preserve the original purchase document references exactly."
        elif self.purchase_order_line_id or self.supplier_invoice_id or self.goods_receipt_note_id:
            errors["purchase_order_line"] = "Purchase document references are only valid on purchase receipts and their reversals."
        if self.job_card_id and self.sales_order_id and self.job_card.sales_order_id != self.sales_order_id:
            errors["sales_order"] = "Sales order must match the selected job card."
        if self.employee_id and self.division_id and not staff_has_division_access(self.employee_id, self.division_id):
            errors["employee"] = "Employee must belong to the stock movement division."
        if self.created_by_id and self.division_id and not staff_has_division_access(self.created_by_id, self.division_id):
            errors["created_by"] = "Movement author must belong to the division or hold a global Founder/Super Admin role."
        expected = {
            self.MovementType.OPENING: self.Direction.IN,
            self.MovementType.PURCHASE_RECEIPT: self.Direction.IN,
            self.MovementType.JOB_ISSUE: self.Direction.OUT,
            self.MovementType.RETURN: self.Direction.IN,
            self.MovementType.OFFCUT_RETURN: self.Direction.IN,
            self.MovementType.OFFCUT_ISSUE: self.Direction.OUT,
            self.MovementType.WASTAGE: self.Direction.OUT,
            self.MovementType.ADJUSTMENT_IN: self.Direction.IN,
            self.MovementType.ADJUSTMENT_OUT: self.Direction.OUT,
            self.MovementType.CLOSING_IN: self.Direction.IN,
            self.MovementType.CLOSING_OUT: self.Direction.OUT,
        }
        if self.movement_type in expected and self.direction != expected[self.movement_type]:
            errors["direction"] = "Direction does not match the selected movement type."
        if self.movement_type == self.MovementType.JOB_ISSUE and not self.job_card_id:
            errors["job_card"] = "A job issue must be linked to a job card."
        if self.movement_type in {self.MovementType.OFFCUT_RETURN, self.MovementType.OFFCUT_ISSUE} and not self.offcut_id:
            errors["offcut"] = "Offcut movements must reference an offcut record."
        if self.source_issue_id:
            source = self.source_issue
            if (
                source.movement_type != self.MovementType.JOB_ISSUE
                or source.direction != self.Direction.OUT
                or source.material_id != self.material_id
                or source.division_id != self.division_id
                or not source.job_card_id
            ):
                errors["source_issue"] = "Source issue must be a JOB_ISSUE for the same material and division."
            elif self.job_card_id and source.job_card_id != self.job_card_id:
                errors["source_issue"] = "Source issue must belong to the same job card."
        if self.movement_type in {self.MovementType.WASTAGE, self.MovementType.OFFCUT_RETURN} and self.job_card_id and not self.source_issue_id:
            errors["source_issue"] = "Select the exact JOB_ISSUE that produced this wastage or offcut."
        if self.movement_type == self.MovementType.WASTAGE and self.source_issue_id is None:
            errors["source_issue"] = "Wastage must be linked to its source JOB_ISSUE."
        if self.movement_type == self.MovementType.WASTAGE and not self.job_card_id:
            errors["job_card"] = "Wastage must be recorded against its source job card."
        if self.offcut_id and (self.offcut.material_id != self.material_id or self.offcut.division_id != self.division_id):
            errors["offcut"] = "Offcut must match the movement material and division."
        if self.movement_type == self.MovementType.REVERSAL:
            if not self.reversal_of_id:
                errors["reversal_of"] = "A reversal must reference its original movement."
            elif self.reversal_of.movement_type == self.MovementType.REVERSAL:
                errors["reversal_of"] = "A reversal entry cannot itself be reversed."
            elif (
                self.reversal_of.material_id != self.material_id
                or self.reversal_of.quantity != self.quantity
                or self.reversal_of.direction == self.direction
            ):
                errors["reversal_of"] = "Reversal must match the original material and quantity with the opposite direction."
        elif self.reversal_of_id:
            errors["reversal_of"] = "Only reversal movements may reference an original movement."
        if not self._state.adding:
            errors["id"] = "Stock movements are immutable; create a reversal instead."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Stock movements cannot be deleted; create a reversal instead.")

    @property
    def signed_quantity(self):
        return self.quantity if self.direction == self.Direction.IN else -self.quantity


class StocktakeRecord(UUIDModel, TimeStampedModel):
    """Auditable physical count; stock correction is posted only after approval."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        APPROVED = "approved", "Approved"

    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="stocktakes")
    material = models.ForeignKey(InventoryMaterial, on_delete=models.PROTECT, related_name="stocktakes")
    counted_on = models.DateField(default=timezone.localdate)
    book_quantity = models.DecimalField(max_digits=14, decimal_places=3)
    counted_quantity = models.DecimalField(max_digits=14, decimal_places=3)
    reason = models.TextField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    counted_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="stocktakes_counted")
    approved_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, null=True, blank=True, related_name="stocktakes_approved")
    adjustment_movement = models.OneToOneField("core.StockMovement", on_delete=models.PROTECT, null=True, blank=True, related_name="stocktake_record")

    class Meta:
        ordering = ["-counted_on", "-created_at"]
        indexes = [models.Index(fields=["division", "status", "counted_on"], name="ix_stocktake_div_status")]

    @property
    def variance(self):
        return self.counted_quantity - self.book_quantity

    def clean(self):
        errors = {}
        if self.material_id and self.division_id != self.material.division_id:
            errors["division"] = "Stocktake and material must belong to the same division."
        if self.book_quantity is not None and self.book_quantity < 0:
            errors["book_quantity"] = "Book quantity cannot be negative."
        if self.counted_quantity is not None and self.counted_quantity < 0:
            errors["counted_quantity"] = "Counted quantity cannot be negative."
        if not (self.reason or "").strip():
            errors["reason"] = "A reason is required for physical stock verification."
        if self.status == self.Status.APPROVED and not self.approved_by_id:
            errors["status"] = "Approved stocktakes require an approver."
        if self.status == self.Status.APPROVED and self.variance != 0 and not self.adjustment_movement_id:
            errors["adjustment_movement"] = "A non-zero stocktake variance requires a posted adjustment."
        if not self._state.adding:
            previous = type(self).objects.get(pk=self.pk)
            immutable = ("division_id", "material_id", "counted_on", "book_quantity", "counted_quantity", "reason", "counted_by_id")
            if any(getattr(previous, field) != getattr(self, field) for field in immutable):
                errors["id"] = "Stocktake count details are immutable; create a new count to correct them."
            if previous.status == self.Status.APPROVED and self.status != self.Status.APPROVED:
                errors["status"] = "An approved stocktake cannot be reopened."
            if previous.status == self.Status.DRAFT and self.status not in {self.Status.DRAFT, self.Status.APPROVED}:
                errors["status"] = "Invalid stocktake status transition."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Stocktake records are retained for audit and cannot be deleted.")
