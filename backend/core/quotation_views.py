from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from django.http import HttpResponse

from .quotation_pdf import build_quotation_pdf

from .models import AuditEvent, Quotation, QuotationItem
from .permissions import (
    HasConfiguredRolePermission, active_staff_profile, is_founder,
    permission_scope_division_ids, has_permission,
)
from .quotation_serializers import QuotationSerializer, QuotationItemSerializer


class QuotationViewSet(viewsets.ModelViewSet):
    serializer_class = QuotationSerializer
    permission_classes = [HasConfiguredRolePermission]
    permission_codes = {
        "list": "quotation.view", "retrieve": "quotation.view",
        "create": "quotation.manage", "update": "quotation.manage",
        "partial_update": "quotation.manage", "destroy": "quotation.manage",
        "transition": "quotation.manage", "pdf": "quotation.view",
    }

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return Quotation.objects.none()
        queryset = Quotation.objects.select_related(
            "customer", "enquiry", "division", "prepared_by", "approved_by"
        ).prefetch_related("items")
        division_ids = permission_scope_division_ids(
            profile, self.permission_codes.get(self.action)
        )
        if division_ids is not None:
            queryset = queryset.filter(division_id__in=division_ids)
        return queryset

    def perform_create(self, serializer):
        profile = active_staff_profile(self.request.user)
        division_id = serializer.validated_data["division"].pk
        if not has_permission(profile, "quotation.manage", division_id=division_id):
            raise PermissionDenied("Your role cannot manage quotations in this division.")
        quotation = serializer.save()
        AuditEvent.objects.create(
            actor=profile, entity_type="Quotation", entity_id=quotation.pk,
            action="created",
            after_data={"quotation_number": quotation.quotation_number,
                        "customer_id": str(quotation.customer_id),
                        "division_id": str(quotation.division_id),
                        "total_amount": str(quotation.total_amount)},
        )

    def perform_update(self, serializer):
        profile = active_staff_profile(self.request.user)
        quotation = self.get_object()
        if not has_permission(profile, "quotation.manage", division_id=quotation.division_id):
            raise PermissionDenied("Your role cannot manage quotations in this division.")
        before = {
            "quotation_number": quotation.quotation_number,
            "subtotal": str(quotation.subtotal),
            "discount_amount": str(quotation.discount_amount),
            "tax_amount": str(quotation.tax_amount) if quotation.tax_amount is not None else None,
            "total_amount": str(quotation.total_amount),
        }
        quotation = serializer.save()
        AuditEvent.objects.create(
            actor=profile, entity_type="Quotation", entity_id=quotation.pk,
            action="updated", before_data=before,
            after_data={
                "quotation_number": quotation.quotation_number,
                "subtotal": str(quotation.subtotal),
                "discount_amount": str(quotation.discount_amount),
                "tax_amount": str(quotation.tax_amount) if quotation.tax_amount is not None else None,
                "total_amount": str(quotation.total_amount),
            },
        )

    def destroy(self, request, *args, **kwargs):
        quotation = self.get_object()
        if quotation.status != Quotation.Status.DRAFT:
            raise serializers.ValidationError({"detail": "Only Draft quotations can be deleted."})
        if quotation.salesorder_set.exists():
            raise serializers.ValidationError({"detail": "A quotation linked to a sales order cannot be deleted."})
        return super().destroy(request, *args, **kwargs)

    @action(detail=True, methods=["get"], url_path="pdf")
    def pdf(self, request, pk=None):
        quotation = self.get_object()
        profile = active_staff_profile(request.user)
        if not has_permission(profile, "quotation.view", division_id=quotation.division_id):
            raise PermissionDenied("You cannot view quotations in this division.")
        content = build_quotation_pdf(quotation)
        response = HttpResponse(content, content_type="application/pdf")
        response["Content-Disposition"] = (
            f'attachment; filename="quotation-{quotation.quotation_number}.pdf"'
        )
        response["X-Content-Type-Options"] = "nosniff"
        return response

    @action(detail=True, methods=["post"], url_path="transition")
    @transaction.atomic
    def transition(self, request, pk=None):
        quotation = self.get_object()
        profile = active_staff_profile(request.user)
        if not has_permission(profile, "quotation.manage", division_id=quotation.division_id):
            raise PermissionDenied("Your role cannot manage quotations in this division.")
        target = request.data.get("status")
        if quotation.status == Quotation.Status.DRAFT and target == Quotation.Status.PENDING:
            limit = quotation.division.manager_discount_limit_percentage
            special_discount = (
                not is_founder(quotation.prepared_by)
                and quotation.discount_amount > 0
                and (limit is None or quotation.subtotal <= 0 or quotation.discount_amount * 100 / quotation.subtotal > limit)
            )
            if special_discount and not str(request.data.get("reason", "")).strip():
                raise serializers.ValidationError({"reason": "A reason is required when submitting a quotation above the configured manager discount limit."})
        allowed = {
            Quotation.Status.DRAFT: {Quotation.Status.PENDING},
            Quotation.Status.PENDING: {Quotation.Status.SENT, Quotation.Status.REJECTED},
            Quotation.Status.SENT: {Quotation.Status.ACCEPTED, Quotation.Status.REJECTED, Quotation.Status.EXPIRED},
        }
        if target not in allowed.get(quotation.status, set()):
            raise serializers.ValidationError({"status": "This quotation status transition is not allowed."})
        if quotation.status == Quotation.Status.PENDING and not is_founder(profile):
            raise PermissionDenied("Only the Founder may approve or reject a quotation awaiting approval.")
        before = {"status": quotation.status, "approved_by_id": str(quotation.approved_by_id) if quotation.approved_by_id else None}
        quotation.status = target
        if target == Quotation.Status.SENT:
            quotation.approved_by = profile
            quotation.approved_at = timezone.now()
        quotation.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])
        AuditEvent.objects.create(
            actor=profile, entity_type="Quotation", entity_id=quotation.pk,
            action="status_changed", before_data=before,
            after_data={"status": quotation.status, "approved_by_id": str(quotation.approved_by_id) if quotation.approved_by_id else None},
            reason=request.data.get("reason", ""),
        )
        return Response(self.get_serializer(quotation).data)


class QuotationItemViewSet(viewsets.ModelViewSet):
    serializer_class = QuotationItemSerializer
    permission_classes = [HasConfiguredRolePermission]
    permission_codes = {
        "list": "quotation.view", "retrieve": "quotation.view",
        "create": "quotation.manage", "update": "quotation.manage",
        "partial_update": "quotation.manage", "destroy": "quotation.manage",
    }

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return QuotationItem.objects.none()
        queryset = QuotationItem.objects.select_related("quotation", "quotation__division")
        division_ids = permission_scope_division_ids(profile, self.permission_codes.get(self.action))
        if division_ids is not None:
            queryset = queryset.filter(quotation__division_id__in=division_ids)
        return queryset

    def get_serializer_context(self):
        context = super().get_serializer_context()
        quotation_id = self.request.data.get("quotation") or self.request.query_params.get("quotation")
        if quotation_id:
            context["quotation"] = Quotation.objects.filter(pk=quotation_id).first()
        return context

    def perform_create(self, serializer):
        profile = active_staff_profile(self.request.user)
        quotation = serializer.validated_data["quotation"]
        if not has_permission(profile, "quotation.manage", division_id=quotation.division_id):
            raise PermissionDenied("Your role cannot manage quotations in this division.")
        if quotation.status != Quotation.Status.DRAFT:
            raise serializers.ValidationError("Items can only be added to Draft quotations.")
        serializer.save()

    def perform_update(self, serializer):
        quotation = self.get_object().quotation
        profile = active_staff_profile(self.request.user)
        if not has_permission(profile, "quotation.manage", division_id=quotation.division_id):
            raise PermissionDenied("Your role cannot manage quotations in this division.")
        serializer.save()

    def perform_destroy(self, instance):
        if instance.quotation.status != Quotation.Status.DRAFT:
            raise serializers.ValidationError("Items can only be removed from Draft quotations.")
        instance.delete()
