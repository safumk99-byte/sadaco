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
from .quotation_serializers import (
    QuotationSerializer, QuotationItemSerializer,
    requires_special_discount_approval,
)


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

    @transaction.atomic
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
        for item in quotation.items.all():
            AuditEvent.objects.create(
                actor=profile, entity_type="QuotationItem", entity_id=item.pk,
                action="created",
                after_data={
                    "quotation_id": str(item.quotation_id),
                    "line_number": item.line_number,
                    "description": item.description,
                    "dimensions": item.dimensions,
                    "quantity": str(item.quantity),
                    "unit": item.unit,
                    "unit_price": str(item.unit_price),
                    "line_total": str(item.line_total),
                    "image_file_id": str(item.image_file_id) if item.image_file_id else None,
                },
            )

    @transaction.atomic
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
        items_were_replaced = "items" in serializer.validated_data
        previous_items = [
            {
                "id": item.pk,
                "data": {
                    "quotation_id": str(item.quotation_id),
                    "line_number": item.line_number,
                    "description": item.description,
                    "dimensions": item.dimensions,
                    "quantity": str(item.quantity),
                    "unit": item.unit,
                    "unit_price": str(item.unit_price),
                    "line_total": str(item.line_total),
                    "image_file_id": str(item.image_file_id) if item.image_file_id else None,
                },
            }
            for item in quotation.items.all()
        ] if items_were_replaced else []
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
        if items_were_replaced:
            for old_item in previous_items:
                AuditEvent.objects.create(
                    actor=profile, entity_type="QuotationItem",
                    entity_id=old_item["id"], action="deleted",
                    before_data=old_item["data"],
                )
            for item in quotation.items.all():
                AuditEvent.objects.create(
                    actor=profile, entity_type="QuotationItem",
                    entity_id=item.pk, action="created",
                    after_data={
                        "quotation_id": str(item.quotation_id),
                        "line_number": item.line_number,
                        "description": item.description,
                        "dimensions": item.dimensions,
                        "quantity": str(item.quantity),
                        "unit": item.unit,
                        "unit_price": str(item.unit_price),
                        "line_total": str(item.line_total),
                        "image_file_id": str(item.image_file_id) if item.image_file_id else None,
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
            special_discount = requires_special_discount_approval(quotation)
            if special_discount and not str(request.data.get("reason", "")).strip():
                raise serializers.ValidationError({"reason": "A reason is required when submitting a quotation above the configured manager discount limit."})
        allowed = {
            Quotation.Status.DRAFT: {Quotation.Status.PENDING},
            Quotation.Status.PENDING: {Quotation.Status.SENT, Quotation.Status.REJECTED},
            Quotation.Status.SENT: {Quotation.Status.ACCEPTED, Quotation.Status.REJECTED, Quotation.Status.EXPIRED},
        }
        if target not in allowed.get(quotation.status, set()):
            raise serializers.ValidationError({"status": "This quotation status transition is not allowed."})
        if (
            quotation.status == Quotation.Status.PENDING
            and target in {Quotation.Status.SENT, Quotation.Status.REJECTED}
            and requires_special_discount_approval(quotation)
            and not is_founder(profile)
        ):
            raise PermissionDenied(
                "Only the Founder may approve or reject a quotation with a special discount."
            )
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

    @staticmethod
    def _item_audit_data(item):
        return {
            "quotation_id": str(item.quotation_id),
            "line_number": item.line_number,
            "description": item.description,
            "dimensions": item.dimensions,
            "quantity": str(item.quantity),
            "unit": item.unit,
            "unit_price": str(item.unit_price),
            "line_total": str(item.line_total),
            "image_file_id": str(item.image_file_id) if item.image_file_id else None,
        }

    @transaction.atomic
    def perform_create(self, serializer):
        profile = active_staff_profile(self.request.user)
        quotation = serializer.validated_data["quotation"]
        if not has_permission(profile, "quotation.manage", division_id=quotation.division_id):
            raise PermissionDenied("Your role cannot manage quotations in this division.")
        if quotation.status != Quotation.Status.DRAFT:
            raise serializers.ValidationError("Items can only be added to Draft quotations.")
        item = serializer.save()
        AuditEvent.objects.create(
            actor=profile, entity_type="QuotationItem", entity_id=item.pk,
            action="created", after_data=self._item_audit_data(item),
        )

    @transaction.atomic
    def perform_update(self, serializer):
        item = self.get_object()
        quotation = item.quotation
        profile = active_staff_profile(self.request.user)
        if not has_permission(profile, "quotation.manage", division_id=quotation.division_id):
            raise PermissionDenied("Your role cannot manage quotations in this division.")
        if quotation.status != Quotation.Status.DRAFT:
            raise serializers.ValidationError("Items can only be changed while the quotation is Draft.")
        before = self._item_audit_data(item)
        item = serializer.save()
        AuditEvent.objects.create(
            actor=profile, entity_type="QuotationItem", entity_id=item.pk,
            action="updated", before_data=before,
            after_data=self._item_audit_data(item),
        )

    @transaction.atomic
    def perform_destroy(self, instance):
        profile = active_staff_profile(self.request.user)
        if not has_permission(profile, "quotation.manage", division_id=instance.quotation.division_id):
            raise PermissionDenied("Your role cannot manage quotations in this division.")
        if instance.quotation.status != Quotation.Status.DRAFT:
            raise serializers.ValidationError("Items can only be removed from Draft quotations.")
        before = self._item_audit_data(instance)
        item_id = instance.pk
        instance.delete()
        AuditEvent.objects.create(
            actor=profile, entity_type="QuotationItem", entity_id=item_id,
            action="deleted", before_data=before,
        )
