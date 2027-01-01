from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from .models import AuditEvent
from .permissions import IsActiveStaff, active_staff_profile, has_permission, permission_scope_dimensions
from .purchasing_models import (
    GoodsReceiptNote, PurchaseOrder, PurchaseRequest, Supplier, SupplierInvoice, SupplierPayment,
)
from .purchasing_serializers import (
    GoodsReceiptCreateSerializer, GoodsReceiptReadSerializer,
    PurchaseOrderCreateSerializer, PurchaseOrderReadSerializer,
    PurchaseRequestCreateSerializer, PurchaseRequestReadSerializer,
    SupplierInvoiceCreateSerializer, SupplierInvoiceReadSerializer,
    SupplierPaymentCreateSerializer, SupplierPaymentReadSerializer, SupplierSerializer,
)
from .purchasing_services import (
    convert_purchase_request_to_order, create_goods_receipt, create_purchase_request,
    create_supplier_invoice, decide_purchase_request, post_goods_receipt,
    record_supplier_payment, submit_purchase_request,
)


def _raise_validation(exc):
    detail = getattr(exc, "message_dict", None)
    if detail is None:
        detail = getattr(exc, "messages", [str(exc)])
    raise ValidationError(detail)


def _scope(queryset, profile, code, field="division_id"):
    scope = permission_scope_dimensions(profile, code)
    if scope is None:
        return queryset
    # Purchasing masters and documents are division-owned; a department-only
    # grant must not expand into visibility of the entire division.
    division_ids = scope["division_ids"]
    if not division_ids:
        return queryset.none()
    return queryset.filter(**{f"{field}__in": division_ids})


def _require(profile, code, division_id):
    if not has_permission(profile, code, division_id=division_id):
        raise PermissionDenied("Your active role does not grant this purchasing action in the selected division.")


class SupplierViewSet(viewsets.ModelViewSet):
    permission_classes = [IsActiveStaff]
    serializer_class = SupplierSerializer
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return Supplier.objects.none()
        code = "purchasing.supplier.manage" if self.action in {"create", "partial_update"} else "purchasing.supplier.view"
        qs = Supplier.objects.select_related("division")
        return _scope(qs, profile, code)

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        profile = active_staff_profile(request.user)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        division = serializer.validated_data["division"]
        _require(profile, "purchasing.supplier.manage", division.pk)
        supplier = serializer.save()
        AuditEvent.objects.create(actor=profile, entity_type="Supplier", entity_id=supplier.pk,
            action="created", after_data={"division_id": str(division.pk), "supplier_code": supplier.supplier_code, "name": supplier.name})
        return Response(self.get_serializer(supplier).data, status=status.HTTP_201_CREATED)

    @transaction.atomic
    def partial_update(self, request, *args, **kwargs):
        profile = active_staff_profile(request.user)
        supplier = self.get_object()
        _require(profile, "purchasing.supplier.manage", supplier.division_id)
        serializer = self.get_serializer(supplier, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        before = {"name": supplier.name, "phone": supplier.phone, "is_active": supplier.is_active}
        supplier = serializer.save()
        AuditEvent.objects.create(actor=profile, entity_type="Supplier", entity_id=supplier.pk,
            action="updated", before_data=before, after_data={"name": supplier.name, "phone": supplier.phone, "is_active": supplier.is_active})
        return Response(self.get_serializer(supplier).data)

    def destroy(self, request, *args, **kwargs):
        raise ValidationError({"detail": "Suppliers are retained for purchase history; deactivate them instead."})


class PurchaseRequestViewSet(viewsets.ModelViewSet):
    permission_classes = [IsActiveStaff]
    serializer_class = PurchaseRequestReadSerializer

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return PurchaseRequest.objects.none()
        qs = PurchaseRequest.objects.select_related("division", "supplier", "requested_by", "approved_by").prefetch_related("lines__material")
        qs = _scope(qs, profile, "purchasing.request.view")
        status_filter = self.request.query_params.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter)
        division = self.request.query_params.get("division")
        if division:
            qs = qs.filter(division_id=division)
        return qs

    def create(self, request, *args, **kwargs):
        profile = active_staff_profile(request.user)
        serializer = PurchaseRequestCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            obj = create_purchase_request(
                division_id=data["division"], supplier_id=data["supplier"].pk,
                request_number=data["request_number"], required_by=data.get("required_by"),
                notes=data.get("notes", ""),
                lines=[{"material_id": x["material"].pk, "quantity": x["quantity"],
                    "estimated_unit_rate": x.get("estimated_unit_rate"), "notes": x.get("notes", "")}
                    for x in data["lines"]], actor=profile)
        except DjangoValidationError as exc:
            _raise_validation(exc)
        return Response(self.get_serializer(obj).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="submit")
    @transaction.atomic
    def submit(self, request, pk=None):
        obj = self.get_object()
        try:
            obj = submit_purchase_request(request_id=obj.pk, actor=active_staff_profile(request.user))
        except DjangoValidationError as exc:
            _raise_validation(exc)
        return Response(self.get_serializer(obj).data)

    @action(detail=True, methods=["post"], url_path="approve")
    @transaction.atomic
    def approve(self, request, pk=None):
        obj = self.get_object()
        try:
            obj = decide_purchase_request(request_id=obj.pk, actor=active_staff_profile(request.user), approve=True)
        except DjangoValidationError as exc:
            _raise_validation(exc)
        return Response(self.get_serializer(obj).data)

    @action(detail=True, methods=["post"], url_path="reject")
    @transaction.atomic
    def reject(self, request, pk=None):
        obj = self.get_object()
        try:
            obj = decide_purchase_request(request_id=obj.pk, actor=active_staff_profile(request.user), approve=False,
                reason=str(request.data.get("reason", "")))
        except DjangoValidationError as exc:
            _raise_validation(exc)
        return Response(self.get_serializer(obj).data)

    @action(detail=True, methods=["post"], url_path="convert-to-order")
    @transaction.atomic
    def convert_to_order(self, request, pk=None):
        obj = self.get_object()
        serializer = PurchaseOrderCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            order = convert_purchase_request_to_order(request_id=obj.pk,
                purchase_order_number=data["purchase_order_number"], order_date=data.get("order_date"),
                expected_date=data.get("expected_date"), rates=data["lines"], notes=data.get("notes", ""),
                actor=active_staff_profile(request.user))
        except DjangoValidationError as exc:
            _raise_validation(exc)
        return Response(PurchaseOrderReadSerializer(order).data, status=status.HTTP_201_CREATED)


    def update(self, request, *args, **kwargs):
        raise ValidationError({"detail": "Purchasing records are changed only through controlled workflow actions."})

    def partial_update(self, request, *args, **kwargs):
        return self.update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        raise ValidationError({"detail": "Purchasing records cannot be deleted; retain the audit and financial history."})


class PurchaseOrderViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsActiveStaff]
    serializer_class = PurchaseOrderReadSerializer

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return PurchaseOrder.objects.none()
        qs = PurchaseOrder.objects.select_related("division", "supplier", "purchase_request", "created_by").prefetch_related("lines__material")
        return _scope(qs, profile, "purchasing.order.view")


class SupplierInvoiceViewSet(viewsets.ModelViewSet):
    permission_classes = [IsActiveStaff]
    serializer_class = SupplierInvoiceReadSerializer

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return SupplierInvoice.objects.none()
        qs = SupplierInvoice.objects.select_related("supplier", "purchase_order", "created_by").prefetch_related("payments")
        ids = permission_scope_dimensions(profile, "purchasing.finance.view")["division_ids"] if permission_scope_dimensions(profile, "purchasing.finance.view") is not None else None
        if ids is not None:
            qs = qs.filter(purchase_order__division_id__in=ids)
        return qs

    def create(self, request, *args, **kwargs):
        profile = active_staff_profile(request.user)
        serializer = SupplierInvoiceCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            invoice = create_supplier_invoice(purchase_order_id=data["purchase_order"],
                invoice_number=data["invoice_number"], invoice_date=data["invoice_date"], due_date=data.get("due_date"),
                total_amount=data["total_amount"], variance_reason=data.get("variance_reason", ""),
                reference=data.get("reference", ""), notes=data.get("notes", ""), actor=profile)
        except DjangoValidationError as exc:
            _raise_validation(exc)
        return Response(self.get_serializer(invoice).data, status=status.HTTP_201_CREATED)


    def update(self, request, *args, **kwargs):
        raise ValidationError({"detail": "Purchasing records are changed only through controlled workflow actions."})

    def partial_update(self, request, *args, **kwargs):
        return self.update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        raise ValidationError({"detail": "Purchasing records cannot be deleted; retain the audit and financial history."})


class GoodsReceiptViewSet(viewsets.ModelViewSet):
    permission_classes = [IsActiveStaff]
    serializer_class = GoodsReceiptReadSerializer

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return GoodsReceiptNote.objects.none()
        qs = GoodsReceiptNote.objects.select_related("division", "purchase_order", "supplier_invoice", "received_by", "posted_by").prefetch_related("lines__purchase_order_line__material")
        return _scope(qs, profile, "purchasing.receipt.view")

    def create(self, request, *args, **kwargs):
        serializer = GoodsReceiptCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            receipt = create_goods_receipt(purchase_order_id=data["purchase_order"],
                supplier_invoice_id=data["supplier_invoice"], grn_number=data["grn_number"],
                received_date=data.get("received_date"), lines=[{
                    "purchase_order_line_id": x["purchase_order_line"],
                    "received_quantity": x["received_quantity"], "accepted_quantity": x["accepted_quantity"],
                    "rejected_quantity": x["rejected_quantity"], "discrepancy_reason": x.get("discrepancy_reason", ""),
                    "notes": x.get("notes", "")} for x in data["lines"]],
                notes=data.get("notes", ""), actor=active_staff_profile(request.user))
        except DjangoValidationError as exc:
            _raise_validation(exc)
        return Response(self.get_serializer(receipt).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="post")
    @transaction.atomic
    def post(self, request, pk=None):
        receipt = self.get_object()
        try:
            receipt = post_goods_receipt(receipt_id=receipt.pk, actor=active_staff_profile(request.user))
        except DjangoValidationError as exc:
            _raise_validation(exc)
        return Response(self.get_serializer(receipt).data)


    def update(self, request, *args, **kwargs):
        raise ValidationError({"detail": "Purchasing records are changed only through controlled workflow actions."})

    def partial_update(self, request, *args, **kwargs):
        return self.update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        raise ValidationError({"detail": "Purchasing records cannot be deleted; retain the audit and financial history."})


class SupplierPaymentViewSet(viewsets.ModelViewSet):
    permission_classes = [IsActiveStaff]
    serializer_class = SupplierPaymentReadSerializer

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return SupplierPayment.objects.none()
        qs = SupplierPayment.objects.select_related("supplier_invoice", "recorded_by")
        ids = permission_scope_division_ids(profile, "purchasing.finance.view")
        if ids is not None:
            qs = qs.filter(supplier_invoice__purchase_order__division_id__in=ids)
        return qs

    def create(self, request, *args, **kwargs):
        serializer = SupplierPaymentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            payment = record_supplier_payment(invoice_id=data["supplier_invoice"],
                payment_date=data.get("payment_date"), amount=data["amount"], method=data["method"],
                reference=data.get("reference", ""), notes=data.get("notes", ""),
                actor=active_staff_profile(request.user))
        except DjangoValidationError as exc:
            _raise_validation(exc)
        return Response(self.get_serializer(payment).data, status=status.HTTP_201_CREATED)


    def update(self, request, *args, **kwargs):
        raise ValidationError({"detail": "Purchasing records are changed only through controlled workflow actions."})

    def partial_update(self, request, *args, **kwargs):
        return self.update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        raise ValidationError({"detail": "Purchasing records cannot be deleted; retain the audit and financial history."})
