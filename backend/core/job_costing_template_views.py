from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .job_costing_models import JobCostClosure, JobCostEstimate, JobCostingTemplate
from .models import AuditEvent, Division, JobCard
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
        ids = permission_scope_division_wide_ids(profile, "finance.cashbook.view")
        if not is_founder(profile) and ids == []:
            raise PermissionDenied("Job costing template access is restricted to authorized finance users.")
        rows = JobCostingTemplate.objects.select_related("division", "created_by")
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
            raise PermissionDenied("Only Founder may create reusable costing templates.")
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


class ApplyJobCostingTemplateView(APIView):
    permission_classes = [IsActiveStaff]

    @transaction.atomic
    def post(self, request, job_card_id):
        profile = active_staff_profile(request.user)
        if not is_founder(profile):
            raise PermissionDenied("Only Founder may apply reusable costing templates.")
        job = get_object_or_404(JobCard.objects.select_for_update().select_related("division"), pk=job_card_id)
        # A closed job's costing snapshot is final. Reject template application
        # before template lookup so inactive/foreign templates cannot mask the
        # closed-job invariant with a misleading 404.
        if JobCostClosure.objects.filter(job_card=job).exists():
            raise ValidationError({"detail": "Closed job costing cannot be changed by applying a template."})
        # Scope the lookup to the job's division so foreign-division template
        # identifiers are indistinguishable from missing templates (404).
        template = get_object_or_404(
            JobCostingTemplate.objects.select_for_update(),
            pk=request.data.get("template_id"), is_active=True,
            division_id=job.division_id,
        )
        lines = template.template_lines
        supplied = request.data.get("line_amounts")
        if not isinstance(supplied, list) or len(supplied) != len(lines):
            raise ValidationError({"line_amounts": "Provide one verified positive amount for every template line."})
        amounts = []
        for index, raw in enumerate(supplied):
            value = raw.get("amount") if isinstance(raw, dict) else raw
            try:
                amount = Decimal(str(value))
            except (InvalidOperation, TypeError, ValueError):
                raise ValidationError({"line_amounts": f"Line {index + 1} requires a valid verified amount."})
            if not amount.is_finite() or amount <= 0:
                raise ValidationError({"line_amounts": f"Line {index + 1} amount must be finite and greater than zero."})
            amounts.append(amount)
        latest = job.cost_estimates.order_by("-revision").values_list("revision", flat=True).first() or 0
        revision = latest + 1
        created = []
        for line, amount in zip(lines, amounts):
            estimate = JobCostEstimate(
                job_card=job, cost_type=line["cost_type"],
                description=str(line["description"]).strip(), amount=amount,
                planned_quantity=line.get("planned_quantity") or None,
                planned_unit=str(line.get("planned_unit", "")),
                planned_minutes=line.get("planned_minutes") or None,
                planned_area_sq_ft=line.get("planned_area_sq_ft") or None,
                planned_hours=line.get("planned_hours") or None,
                planned_rate=line.get("planned_rate") or None,
                planned_layout_notes=str(line.get("planned_layout_notes", "")),
                revision=revision, source_reference=f"costing-template:{template.pk}",
                created_by=profile,
            )
            estimate.full_clean()
            estimate.save()
            created.append({
                "id": str(estimate.pk), "cost_type": estimate.cost_type,
                "description": estimate.description, "amount": str(estimate.amount),
                "planned_quantity": str(estimate.planned_quantity) if estimate.planned_quantity is not None else None,
                "planned_unit": estimate.planned_unit,
                "planned_minutes": str(estimate.planned_minutes) if estimate.planned_minutes is not None else None,
                "planned_area_sq_ft": str(estimate.planned_area_sq_ft) if estimate.planned_area_sq_ft is not None else None,
                "planned_hours": str(estimate.planned_hours) if estimate.planned_hours is not None else None,
                "planned_rate": str(estimate.planned_rate) if estimate.planned_rate is not None else None,
                "planned_layout_notes": estimate.planned_layout_notes,
                "revision": estimate.revision,
            })
        AuditEvent.objects.create(
            actor=profile, entity_type="JobCostingTemplate", entity_id=template.pk,
            action="template_applied_to_job",
            after_data={"job_card_id": str(job.pk), "revision": revision, "estimate_ids": [row["id"] for row in created]},
        )
        return Response({
            "template_id": str(template.pk), "job_card_id": str(job.pk),
            "estimate_revision": revision, "created_count": len(created), "estimates": created,
        }, status=status.HTTP_201_CREATED)
