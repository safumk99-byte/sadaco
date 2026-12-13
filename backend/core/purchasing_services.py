from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .inventory_services import post_stock_movement
from .models import AuditEvent, Division, StaffProfile
from .permissions import has_permission, is_founder
from .purchasing_models import (
    GoodsReceiptLine, GoodsReceiptNote, PurchaseOrder, PurchaseOrderLine,
    PurchaseRequest, PurchaseRequestLine, Supplier, SupplierInvoice, SupplierPayment,
)


def _finite_decimal(value, field):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError({field: "Enter a valid number."})
    if not number.is_finite():
        raise ValidationError({field: "Value must be a finite number."})
    return number


def _require(profile, code, division_id):
    if not has_permission(profile, code, division_id=division_id):
        raise ValidationError({"permission": "Your role does not grant this purchasing action in this division."})


def _audit(actor, obj, action, before=None, after=None, reason=""):
    AuditEvent.objects.create(actor=actor, entity_type=obj.__class__.__name__, entity_id=obj.pk,
        action=action, before_data=before, after_data=after or {}, reason=reason)


@transaction.atomic
def create_purchase_request(*, division_id, supplier_id, request_number, required_by, notes, lines, actor):
    division = Division.objects.select_for_update().filter(pk=division_id, is_active=True).first()
    if division is None:
        raise ValidationError({"division": "Select an active division."})
    _require(actor, "purchasing.request.create", division.pk)
    supplier = Supplier.objects.filter(pk=supplier_id, division=division, is_active=True).first()
    if supplier is None:
        raise ValidationError({"supplier": "Select an active supplier belonging to the selected division."})
    request = PurchaseRequest.objects.create(division=division, supplier=supplier,
        request_number=request_number.strip(), requested_by=actor, required_by=required_by, notes=notes.strip())
    for row in lines:
        quantity = _finite_decimal(row["quantity"], "quantity")
        if quantity <= 0:
            raise ValidationError({"quantity": "Quantity must be greater than zero."})
        estimated_rate = (
            _finite_decimal(row["estimated_unit_rate"], "estimated_unit_rate")
            if row.get("estimated_unit_rate") not in (None, "") else None
        )
        if estimated_rate is not None and estimated_rate < 0:
            raise ValidationError({"estimated_unit_rate": "Estimated rate cannot be negative."})
        PurchaseRequestLine.objects.create(purchase_request=request, material_id=row["material_id"],
            quantity=quantity, estimated_unit_rate=estimated_rate,
            notes=str(row.get("notes", "")).strip())
    _audit(actor, request, "created", after={
        "request_number": request.request_number, "division_id": str(division.pk),
        "supplier_id": str(supplier.pk), "status": request.status,
        "estimated_total": str(request.estimated_total) if request.estimated_total is not None else None,
        "lines": [{"material_id": str(x.material_id), "quantity": str(x.quantity),
            "estimated_unit_rate": str(x.estimated_unit_rate) if x.estimated_unit_rate is not None else None}
            for x in request.lines.all()]})
    return request


@transaction.atomic
def submit_purchase_request(*, request_id, actor):
    request = PurchaseRequest.objects.select_for_update().get(pk=request_id)
    _require(actor, "purchasing.request.submit", request.division_id)
    if request.status != PurchaseRequest.Status.DRAFT or not request.lines.exists():
        raise ValidationError({"status": "Only a non-empty draft request can be submitted."})
    before = request.status
    request.status = PurchaseRequest.Status.PENDING_APPROVAL
    request.submitted_at = timezone.now()
    request.save(update_fields=["status", "submitted_at", "updated_at"])
    _audit(actor, request, "submitted", {"status": before}, {"status": request.status})
    return request


@transaction.atomic
def decide_purchase_request(*, request_id, actor, approve, reason=""):
    request = PurchaseRequest.objects.select_for_update().select_related("division").get(pk=request_id)
    _require(actor, "purchasing.request.approve", request.division_id)
    if request.status != PurchaseRequest.Status.PENDING_APPROVAL:
        raise ValidationError({"status": "Only pending requests can be approved or rejected."})
    if approve:
        total, limit = request.estimated_total, request.division.manager_purchase_limit
        if not is_founder(actor) and (total is None or limit is None or total > limit):
            raise ValidationError({"approval": "Complete estimates and a sufficient configured Manager purchase limit are required; otherwise Founder approval is required."})
        request.status = PurchaseRequest.Status.APPROVED
        request.approved_by, request.approved_at, request.rejection_reason = actor, timezone.now(), ""
    else:
        if not reason.strip():
            raise ValidationError({"reason": "A rejection reason is required."})
        request.status, request.rejection_reason = PurchaseRequest.Status.REJECTED, reason.strip()
    request.save(update_fields=["status", "approved_by", "approved_at", "rejection_reason", "updated_at"])
    _audit(actor, request, "approved" if approve else "rejected",
        {"status": PurchaseRequest.Status.PENDING_APPROVAL},
        {"status": request.status, "reason": request.rejection_reason})
    return request


@transaction.atomic
def convert_purchase_request_to_order(*, request_id, purchase_order_number, order_date, expected_date, rates, notes, actor):
    request = PurchaseRequest.objects.select_for_update().select_related("division", "supplier").get(pk=request_id)
    _require(actor, "purchasing.order.create", request.division_id)
    if request.status != PurchaseRequest.Status.APPROVED:
        raise ValidationError({"status": "Only approved requests can become purchase orders."})
    lines = list(request.lines.select_for_update().select_related("material"))
    rate_map = {str(x["request_line_id"]): _finite_decimal(x["unit_rate"], "unit_rate") for x in rates}
    if len(rate_map) != len(rates) or set(rate_map) != {str(x.pk) for x in lines}:
        raise ValidationError({"lines": "Provide exactly one agreed rate for every approved request line."})
    if any(x < 0 for x in rate_map.values()):
        raise ValidationError({"unit_rate": "Unit rates cannot be negative."})
    total = sum((line.quantity * rate_map[str(line.pk)] for line in lines), Decimal("0"))
    limit = request.division.manager_purchase_limit
    if not is_founder(actor) and (limit is None or total > limit):
        raise ValidationError({"approval": "Final purchase order exceeds Manager authority; Founder approval is required."})
    order = PurchaseOrder.objects.create(division=request.division, purchase_request=request,
        supplier=request.supplier, purchase_order_number=purchase_order_number.strip(),
        order_date=order_date or timezone.localdate(), expected_date=expected_date,
        created_by=actor, notes=notes.strip())
    for line in lines:
        PurchaseOrderLine.objects.create(purchase_order=order, request_line=line, material=line.material,
            quantity=line.quantity, unit_rate=rate_map[str(line.pk)])
    request.status = PurchaseRequest.Status.CONVERTED
    request.save(update_fields=["status", "updated_at"])
    _audit(actor, order, "issued", after={"purchase_order_number": order.purchase_order_number,
        "purchase_request_id": str(request.pk), "supplier_id": str(order.supplier_id),
        "total_amount": str(order.total_amount),
        "lines": [{"material_id": str(x.material_id), "quantity": str(x.quantity), "unit_rate": str(x.unit_rate)} for x in order.lines.all()]})
    _audit(actor, request, "converted", {"status": "approved"}, {"status": request.status, "purchase_order_id": str(order.pk)})
    return order


@transaction.atomic
def create_supplier_invoice(*, purchase_order_id, invoice_number, invoice_date, due_date, total_amount, variance_reason, reference, notes, actor):
    order = PurchaseOrder.objects.select_for_update().select_related("division", "supplier").filter(pk=purchase_order_id).first()
    if order is None:
        raise ValidationError({"purchase_order": "Select a valid purchase order."})
    _require(actor, "purchasing.invoice.create", order.division_id)
    if order.status == PurchaseOrder.Status.CANCELLED:
        raise ValidationError({"purchase_order": "Cancelled purchase orders cannot be invoiced."})
    invoice_total = _finite_decimal(total_amount, "total_amount")
    if invoice_total < 0:
        raise ValidationError({"total_amount": "Invoice total cannot be negative."})
    invoice = SupplierInvoice.objects.create(supplier=order.supplier, purchase_order=order,
        invoice_number=invoice_number.strip(), invoice_date=invoice_date, due_date=due_date,
        total_amount=invoice_total, variance_reason=variance_reason.strip(),
        reference=reference.strip(), notes=notes.strip(), created_by=actor)
    _audit(actor, invoice, "recorded", after={"purchase_order_id": str(order.pk),
        "invoice_number": invoice.invoice_number, "total_amount": str(invoice.total_amount),
        "variance_reason": invoice.variance_reason})
    return invoice


@transaction.atomic
def create_goods_receipt(*, purchase_order_id, supplier_invoice_id, grn_number, received_date, lines, notes, actor):
    order = PurchaseOrder.objects.select_for_update().select_related("division").filter(pk=purchase_order_id).first()
    if order is None:
        raise ValidationError({"purchase_order": "Select a valid purchase order."})
    _require(actor, "purchasing.receipt.create", order.division_id)
    if order.status not in {PurchaseOrder.Status.ISSUED, PurchaseOrder.Status.PARTIALLY_RECEIVED}:
        raise ValidationError({"purchase_order": "Only open purchase orders can receive goods."})
    invoice = SupplierInvoice.objects.filter(pk=supplier_invoice_id, purchase_order=order).first()
    if invoice is None:
        raise ValidationError({"supplier_invoice": "Select an invoice belonging to this purchase order."})
    line_ids = [str(row["purchase_order_line_id"]) for row in lines]
    if not line_ids:
        raise ValidationError({"lines": "A goods receipt requires at least one line."})
    if len(line_ids) != len(set(line_ids)):
        raise ValidationError({"lines": "A purchase order line may appear only once in a goods receipt."})
    receipt = GoodsReceiptNote.objects.create(division=order.division, purchase_order=order,
        supplier_invoice=invoice, grn_number=grn_number.strip(), received_date=received_date or timezone.localdate(),
        received_by=actor, notes=notes.strip())
    po_lines = {str(x.pk): x for x in order.lines.select_for_update().select_related("material")}
    totals = {}
    for key, po_line in po_lines.items():
        totals[key] = sum((x.received_quantity for x in GoodsReceiptLine.objects.filter(
            purchase_order_line=po_line, goods_receipt__status=GoodsReceiptNote.Status.POSTED)), Decimal("0"))
    for row in lines:
        key = str(row["purchase_order_line_id"])
        po_line = po_lines.get(key)
        if po_line is None:
            raise ValidationError({"purchase_order_line_id": "Line does not belong to this purchase order."})
        received = _finite_decimal(row["received_quantity"], "received_quantity")
        accepted = _finite_decimal(row["accepted_quantity"], "accepted_quantity")
        rejected = _finite_decimal(row.get("rejected_quantity", 0), "rejected_quantity")
        if received <= 0 or accepted < 0 or rejected < 0 or accepted + rejected != received:
            raise ValidationError({"received_quantity": "Received must be positive and equal accepted plus rejected."})
        if totals[key] + received > po_line.quantity:
            raise ValidationError({"received_quantity": "Cumulative received quantity exceeds the purchase order quantity."})
        GoodsReceiptLine.objects.create(goods_receipt=receipt, purchase_order_line=po_line,
            received_quantity=received, accepted_quantity=accepted, rejected_quantity=rejected,
            discrepancy_reason=str(row.get("discrepancy_reason", "")).strip(), notes=str(row.get("notes", "")).strip())
        totals[key] += received
    if not receipt.lines.exists():
        raise ValidationError({"lines": "A goods receipt requires at least one line."})
    _audit(actor, receipt, "drafted", after={"grn_number": receipt.grn_number,
        "purchase_order_id": str(order.pk), "invoice_id": str(invoice.pk),
        "line_count": receipt.lines.count()})
    return receipt


@transaction.atomic
def post_goods_receipt(*, receipt_id, actor):
    receipt = GoodsReceiptNote.objects.select_for_update().select_related("purchase_order", "supplier_invoice").get(pk=receipt_id)
    order = PurchaseOrder.objects.select_for_update().get(pk=receipt.purchase_order_id)
    _require(actor, "purchasing.receipt.post", receipt.division_id)
    if receipt.status != GoodsReceiptNote.Status.DRAFT:
        raise ValidationError({"status": "Only draft goods receipts can be posted."})
    lines = list(receipt.lines.select_related("purchase_order_line__material"))
    if not lines:
        raise ValidationError({"lines": "A goods receipt requires at least one line."})
    # Re-check cumulative quantities while holding the purchase-order row lock.
    # This prevents two independently drafted GRNs from over-receiving the same PO.
    for line in lines:
        po_line = line.purchase_order_line
        already_posted = sum((row.received_quantity for row in GoodsReceiptLine.objects.filter(
            purchase_order_line=po_line,
            goods_receipt__status=GoodsReceiptNote.Status.POSTED,
        )), Decimal("0"))
        if already_posted + line.received_quantity > po_line.quantity:
            raise ValidationError({
                "received_quantity": f"Posting this GRN would exceed ordered quantity for {po_line.material.material_code}."
            })
    for line in lines:
        if line.accepted_quantity:
            post_stock_movement(material_id=line.purchase_order_line.material_id,
                movement_type="purchase_receipt", quantity=line.accepted_quantity, actor=actor,
                movement_date=receipt.received_date, unit_rate=line.purchase_order_line.unit_rate,
                purchase_order_line_id=line.purchase_order_line_id,
                supplier_invoice_id=receipt.supplier_invoice_id,
                goods_receipt_note_id=receipt.pk,
                reference=receipt.supplier_invoice.invoice_number,
                reason=f"GRN {receipt.grn_number}; PO {order.purchase_order_number}")
    receipt.status, receipt.posted_by, receipt.posted_at = GoodsReceiptNote.Status.POSTED, actor, timezone.now()
    receipt.save(update_fields=["status", "posted_by", "posted_at"])
    fully_received, any_received = True, False
    for po_line in order.lines.all():
        total = sum((x.received_quantity for x in GoodsReceiptLine.objects.filter(
            purchase_order_line=po_line, goods_receipt__status=GoodsReceiptNote.Status.POSTED)), Decimal("0"))
        any_received = any_received or total > 0
        if total < po_line.quantity:
            fully_received = False
    order.status = PurchaseOrder.Status.RECEIVED if fully_received else (
        PurchaseOrder.Status.PARTIALLY_RECEIVED if any_received else PurchaseOrder.Status.ISSUED)
    order.save(update_fields=["status", "updated_at"])
    _audit(actor, receipt, "posted", {"status": "draft"}, {"status": receipt.status, "posted_by": str(actor.pk)})
    return receipt


@transaction.atomic
def record_supplier_payment(*, invoice_id, payment_date, amount, method, reference, notes, actor):
    invoice = SupplierInvoice.objects.select_for_update().select_related("purchase_order").filter(pk=invoice_id).first()
    if invoice is None:
        raise ValidationError({"supplier_invoice": "Select a valid supplier invoice."})
    _require(actor, "purchasing.payment.record", invoice.purchase_order.division_id)
    amount = _finite_decimal(amount, "amount")
    if amount <= 0:
        raise ValidationError({"amount": "Payment must be greater than zero."})
    paid = sum((x.amount for x in invoice.payments.select_for_update().all()), Decimal("0"))
    balance = invoice.total_amount - paid
    if amount > balance:
        raise ValidationError({"amount": f"Payment exceeds invoice balance {balance}."})
    payment = SupplierPayment.objects.create(supplier_invoice=invoice,
        payment_date=payment_date or timezone.localdate(), amount=amount, method=method,
        reference=reference.strip(), notes=notes.strip(), recorded_by=actor)
    _audit(actor, payment, "recorded", after={"invoice_id": str(invoice.pk),
        "amount": str(amount), "method": method, "payment_date": payment.payment_date.isoformat()})
    return payment
