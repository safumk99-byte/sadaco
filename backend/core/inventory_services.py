from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import DecimalField, F, Q, Sum, Value, When, Case
from django.utils import timezone

from .inventory_models import InventoryMaterial, MaterialRate, OffcutRecord, StockMovement
from .models import AuditEvent, JobCard, JobCardMaterialLine, StaffProfile


INBOUND_TYPES = {
    StockMovement.MovementType.OPENING,
    StockMovement.MovementType.PURCHASE_RECEIPT,
    StockMovement.MovementType.RETURN,
    StockMovement.MovementType.OFFCUT_RETURN,
    StockMovement.MovementType.ADJUSTMENT_IN,
    StockMovement.MovementType.CLOSING_IN,
}
OUTBOUND_TYPES = {
    StockMovement.MovementType.JOB_ISSUE,
    StockMovement.MovementType.OFFCUT_ISSUE,
    StockMovement.MovementType.ADJUSTMENT_OUT,
    StockMovement.MovementType.CLOSING_OUT,
}


def stock_balance(material, *, lock=False):
    """Return the signed ledger balance in the material's configured stock unit."""
    movements = StockMovement.objects.filter(material=material).exclude(Q(movement_type=StockMovement.MovementType.WASTAGE) | Q(reversal_of__movement_type=StockMovement.MovementType.WASTAGE))
    value = movements.aggregate(
        balance=Sum(
            Case(
                When(direction=StockMovement.Direction.IN, then=F("quantity")),
                default=-F("quantity"),
                output_field=DecimalField(max_digits=18, decimal_places=3),
            )
        )
    )["balance"]
    return value or Decimal("0")


def effective_purchase_rate(material, effective_on):
    """Return the latest configured purchase rate effective on the requested date."""
    return MaterialRate.objects.filter(
        material=material,
        rate_type=MaterialRate.RateType.PURCHASE,
        effective_from__lte=effective_on,
    ).order_by("-effective_from", "-created_at").first()


def _audit(actor, movement, action, before=None):
    AuditEvent.objects.create(
        actor=actor,
        entity_type="StockMovement",
        entity_id=movement.pk,
        action=action,
        before_data=before,
        after_data={
            "division_id": str(movement.division_id),
            "material_id": str(movement.material_id),
            "movement_type": movement.movement_type,
            "direction": movement.direction,
            "quantity": str(movement.quantity),
            "unit_rate": str(movement.unit_rate) if movement.unit_rate is not None else None,
            "job_card_id": str(movement.job_card_id) if movement.job_card_id else None,
            "sales_order_id": str(movement.sales_order_id) if movement.sales_order_id else None,
            "employee_id": str(movement.employee_id) if movement.employee_id else None,
            "offcut_id": str(movement.offcut_id) if movement.offcut_id else None,
            "source_issue_id": str(movement.source_issue_id) if movement.source_issue_id else None,
            "purchase_order_line_id": str(movement.purchase_order_line_id) if movement.purchase_order_line_id else None,
            "supplier_invoice_id": str(movement.supplier_invoice_id) if movement.supplier_invoice_id else None,
            "goods_receipt_note_id": str(movement.goods_receipt_note_id) if movement.goods_receipt_note_id else None,
            "purchase_order_line_id": str(movement.purchase_order_line_id) if movement.purchase_order_line_id else None,
            "supplier_invoice_id": str(movement.supplier_invoice_id) if movement.supplier_invoice_id else None,
            "goods_receipt_note_id": str(movement.goods_receipt_note_id) if movement.goods_receipt_note_id else None,
            "reversal_of_id": str(movement.reversal_of_id) if movement.reversal_of_id else None,
            "reference": movement.reference,
            "reason": movement.reason,
        },
        reason=movement.reason,
    )


@transaction.atomic
def post_stock_movement(
    *,
    material_id,
    movement_type,
    quantity,
    actor,
    movement_date=None,
    job_card_id=None,
    sales_order_id=None,
    employee_id=None,
    offcut_id=None,
    source_issue_id=None,
    purchase_order_line_id=None,
    supplier_invoice_id=None,
    goods_receipt_note_id=None,
    unit_rate=None,
    reference="",
    reason="",
):
    """Post one ledger movement under a material row lock; never mutate an existing row."""
    if movement_type not in INBOUND_TYPES | OUTBOUND_TYPES | {StockMovement.MovementType.WASTAGE}:
        raise ValidationError({"movement_type": "Use the dedicated offcut or reversal workflow for this movement."})
    try:
        quantity = Decimal(str(quantity))
    except Exception:
        raise ValidationError({"quantity": "Enter a valid quantity."})
    if not quantity.is_finite() or quantity <= 0:
        raise ValidationError({"quantity": "Quantity must be a finite number greater than zero."})
    if unit_rate is not None:
        try:
            unit_rate = Decimal(str(unit_rate))
        except Exception:
            raise ValidationError({"unit_rate": "Enter a valid rate."})
        if not unit_rate.is_finite() or unit_rate < 0:
            raise ValidationError({"unit_rate": "Rate must be finite and cannot be negative."})

    material = InventoryMaterial.objects.select_for_update().get(pk=material_id)
    if not material.is_active:
        raise ValidationError({"material": "Inactive materials cannot receive new stock movements."})
    profile = actor if isinstance(actor, StaffProfile) else None
    if profile is None or profile.employment_status != StaffProfile.EmploymentStatus.ACTIVE:
        raise ValidationError({"actor": "An active staff profile is required."})

    job = JobCard.objects.select_related("sales_order").filter(pk=job_card_id).first() if job_card_id else None
    if job_card_id and job is None:
        raise ValidationError({"job_card": "Selected job card does not exist."})
    if job and job.division_id != material.division_id:
        raise ValidationError({"job_card": "Job card and material must belong to the same division."})
    if job and job.status in {"cancelled", "closed"} and movement_type == StockMovement.MovementType.JOB_ISSUE:
        raise ValidationError({"job_card": "Material cannot be issued to a closed or cancelled job."})

    order_id = sales_order_id or (job.sales_order_id if job else None)
    if job and order_id != job.sales_order_id:
        raise ValidationError({"sales_order": "Sales order must match the selected job card."})

    source_issue = None
    if source_issue_id:
        source_issue = StockMovement.objects.select_for_update().filter(pk=source_issue_id).first()
        if (
            source_issue is None
            or source_issue.movement_type != StockMovement.MovementType.JOB_ISSUE
            or source_issue.material_id != material.pk
            or source_issue.division_id != material.division_id
            or source_issue.reversal_of_id is not None
            or hasattr(source_issue, "reversed_by")
        ):
            raise ValidationError({"source_issue": "Select a valid JOB_ISSUE for this material and division."})
        if job and source_issue.job_card_id != job.pk:
            raise ValidationError({"source_issue": "Source issue must belong to the selected job card."})
    if movement_type == StockMovement.MovementType.WASTAGE:
        if job is None:
            raise ValidationError({"job_card": "Wastage must be recorded against its source job card."})
        if source_issue is None:
            raise ValidationError({"source_issue": "Wastage must reference its exact JOB_ISSUE."})
        if quantity > source_issue.quantity:
            raise ValidationError({"quantity": "Wastage cannot exceed the source issue quantity."})
        already_recorded = StockMovement.objects.filter(
            source_issue=source_issue,
            movement_type=StockMovement.MovementType.WASTAGE,
            reversal_of__isnull=True,
            reversed_by__isnull=True,
        ).aggregate(total=Sum("quantity"))["total"] or Decimal("0")
        returned_offcut_quantity = StockMovement.objects.filter(
            source_issue=source_issue,
            movement_type=StockMovement.MovementType.OFFCUT_RETURN,
            reversal_of__isnull=True,
            reversed_by__isnull=True,
        ).aggregate(total=Sum("quantity"))["total"] or Decimal("0")
        if already_recorded + returned_offcut_quantity + quantity > source_issue.quantity:
            raise ValidationError({"quantity": "Wastage and reusable offcuts cannot exceed the source issue quantity."})

    offcut = None
    if offcut_id:
        offcut = OffcutRecord.objects.select_for_update().filter(pk=offcut_id).first()
        if offcut is None or offcut.material_id != material.pk or offcut.division_id != material.division_id:
            raise ValidationError({"offcut": "Selected offcut must belong to the material and division."})
        if movement_type == StockMovement.MovementType.OFFCUT_ISSUE and offcut.status != OffcutRecord.Status.AVAILABLE:
            raise ValidationError({"offcut": "Only available offcuts can be issued."})

    direction = (
        StockMovement.Direction.IN if movement_type in INBOUND_TYPES
        else StockMovement.Direction.OUT
    )
    balance_before = stock_balance(material)
    if direction == StockMovement.Direction.OUT and movement_type != StockMovement.MovementType.WASTAGE and balance_before < quantity:
        raise ValidationError({
            "quantity": f"Insufficient stock. Available: {balance_before} {material.unit}."
        })

    posted_date = movement_date or timezone.localdate()
    purchase_line = None
    invoice = None
    grn = None
    if movement_type == StockMovement.MovementType.PURCHASE_RECEIPT:
        from .purchasing_models import GoodsReceiptNote, PurchaseOrderLine, SupplierInvoice
        purchase_line = PurchaseOrderLine.objects.select_related("purchase_order", "material").filter(pk=purchase_order_line_id).first()
        invoice = SupplierInvoice.objects.select_related("purchase_order").filter(pk=supplier_invoice_id).first()
        grn = GoodsReceiptNote.objects.select_related("purchase_order", "supplier_invoice").filter(pk=goods_receipt_note_id).first()
        if not purchase_line or not invoice or not grn:
            raise ValidationError({"purchase_order_line": "A purchase receipt must originate from a purchase order line, supplier invoice and goods receipt note."})
        if (
            purchase_line.material_id != material.pk
            or purchase_line.purchase_order.division_id != material.division_id
            or invoice.purchase_order_id != purchase_line.purchase_order_id
            or grn.purchase_order_id != purchase_line.purchase_order_id
            or grn.supplier_invoice_id != invoice.pk
            or grn.status != "draft"
        ):
            raise ValidationError({"goods_receipt_note": "Purchase receipt documents do not match or the goods receipt is already posted."})
        if Decimal(str(unit_rate)) != purchase_line.unit_rate:
            raise ValidationError({"unit_rate": "Purchase receipt rate must match the approved purchase order line."})
    rate_snapshot = None
    if direction == StockMovement.Direction.IN and movement_type == StockMovement.MovementType.PURCHASE_RECEIPT:
        rate_snapshot = purchase_line.unit_rate
    elif direction == StockMovement.Direction.IN and movement_type == StockMovement.MovementType.OPENING:
        rate_snapshot = Decimal(str(unit_rate)) if unit_rate is not None else None
    elif job and movement_type == StockMovement.MovementType.RETURN:
        original_issue = StockMovement.objects.filter(
            job_card=job,
            material=material,
            movement_type=StockMovement.MovementType.JOB_ISSUE,
        ).order_by("-created_at").first()
        rate_snapshot = original_issue.unit_rate if original_issue else None
    elif movement_type == StockMovement.MovementType.OFFCUT_ISSUE and offcut is not None:
        rate_snapshot = offcut.unit_rate_snapshot
    elif movement_type == StockMovement.MovementType.WASTAGE and source_issue is not None:
        rate_snapshot = source_issue.unit_rate
    else:
        rate_row = effective_purchase_rate(material, posted_date)
        rate_snapshot = rate_row.rate if rate_row else None

    movement = StockMovement.objects.create(
        division=material.division,
        material=material,
        movement_type=movement_type,
        direction=direction,
        quantity=quantity,
        unit_rate=rate_snapshot,
        movement_date=posted_date,
        job_card=job,
        sales_order_id=order_id,
        employee_id=employee_id,
        offcut=offcut,
        source_issue=source_issue,
        purchase_order_line=purchase_line,
        supplier_invoice=invoice,
        goods_receipt_note=grn,
        reference=reference.strip(),
        reason=reason.strip(),
        created_by=profile,
    )
    if movement_type == StockMovement.MovementType.PURCHASE_RECEIPT and rate_snapshot is not None:
        MaterialRate.objects.create(
            material=material,
            rate_type=MaterialRate.RateType.PURCHASE,
            rate=rate_snapshot,
            effective_from=posted_date,
            source_reference=reference.strip(),
            notes="Captured from posted purchase receipt.",
            created_by=profile,
        )
    _audit(profile, movement, "posted")
    return movement


@transaction.atomic
def record_offcut_return(
    *,
    material_id,
    offcut_code,
    width_mm,
    height_mm,
    usable_area_sq_mm,
    quantity,
    actor,
    source_job_card_id=None,
    source_issue_id=None,
    storage_location="",
    notes="",
    movement_date=None,
):
    material = InventoryMaterial.objects.select_for_update().get(pk=material_id)
    if not material.is_active:
        raise ValidationError({"material": "Inactive materials cannot receive offcuts."})
    source_job = None
    rate_snapshot = None
    if source_job_card_id:
        source_job = JobCard.objects.select_related("sales_order").filter(pk=source_job_card_id).first()
        if source_job is None or source_job.division_id != material.division_id:
            raise ValidationError({"source_job_card": "Source job must belong to the material division."})
        if source_issue_id is None:
            raise ValidationError({"source_issue": "Select the exact material issue that produced this offcut."})
        source_issue = StockMovement.objects.select_for_update(of=("self",)).filter(
            pk=source_issue_id,
            job_card=source_job,
            material=material,
            movement_type=StockMovement.MovementType.JOB_ISSUE,
            direction=StockMovement.Direction.OUT,
            reversal_of__isnull=True,
            reversed_by__isnull=True,
        ).first()
        if source_issue is None:
            raise ValidationError({"source_issue": "Selected source issue does not match this job and material."})
        rate_snapshot = source_issue.unit_rate
        wastage_quantity = StockMovement.objects.filter(
            source_issue=source_issue,
            movement_type=StockMovement.MovementType.WASTAGE,
            reversal_of__isnull=True,
            reversed_by__isnull=True,
        ).aggregate(total=Sum("quantity"))["total"] or Decimal("0")
        returned_offcut_quantity = StockMovement.objects.filter(
            source_issue=source_issue,
            movement_type=StockMovement.MovementType.OFFCUT_RETURN,
            reversal_of__isnull=True,
            reversed_by__isnull=True,
        ).aggregate(total=Sum("quantity"))["total"] or Decimal("0")
        if wastage_quantity + returned_offcut_quantity + Decimal(str(quantity)) > source_issue.quantity:
            raise ValidationError({"quantity": "Wastage and reusable offcuts cannot exceed the source issue quantity."})

    offcut = OffcutRecord.objects.create(
        division=material.division,
        material=material,
        offcut_code=offcut_code.strip(),
        width_mm=width_mm,
        height_mm=height_mm,
        usable_area_sq_mm=usable_area_sq_mm,
        quantity=quantity,
        unit_rate_snapshot=rate_snapshot,
        storage_location=storage_location.strip(),
        source_job_card=source_job,
        notes=notes.strip(),
    )
    movement = StockMovement.objects.create(
        division=material.division,
        material=material,
        movement_type=StockMovement.MovementType.OFFCUT_RETURN,
        direction=StockMovement.Direction.IN,
        quantity=Decimal(str(quantity)),
        unit_rate=rate_snapshot,
        movement_date=movement_date or timezone.localdate(),
        job_card=source_job,
        sales_order=source_job.sales_order if source_job else None,
        offcut=offcut,
        source_issue=source_issue if source_job else None,
        reason=notes.strip() or "Reusable offcut returned to stock.",
        created_by=actor,
    )
    _audit(actor, movement, "offcut_returned")
    AuditEvent.objects.create(
        actor=actor,
        entity_type="OffcutRecord",
        entity_id=offcut.pk,
        action="created",
        after_data={
            "offcut_code": offcut.offcut_code,
            "material_id": str(material.pk),
            "width_mm": str(offcut.width_mm),
            "height_mm": str(offcut.height_mm),
            "usable_area_sq_mm": str(offcut.usable_area_sq_mm),
            "quantity": str(offcut.quantity),
            "unit_rate_snapshot": str(rate_snapshot) if rate_snapshot is not None else None,
            "stock_movement_id": str(movement.pk),
        },
    )
    return offcut, movement


@transaction.atomic
def consume_offcut(*, offcut_id, actor, job_card_id=None, reason=""):
    offcut_snapshot = OffcutRecord.objects.select_related("material").get(pk=offcut_id)
    InventoryMaterial.objects.select_for_update().get(pk=offcut_snapshot.material_id)
    offcut = OffcutRecord.objects.select_for_update().select_related("material").get(pk=offcut_id)
    if offcut.status != OffcutRecord.Status.AVAILABLE:
        raise ValidationError({"offcut": "Only available offcuts can be issued."})
    destination_job = None
    if job_card_id:
        destination_job = JobCard.objects.select_related("sales_order").filter(pk=job_card_id).first()
        if destination_job is None or destination_job.division_id != offcut.division_id:
            raise ValidationError({"job_card": "Destination job must belong to the offcut division."})
        if destination_job.status in {"cancelled", "closed"}:
            raise ValidationError({"job_card": "Offcuts cannot be issued to a closed or cancelled job."})
    movement = post_stock_movement(
        material_id=offcut.material_id,
        movement_type=StockMovement.MovementType.OFFCUT_ISSUE,
        quantity=offcut.quantity,
        actor=actor,
        offcut_id=offcut.pk,
        job_card_id=destination_job.pk if destination_job else None,
        sales_order_id=destination_job.sales_order_id if destination_job else None,
        reason=reason or f"Offcut {offcut.offcut_code} issued for reuse.",
    )
    offcut.status = OffcutRecord.Status.CONSUMED
    offcut.save(update_fields=["status", "updated_at"])
    AuditEvent.objects.create(
        actor=actor,
        entity_type="OffcutRecord",
        entity_id=offcut.pk,
        action="consumed",
        before_data={"status": OffcutRecord.Status.AVAILABLE},
        after_data={"status": OffcutRecord.Status.CONSUMED, "stock_movement_id": str(movement.pk)},
        reason=reason,
    )
    return movement


@transaction.atomic
def reverse_stock_movement(*, movement_id, actor, reason):
    if not reason or not reason.strip():
        raise ValidationError({"reason": "A reason is required to reverse a stock movement."})
    original = StockMovement.objects.select_related("material", "offcut").get(pk=movement_id)
    material = InventoryMaterial.objects.select_for_update().get(pk=original.material_id)
    original = StockMovement.objects.select_for_update().get(pk=original.pk)
    if original.movement_type == StockMovement.MovementType.REVERSAL:
        raise ValidationError({"movement": "A reversal entry cannot itself be reversed; correct the original transaction through an authorized new movement."})
    if hasattr(original, "reversed_by"):
        raise ValidationError({"movement": "This movement has already been reversed."})
    if original.movement_type == StockMovement.MovementType.OFFCUT_RETURN and original.offcut_id:
        offcut = OffcutRecord.objects.select_for_update().get(pk=original.offcut_id)
        if offcut.status == OffcutRecord.Status.CONSUMED:
            raise ValidationError({
                "movement": (
                    "A returned offcut cannot be reversed while it is consumed by a job. "
                    "Reverse its offcut issue first."
                )
            })
    if original.movement_type == StockMovement.MovementType.JOB_ISSUE:
        has_material_line = JobCardMaterialLine.objects.filter(source_issue=original).exists()
        has_active_allocations = StockMovement.objects.filter(
            source_issue=original,
            movement_type__in=(
                StockMovement.MovementType.WASTAGE,
                StockMovement.MovementType.OFFCUT_RETURN,
            ),
            reversal_of__isnull=True,
            reversed_by__isnull=True,
        ).exists()
        if has_material_line or has_active_allocations:
            raise ValidationError({
                "movement": (
                    "A job issue linked to a job material line, wastage record or reusable offcut "
                    "cannot be reversed. Reverse or reconcile its dependent records first."
                )
            })
    reverse_direction = (
        StockMovement.Direction.OUT if original.direction == StockMovement.Direction.IN
        else StockMovement.Direction.IN
    )
    current_balance = stock_balance(material)
    if reverse_direction == StockMovement.Direction.OUT and current_balance < original.quantity:
        raise ValidationError({"movement": "The current stock balance is too low to reverse this receipt."})
    reversal = StockMovement.objects.create(
        division=original.division,
        material=original.material,
        movement_type=StockMovement.MovementType.REVERSAL,
        direction=reverse_direction,
        quantity=original.quantity,
        unit_rate=original.unit_rate,
        movement_date=timezone.localdate(),
        job_card=original.job_card,
        sales_order=original.sales_order,
        employee=original.employee,
        offcut=original.offcut,
        source_issue=original.source_issue,
        purchase_order_line=original.purchase_order_line,
        supplier_invoice=original.supplier_invoice,
        goods_receipt_note=original.goods_receipt_note,
        reference=original.reference,
        reason=reason.strip(),
        created_by=actor,
        reversal_of=original,
    )
    if original.offcut_id:
        offcut = OffcutRecord.objects.select_for_update().get(pk=original.offcut_id)
        if original.movement_type == StockMovement.MovementType.OFFCUT_RETURN:
            offcut.status = OffcutRecord.Status.SCRAPPED
        elif original.movement_type == StockMovement.MovementType.OFFCUT_ISSUE:
            offcut.status = OffcutRecord.Status.AVAILABLE
        offcut.save(update_fields=["status", "updated_at"])
    _audit(
        actor,
        reversal,
        "reversed",
        before={"original_movement_id": str(original.pk), "original_direction": original.direction},
    )
    return reversal


def inventory_valuation(material):
    """Return ledger-derived stock quantity/value and whether every cost layer is known."""
    movements = StockMovement.objects.filter(
        material=material, reversal_of__isnull=True, reversed_by__isnull=True
    )
    movements = movements.exclude(movement_type=StockMovement.MovementType.WASTAGE)
    rows = list(movements.values_list("direction", "quantity", "unit_rate"))
    quantity = Decimal("0")
    value = Decimal("0")
    valuation_complete = True
    for direction, amount, rate in rows:
        sign = Decimal("1") if direction == StockMovement.Direction.IN else Decimal("-1")
        quantity += sign * amount
        if rate is None:
            valuation_complete = False
        else:
            value += sign * amount * rate
    return {
        "quantity": quantity,
        "value": value if valuation_complete else None,
        "valuation_complete": valuation_complete,
    }
