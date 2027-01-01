from django.core.exceptions import ValidationError as DjangoValidationError
from django.shortcuts import get_object_or_404
from django.db import transaction
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .job_costing_models import JobCostingTemplate
from .models import AuditEvent, Division
from .permissions import IsActiveStaff, active_staff_profile, is_founder, permission_scope_division_wide_ids


def _template_data(row):
    return {
        "id": str(row.pk), "division": str(row.division_id),
        "division_name": row.division.name, "name": row.name,
        "product_type": row.product_type, "description": row.description,
        "template_lines": row.template_lines, "is_active": row.is_active,
        "created_by": row.created_by.display_name,
        "created_at": row.created_at.isoformat(),
    }


class JobCostingTemplateView(APIView):
    permission_classes = [IsActiveStaff]

    def get(self, request):
        profile = active_staff_profile(request.user)
        if not (is_founder(profile) or permission_scope_division_wide_ids(profile, "finance.cashbook.view") != []):
            raise PermissionDenied("Job costing template access is restricted to authorized finance users.")
        rows = JobCostingTemplate.objects.select_related("division", "created_by")
        ids = permission_scope_division_wide_ids(profile, "finance.cashbook.view")
        if not is_founder(profile) and ids is not None:
            rows = rows.filter(division_id__in=ids)
        division = request.query_params.get("division")
        if division:
            rows = rows.filter(division_id=division)
        if request.query_params.get("include_inactive") != "true":
            rows = rows.filter(is_active=True)
        return Response([_template_data(row) for row in rows])

    @transaction.atomic
    def post(self, request):
        profile = active_staff_profile(request.user)
        if not is_founder(profile):
            raise PermissionDenied("Only Founder may create or change reusable costing templates.")
        try:
            division = Division.objects.get(pk=request.data.get("division"), is_active=True)
        except (Division.DoesNotExist, ValueError, TypeError):
            raise ValidationError({"division": "Select a valid active division."})
        row = JobCostingTemplate(
            division=division, name=str(request.data.get("name", "")).strip(),
            product_type=str(request.data.get("product_type", "")).strip(),
            description=str(request.data.get("description", "")).strip(),
            template_lines=request.data.get("template_lines", []),
            is_active=request.data.get("is_active", True), created_by=profile,
        )
        try:
            row.full_clean()
            row.save()
        except DjangoValidationError as exc:
            raise ValidationError(getattr(exc, "message_dict", exc.messages))
        AuditEvent.objects.create(
            actor=profile, entity_type="JobCostingTemplate", entity_id=row.pk,
            action="template_created", after_data=_template_data(row),
        )
        return Response(_template_data(row), status=status.HTTP_201_CREATED)

    @transaction.atomic
    def patch(self, request):
        profile = active_staff_profile(request.user)
        if not is_founder(profile):
            raise PermissionDenied("Only Founder may edit or deactivate costing templates.")
        row = get_object_or_404(JobCostingTemplate.objects.select_for_update(), pk=request.data.get("id"))
        before = _template_data(row)
        for field in ("name", "product_type", "description", "template_lines", "is_active"):
            if field in request.data:
                setattr(row, field, request.data[field])
        try:
            row.full_clean()
            row.save()
        except DjangoValidationError as exc:
            raise ValidationError(getattr(exc, "message_dict", exc.messages))
        AuditEvent.objects.create(
            actor=profile, entity_type="JobCostingTemplate", entity_id=row.pk,
            action="template_updated", before_data=before, after_data=_template_data(row),
        )
        return Response(_template_data(row))

    def delete(self, request):
        raise ValidationError({"detail": "Costing templates are retained for audit; deactivate them instead."})
