from django.core.exceptions import ValidationError
from decimal import Decimal
from django.core.files.storage import default_storage
from django.http import FileResponse, Http404
from django.utils.text import get_valid_filename
import hashlib
import mimetypes
from pathlib import Path
import uuid
from django.db import transaction
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.views import APIView
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError as APIValidationError
from rest_framework.response import Response

from .models import (
    AuditEvent, Division, QuotationItem, JobCard, JobCardMaterialLine, ProductionStage, ProductionUpdate,
    DesignRevision, DesignRevisionFile, StaffProfile, StaffTask, TaskUpdate, StoredFile, WorkTimeEntry, staff_has_division_access, staff_has_division_membership,
)
from .permissions import IsActiveStaff, active_staff_profile, has_permission, is_founder, permission_scope_dimensions
from .site_visit_models import SiteVisit
from .qc_models import QCInspection
from .inventory_models import StockMovement
from .machine_models import MachineOperation
from .job_costing_models import JobLabourRate, JobCostAdjustment, JobCostEstimate, JobCostClosure, JobCostingTemplate
from .job_costing_services import calculate_job_cost
from .production_serializers import (
    JobCardCreateSerializer, JobCardSerializer, ProductionProgressSerializer,
    ProductionStageAssignmentSerializer, ProductionStageSerializer,
    JobCardMaterialLineSerializer, WorkTimeEntrySerializer,
    StaffTaskSerializer, TaskUpdateReadSerializer, TaskUpdateSubmissionSerializer,
)

# These are the production stages explicitly named in the SADACO final requirements.
STANDARD_PRODUCTION_STAGES = (
    ("design", "Design"),
    ("acrylic-laser-cutting", "Acrylic laser cutting"),
    ("wood-cnc-cutting", "Wood CNC cutting"),
    ("assembly-sticking", "Assembly / sticking"),
    ("polishing-painting", "Polishing / painting"),
    ("electrical-led", "Electrical / LED"),
    ("final-assembly-qc", "Final assembly / QC"),
    ("packing-installation", "Packing / installation"),
)


def _require_production_permission(profile, code, division_id, department_id=None):
    if not has_permission(
        profile, code, division_id=division_id, department_id=department_id
    ):
        raise PermissionDenied("Your active role does not grant this production action.")


def _validate_material_issue_reconciliation(line, *, actual_quantity=None):
    if not line.source_issue_id:
        return
    issue = StockMovement.objects.select_for_update().get(pk=line.source_issue_id)
    wastage = StockMovement.objects.filter(
        source_issue=issue,
        movement_type=StockMovement.MovementType.WASTAGE,
        reversal_of__isnull=True,
        reversed_by__isnull=True,
    ).aggregate(total=Sum("quantity"))["total"] or Decimal("0")
    offcuts = StockMovement.objects.filter(
        source_issue=issue,
        movement_type=StockMovement.MovementType.OFFCUT_RETURN,
        reversal_of__isnull=True,
        reversed_by__isnull=True,
    ).aggregate(total=Sum("quantity"))["total"] or Decimal("0")
    actual = actual_quantity if actual_quantity is not None else line.actual_quantity
    if actual is not None and Decimal(str(actual)) + wastage + offcuts > issue.quantity:
        raise APIValidationError({
            "actual_quantity": (
                "Actual consumed quantity plus recorded wastage and reusable offcut "
                "returns cannot exceed the exact source JOB_ISSUE quantity."
            )
        })


class JobCardViewSet(viewsets.ModelViewSet):
    permission_classes = [IsActiveStaff]

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return JobCard.objects.none()
        if is_founder(profile):
            return JobCard.objects.select_related(
                "sales_order", "approved_design_revision", "division"
            ).prefetch_related("stages", "approved_design_revision__files")
        manager_divisions = set()
        manager_departments = set()
        for permission_code in (
            "production.jobcard.view", "production.qc.inspect", "production.machine.record", "production.delivery.manage",
        ):
            scope = permission_scope_dimensions(profile, permission_code)
            if scope is None:
                return JobCard.objects.select_related(
                    "sales_order", "approved_design_revision", "division"
                ).prefetch_related("stages", "approved_design_revision__files")
            manager_divisions.update(scope["division_ids"])
            manager_departments.update(scope["department_ids"])
        assigned_ids = ProductionStage.objects.filter(
            assigned_to=profile
        ).values_list("job_card_id", flat=True)
        return JobCard.objects.filter(
            Q(division_id__in=manager_divisions)
            | Q(department_id__in=manager_departments)
            | Q(pk__in=assigned_ids)
        ).select_related(
            "sales_order", "approved_design_revision", "division"
        ).prefetch_related("stages", "approved_design_revision__files").distinct()

    def get_serializer_class(self):
        if self.action == "create":
            return JobCardCreateSerializer
        return JobCardSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = active_staff_profile(request.user)
        division = serializer.validated_data["division"]
        _require_production_permission(
            profile, "production.jobcard.create", division.pk,
            serializer.validated_data["department"].pk,
        )
        try:
            with transaction.atomic():
                job_card = serializer.save()
                for sequence, (code, name) in enumerate(STANDARD_PRODUCTION_STAGES, start=1):
                    ProductionStage.objects.create(
                        job_card=job_card,
                        stage_code=code,
                        stage_name=name,
                        sequence_number=sequence,
                    )
                AuditEvent.objects.create(
                    actor=profile,
                    entity_type="JobCard",
                    entity_id=job_card.pk,
                    action="created",
                    after_data={
                        "job_number": job_card.job_number,
                        "sales_order_id": str(job_card.sales_order_id),
                        "approved_design_revision_id": str(job_card.approved_design_revision_id),
                        "division_id": str(job_card.division_id),
                        "production_stages_created": len(STANDARD_PRODUCTION_STAGES),
                    },
                )
        except ValidationError as exc:
            raise APIValidationError(getattr(exc, "message_dict", exc.messages))
        output = JobCardSerializer(job_card, context=self.get_serializer_context())
        return Response(output.data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        raise APIValidationError({"detail": "Job cards are updated through controlled production workflows."})

    def partial_update(self, request, *args, **kwargs):
        return self.update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        raise APIValidationError({"detail": "Job cards cannot be deleted; use an authorized cancellation workflow."})



    @action(detail=True, methods=["post"], url_path="costing/apply-template")
    @transaction.atomic
    def apply_costing_template(self, request, pk=None):
        job = self.get_object()
        profile = active_staff_profile(request.user)
        if not (is_founder(profile) or has_permission(profile, "finance.expense.record", division_id=job.division_id)):
            raise PermissionDenied("Only Founder or an authorized finance user may apply a costing template.")
        if JobCostClosure.objects.filter(job_card=job).exists():
            raise APIValidationError({"detail": "A closed job cannot receive a revised estimate."})
        template_id = request.data.get("template_id")
        template = get_object_or_404(
            JobCostingTemplate.objects.select_for_update(),
            pk=template_id, division_id=job.division_id, is_active=True,
        )
        lines = template.template_lines
        amounts = request.data.get("line_amounts")
        if not isinstance(amounts, list) or len(amounts) != len(lines):
            raise APIValidationError({
                "line_amounts": "Provide one verified positive amount for every template line, in the same order. Template rates are never inferred."
            })
        latest = JobCostEstimate.objects.filter(job_card=job).order_by("-revision").values_list("revision", flat=True).first() or 0
        revision = latest + 1
        created = []
        for index, (line, supplied) in enumerate(zip(lines, amounts)):
            if not isinstance(supplied, dict) or str(supplied.get("line_index")) != str(index):
                raise APIValidationError({"line_amounts": f"Line {index + 1} must include its matching line_index."})
            try:
                amount = Decimal(str(supplied.get("amount", "")))
            except Exception:
                raise APIValidationError({"line_amounts": f"Line {index + 1} requires a valid amount."})
            if not amount.is_finite() or amount <= 0:
                raise APIValidationError({"line_amounts": f"Line {index + 1} amount must be finite and greater than zero."})
            dimensions = {}
            for field in ("planned_quantity", "planned_minutes", "planned_area_sq_ft", "planned_hours", "planned_rate"):
                raw = line.get(field)
                if raw not in (None, ""):
                    try:
                        value = Decimal(str(raw))
                    except Exception:
                        raise APIValidationError({"template": f"Template line {index + 1} has an invalid {field}."})
                    if not value.is_finite() or value < 0:
                        raise APIValidationError({"template": f"Template line {index + 1} has an invalid {field}."})
                    dimensions[field] = value
            entry = JobCostEstimate.objects.create(
                job_card=job, cost_type=line["cost_type"],
                description=str(line["description"]).strip(), amount=amount,
                revision=revision, source_reference=f"template:{template.pk}",
                planned_unit=str(line.get("planned_unit", "")).strip(),
                planned_layout_notes=str(line.get("planned_layout_notes", "")).strip(),
                created_by=profile, **dimensions,
            )
            created.append(entry)
        AuditEvent.objects.create(
            actor=profile, entity_type="JobCostingTemplate", entity_id=template.pk,
            action="template_applied", after_data={
                "template_id": str(template.pk), "job_card_id": str(job.pk),
                "job_number": job.job_number, "estimate_revision": revision,
                "estimate_ids": [str(row.pk) for row in created],
                "line_amounts": [str(row.amount) for row in created],
            },
        )
        return Response({
            "template_id": str(template.pk), "job_card_id": str(job.pk),
            "estimate_revision": revision, "created_count": len(created),
            "estimates": [{
                "id": str(row.pk), "cost_type": row.cost_type,
                "description": row.description, "amount": str(row.amount),
                "planned_quantity": str(row.planned_quantity) if row.planned_quantity is not None else None,
                "planned_unit": row.planned_unit,
                "planned_minutes": str(row.planned_minutes) if row.planned_minutes is not None else None,
                "planned_area_sq_ft": str(row.planned_area_sq_ft) if row.planned_area_sq_ft is not None else None,
                "planned_hours": str(row.planned_hours) if row.planned_hours is not None else None,
            } for row in created],
        }, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get", "post"], url_path="costing")
    @transaction.atomic
    def costing(self, request, pk=None):
        job = self.get_object()
        profile = active_staff_profile(request.user)
        if not (is_founder(profile) or has_permission(profile, "finance.cashbook.view", division_id=job.division_id)):
            raise PermissionDenied("Job costing is restricted to Founder and authorized finance users.")

        if request.method == "POST":
            if not (is_founder(profile) or has_permission(profile, "finance.expense.record", division_id=job.division_id)):
                raise PermissionDenied("You do not have permission to record job cost entries.")
            record_type = str(request.data.get("record_type", "actual")).strip()
            # Lock the job row for every costing write, not only closure. This
            # serializes estimate/actual writes against a concurrent close.
            job = JobCard.objects.select_for_update().get(pk=job.pk)
            if JobCostClosure.objects.filter(job_card=job).exists():
                raise APIValidationError({"detail": "Job costing has already been closed; closure records are immutable."})
            if record_type == "close":
                # The job row lock guarantees one closure and blocks concurrent costing writes.
                notes = str(request.data.get("notes", "")).strip()
                current_cost = calculate_job_cost(job)
                closure_blockers = {}
                if current_cost["incomplete_material_reconciliation"]:
                    closure_blockers["material_reconciliation"] = current_cost["incomplete_material_reconciliation"]
                if current_cost["missing_material_rate_count"]:
                    closure_blockers["missing_material_rate_count"] = current_cost["missing_material_rate_count"]
                if current_cost["missing_labour_rate_count"]:
                    closure_blockers["missing_labour_rate_count"] = current_cost["missing_labour_rate_count"]
                if current_cost["open_timers"]:
                    closure_blockers["open_timers"] = current_cost["open_timers"]
                if closure_blockers:
                    raise APIValidationError({
                        **closure_blockers,
                        "detail": "Every job material line must be linked to a stock issue and fully reconciled before closing job costing; resolve missing material/labour rates and open work timers as well.",
                    })
                closure = JobCostClosure.objects.create(job_card=job, closed_by=profile, notes=notes)
                entry = closure
                entity_type, action = "JobCostClosure", "job_cost_closed"
            cost_type = str(request.data.get("cost_type", "")).strip()
            description = str(request.data.get("description", "")).strip()
            reference = str(request.data.get("source_reference", "")).strip()
            amount = Decimal("0")
            if record_type != "close":
                try:
                    amount = Decimal(str(request.data.get("amount", "")))
                except Exception:
                    raise APIValidationError({"amount": "Enter a valid cost amount."})
                if not amount.is_finite():
                    raise APIValidationError({"amount": "Amount must be a finite number."})
                if not description or amount <= 0:
                    raise APIValidationError({"detail": "A description and positive amount are required."})
            if record_type == "close":
                pass
            elif record_type == "estimate":
                if cost_type not in JobCostEstimate.CostType.values:
                    raise APIValidationError({"cost_type": "Select a valid estimate category."})
                latest = JobCostEstimate.objects.filter(job_card=job).order_by("-revision").values_list("revision", flat=True).first() or 0
                try:
                    revision = int(request.data.get("revision", latest or 1))
                except (TypeError, ValueError):
                    raise APIValidationError({"revision": "Revision must be a positive integer."})
                if revision < 1 or revision not in {max(1, latest), latest + 1}:
                    raise APIValidationError({"revision": "Add to the current estimate revision or start the next revision."})
                dimension_fields = (
                    "planned_quantity", "planned_minutes", "planned_area_sq_ft",
                    "planned_hours", "planned_rate",
                )
                dimensions = {}
                for field in dimension_fields:
                    raw_value = request.data.get(field)
                    if raw_value not in (None, ""):
                        try:
                            dimensions[field] = Decimal(str(raw_value))
                        except Exception:
                            raise APIValidationError({field: "Enter a valid non-negative number."})
                        if not dimensions[field].is_finite():
                            raise APIValidationError({field: "Value must be a finite number."})
                        if dimensions[field] < 0:
                            raise APIValidationError({field: "Value cannot be negative."})
                planned_staff_id = request.data.get("planned_staff") or None
                if planned_staff_id:
                    from .models import StaffProfile
                    planned_staff = get_object_or_404(StaffProfile, pk=planned_staff_id)
                    if not staff_has_division_access(planned_staff.pk, job.division_id):
                        raise APIValidationError({"planned_staff": "Planned employee must belong to this job division."})
                else:
                    planned_staff = None
                entry = JobCostEstimate.objects.create(
                    job_card=job, cost_type=cost_type, description=description,
                    amount=amount, revision=revision, source_reference=reference,
                    planned_unit=str(request.data.get("planned_unit", "")).strip(),
                    planned_staff=planned_staff,
                    planned_layout_notes=str(request.data.get("planned_layout_notes", "")).strip(),
                    created_by=profile, **dimensions,
                )
                entity_type, action = "JobCostEstimate", "estimate_recorded"
            elif record_type == "actual":
                if cost_type not in JobCostAdjustment.CostType.values:
                    raise APIValidationError({"cost_type": "Select a valid actual cost category."})
                entry = JobCostAdjustment.objects.create(
                    job_card=job, cost_type=cost_type, description=description,
                    amount=amount, source_reference=reference, created_by=profile,
                )
                entity_type, action = "JobCostAdjustment", "recorded"
            else:
                raise APIValidationError({"record_type": "Record type must be estimate or actual."})
            AuditEvent.objects.create(
                actor=profile, entity_type=entity_type, entity_id=entry.pk,
                action=action, after_data=({"job_card_id": str(job.pk), "record_type": "close", "notes": entry.notes}
                if record_type == "close" else {"job_card_id": str(job.pk),
                "record_type": record_type, "cost_type": getattr(entry, "cost_type", None),
                "amount": str(getattr(entry, "amount", "")), "source_reference": getattr(entry, "source_reference", ""),
                **({
                    **{field: str(getattr(entry, field)) if getattr(entry, field) is not None else None for field in
                       ("planned_quantity", "planned_minutes", "planned_area_sq_ft", "planned_hours", "planned_rate")},
                    "planned_unit": getattr(entry, "planned_unit", ""),
                    "planned_staff_id": str(entry.planned_staff_id) if getattr(entry, "planned_staff_id", None) else None,
                    "planned_layout_notes": getattr(entry, "planned_layout_notes", ""),
                } if record_type == "estimate" else {})}),
            )

        summary = calculate_job_cost(job)
        adjustment_rows = summary["adjustments"]
        return Response({
            "job_card_id": str(job.pk), "job_number": job.job_number,
            "division_id": str(job.division_id), "currency": "INR",
            "material": {"cost": str(summary["material_cost"]), "movement_count": summary["movement_count"],
                         "missing_rate_count": summary["missing_material_rate_count"]},
            "wastage": {"cost": str(summary["wastage_cost"]), "movement_count": summary["wastage_movement_count"]},
            "machine": {"cost": str(summary["machine_cost"]), "operation_count": summary["machine_operation_count"]},
            "labour": {"cost": str(summary["labour_cost"]) if summary["labour_cost"] is not None else None,
                       "hours": str(summary["labour_hours"]), "entry_count": summary["work_time_entry_count"],
                       "open_timers": summary["open_timers"],
                       "missing_rate_count": summary["missing_labour_rate_count"]},
            "additional": {"cost": str(summary["additional_cost"]), "entries": [
                {"id": str(row.pk), "cost_type": row.cost_type, "description": row.description,
                 "amount": str(row.amount), "source_reference": row.source_reference,
                 "created_by": row.created_by.display_name, "created_at": row.created_at.isoformat()}
                for row in adjustment_rows
            ]},
            "known_cost_subtotal": str(summary["known_cost_subtotal"]),
            "estimate_revision": summary["estimate_revision"],
            "estimated_cost": str(summary["estimated_cost"]) if summary["estimated_cost"] is not None else None,
            "estimated_cost_by_type": {key: str(value) for key, value in summary["estimated_cost_by_type"].items()},
            "actual_cost_by_type": {key: str(value) for key, value in summary["actual_cost_by_type"].items()} if summary["actual_cost_by_type"] is not None else None,
            "cost_variance": str(summary["cost_variance"]) if summary["cost_variance"] is not None else None,
            "cost_variance_by_type": {key: str(value) for key, value in summary["cost_variance_by_type"].items()} if summary["cost_variance_by_type"] is not None else None,
            "over_estimate": summary["over_estimate"],
            "cost_variance_status": summary["cost_variance_status"],
            "dimension_comparison": {
                category: {
                    key: ([str(item) for item in value] if isinstance(value, list) else
                          str(value) if isinstance(value, Decimal) else value)
                    for key, value in dimensions.items()
                }
                for category, dimensions in summary["dimension_comparison"].items()
            },
            "material_reconciliation": [{**row, "issued_quantity": str(row["issued_quantity"]), "actual_quantity": str(row["actual_quantity"]) if row["actual_quantity"] is not None else None, "wastage_quantity": str(row["wastage_quantity"]), "reusable_offcut_quantity": str(row["reusable_offcut_quantity"]), "unallocated_quantity": str(row["unallocated_quantity"]) if row["unallocated_quantity"] is not None else None} for row in summary["material_reconciliation"]],
            "closure": {"closed": summary["closure_current"], "closed_by": summary["closure"].closed_by.display_name if summary["closure"] else None,
                "closed_at": summary["closure"].created_at.isoformat() if summary["closure"] else None,
                "notes": summary["closure"].notes if summary["closure"] else ""},
            "estimates": [{"id": str(row.pk), "cost_type": row.cost_type, "description": row.description,
                "amount": str(row.amount), "revision": row.revision, "source_reference": row.source_reference,
                "planned_quantity": str(row.planned_quantity) if row.planned_quantity is not None else None,
                "planned_unit": row.planned_unit,
                "planned_minutes": str(row.planned_minutes) if row.planned_minutes is not None else None,
                "planned_area_sq_ft": str(row.planned_area_sq_ft) if row.planned_area_sq_ft is not None else None,
                "planned_hours": str(row.planned_hours) if row.planned_hours is not None else None,
                "planned_rate": str(row.planned_rate) if row.planned_rate is not None else None,
                "planned_staff": row.planned_staff.display_name if row.planned_staff else None,
                "planned_layout_notes": row.planned_layout_notes,
                "created_by": row.created_by.display_name, "created_at": row.created_at.isoformat()}
                for row in summary["estimates"]],
            "actual_cost": str(summary["actual_cost"]) if summary["actual_cost"] is not None else None,
            "cost_status": "complete" if summary["complete"] else "incomplete",
            "incomplete_reasons": [
                *([ "Actual job costs have not been reviewed and closed by an authorized finance user." ] if not summary["closure_current"] else []),
                *([ "Material movements are missing captured unit rates." ] if summary["missing_material_rate_count"] else []),
                *([ "Work-time entries are missing configured labour-rate snapshots." ] if summary["missing_labour_rate_count"] else []),
                *([ "One or more employee timers are still running." ] if summary["open_timers"] else []),
                *([ "One or more job material lines are awaiting a stock issue or are not fully reconciled (actual consumption, wastage and reusable offcut must account for the issued quantity)." ] if summary["incomplete_material_reconciliation"] else []),
            ],
            "revenue_allocation": "not_allocated",
            "note": "Order revenue is not assigned to an individual job when an order may contain multiple job cards.",
        })

    @action(detail=True, methods=["get", "post"], url_path="materials")
    @transaction.atomic
    def materials(self, request, pk=None):
        job = self.get_object()
        profile = active_staff_profile(request.user)
        can_manage = has_permission(
            profile, "production.stage.manage", division_id=job.division_id,
            department_id=job.department_id,
        )
        assigned = ProductionStage.objects.filter(
            job_card=job, assigned_to=profile
        ).exists()
        if not (can_manage or assigned):
            raise PermissionDenied("Only assigned production staff or an authorized manager may access job materials.")
        if request.method == "GET":
            rows = job.material_lines.all()
            return Response(JobCardMaterialLineSerializer(rows, many=True).data)
        if not can_manage:
            raise PermissionDenied("Only an authorized production manager may add planned material lines.")
        serializer = JobCardMaterialLineSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        candidate = JobCardMaterialLine(
            job_card=job, **serializer.validated_data
        )
        _validate_material_issue_reconciliation(candidate)
        try:
            line = serializer.save(job_card=job)
        except ValidationError as exc:
            raise APIValidationError(getattr(exc, "message_dict", exc.messages))
        AuditEvent.objects.create(
            actor=profile, entity_type="JobCardMaterialLine", entity_id=line.pk,
            action="created",
            after_data={"job_card_id": str(job.pk), "material_name": line.material_name,
                        "planned_quantity": str(line.planned_quantity),
                        "inventory_material_id": str(line.inventory_material_id) if line.inventory_material_id else None,
                        "source_issue_id": str(line.source_issue_id) if line.source_issue_id else None},
        )
        return Response(JobCardMaterialLineSerializer(line).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["patch"], url_path=r"materials/(?P<material_id>[^/.]+)")
    @transaction.atomic
    def update_material(self, request, pk=None, material_id=None):
        job = self.get_object()
        profile = active_staff_profile(request.user)
        line = get_object_or_404(JobCardMaterialLine, pk=material_id, job_card=job)
        can_manage = has_permission(
            profile, "production.stage.manage", division_id=job.division_id,
            department_id=job.department_id,
        )
        assigned = ProductionStage.objects.filter(
            job_card=job, assigned_to=profile
        ).exists()
        if not (can_manage or assigned):
            raise PermissionDenied("Only assigned production staff or an authorized manager may update job materials.")
        allowed = set(request.data.keys())
        if not can_manage and not allowed.issubset({"actual_quantity", "actual_area_sq_ft", "sheets_used", "layout_notes", "notes"}):
            raise PermissionDenied("Assigned staff may update actual usage and notes only.")
        before = {
            "inventory_material_id": str(line.inventory_material_id) if line.inventory_material_id else None,
            "source_issue_id": str(line.source_issue_id) if line.source_issue_id else None,
            "actual_quantity": str(line.actual_quantity) if line.actual_quantity is not None else None,
            "actual_area_sq_ft": str(line.actual_area_sq_ft) if line.actual_area_sq_ft is not None else None,
            "sheets_used": str(line.sheets_used) if line.sheets_used is not None else None,
            "layout_notes": line.layout_notes,
            "notes": line.notes,
        }
        serializer = JobCardMaterialLineSerializer(
            line, data=request.data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        candidate = line
        for field, value in serializer.validated_data.items():
            setattr(candidate, field, value)
        _validate_material_issue_reconciliation(
            candidate, actual_quantity=candidate.actual_quantity
        )
        try:
            line = serializer.save()
        except ValidationError as exc:
            raise APIValidationError(getattr(exc, "message_dict", exc.messages))
        AuditEvent.objects.create(
            actor=profile, entity_type="JobCardMaterialLine", entity_id=line.pk,
            action="updated", before_data=before,
            after_data={
                "inventory_material_id": str(line.inventory_material_id) if line.inventory_material_id else None,
                "source_issue_id": str(line.source_issue_id) if line.source_issue_id else None,
                "actual_quantity": str(line.actual_quantity) if line.actual_quantity is not None else None,
                "actual_area_sq_ft": str(line.actual_area_sq_ft) if line.actual_area_sq_ft is not None else None,
                "sheets_used": str(line.sheets_used) if line.sheets_used is not None else None,
                "layout_notes": line.layout_notes,
                "notes": line.notes,
            },
        )
        return Response(JobCardMaterialLineSerializer(line).data)


class ProductionStageViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = ProductionStageSerializer
    permission_classes = [IsActiveStaff]

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return ProductionStage.objects.none()
        queryset = ProductionStage.objects.select_related(
            "job_card", "job_card__division", "assigned_to"
        ).prefetch_related("updates", "updates__staff")
        if is_founder(profile):
            return queryset
        division_ids = set()
        department_ids = set()
        for code in (
            "production.stage.view", "production.stage.assign", "production.stage.manage"
        ):
            scope = permission_scope_dimensions(profile, code)
            if scope is None:
                return queryset
            division_ids.update(scope["division_ids"])
            department_ids.update(scope["department_ids"])
        return queryset.filter(
            Q(job_card__division_id__in=division_ids)
            | Q(job_card__department_id__in=department_ids)
            | Q(assigned_to=profile)
        ).distinct()

    @action(detail=True, methods=["post"], url_path="assign")
    @transaction.atomic
    def assign(self, request, pk=None):
        stage = self.get_object()
        profile = active_staff_profile(request.user)
        _require_production_permission(
            profile, "production.stage.assign", stage.job_card.division_id,
            stage.job_card.department_id,
        )
        serializer = ProductionStageAssignmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        assignee = get_object_or_404(
            StaffProfile,
            pk=serializer.validated_data["assigned_to"],
            employment_status=StaffProfile.EmploymentStatus.ACTIVE,
        )
        if not staff_has_division_membership(assignee.pk, stage.job_card.division_id):
            raise APIValidationError({"assigned_to": "Assignee must be active and belong to the job card division."})
        if stage.status == ProductionStage.Status.COMPLETED:
            raise APIValidationError({"status": "A completed stage cannot be reassigned."})
        before = {"assigned_to_id": str(stage.assigned_to_id) if stage.assigned_to_id else None,
                  "status": stage.status}
        stage.assigned_to = assignee
        stage.status = ProductionStage.Status.ASSIGNED
        stage.expected_completion = serializer.validated_data.get("expected_completion")
        stage.remarks = serializer.validated_data.get("remarks", stage.remarks)
        stage.save()
        AuditEvent.objects.create(
            actor=profile, entity_type="ProductionStage", entity_id=stage.pk,
            action="assigned",
            before_data=before,
            after_data={"assigned_to_id": str(assignee.pk), "status": stage.status},
        )
        return Response(self.get_serializer(stage).data)

    @action(detail=True, methods=["post"], url_path="progress")
    def progress(self, request, pk=None):
        stage = self.get_object()
        profile = active_staff_profile(request.user)
        if profile is None:
            raise PermissionDenied("An active staff profile is required.")
        is_assignee = stage.assigned_to_id == profile.pk
        can_manage = has_permission(
            profile, "production.stage.manage", division_id=stage.job_card.division_id,
            department_id=stage.job_card.department_id,
        )
        if not is_assignee and not can_manage:
            raise PermissionDenied("Only the assigned employee or an authorized production manager can update this stage.")
        serializer = ProductionProgressSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_status = serializer.validated_data["status"]
        allowed_staff_statuses = {
            ProductionStage.Status.IN_PROGRESS,
            ProductionStage.Status.ON_HOLD,
            ProductionStage.Status.COMPLETED,
            ProductionStage.Status.REWORK,
        }
        if is_assignee and not can_manage and new_status not in allowed_staff_statuses:
            raise APIValidationError({"status": "Assigned staff may report progress, hold, completion or rework only."})
        evidence = None
        evidence_id = serializer.validated_data.get("evidence_file")
        if evidence_id:
            evidence = get_object_or_404(StoredFile, pk=evidence_id)
            if evidence.uploaded_by_id != profile.pk:
                raise APIValidationError({"evidence_file": "Evidence must be uploaded by the reporting staff member."})
        try:
            with transaction.atomic():
                locked = ProductionStage.objects.select_for_update().select_related(
                    "job_card"
                ).get(pk=stage.pk)
                if locked.status == ProductionStage.Status.COMPLETED:
                    raise APIValidationError({"status": "Completed stages cannot be changed."})
                if locked.stage_code == "packing-installation" and new_status == ProductionStage.Status.COMPLETED:
                    latest_qc = QCInspection.objects.filter(job_card=locked.job_card).order_by("-inspection_number").first()
                    if latest_qc is None or latest_qc.status != QCInspection.Status.PASSED:
                        raise APIValidationError({"status": "Packing and delivery cannot be completed until the latest QC inspection has passed."})
                before = {"status": locked.status}
                now = timezone.now()
                if new_status == ProductionStage.Status.IN_PROGRESS and locked.actual_start is None:
                    locked.actual_start = now
                if new_status == ProductionStage.Status.COMPLETED:
                    locked.actual_completion = now
                locked.status = new_status
                locked.save()
                update = ProductionUpdate.objects.create(
                    production_stage=locked,
                    staff=profile,
                    status=new_status,
                    note=serializer.validated_data.get("note", ""),
                    evidence_file=evidence,
                    recorded_at=now,
                )
                AuditEvent.objects.create(
                    actor=profile, entity_type="ProductionStage", entity_id=locked.pk,
                    action="progress_updated", before_data=before,
                    after_data={"status": new_status, "production_update_id": str(update.pk)},
                    reason=serializer.validated_data.get("note", ""),
                )
        except ValidationError as exc:
            raise APIValidationError(getattr(exc, "message_dict", exc.messages))
        return Response(self.get_serializer(locked).data)




class WorkTimeEntryViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = WorkTimeEntrySerializer
    permission_classes = [IsActiveStaff]

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return WorkTimeEntry.objects.none()
        queryset = WorkTimeEntry.objects.select_related(
            "staff", "job_card", "production_stage", "job_card__division"
        )
        if is_founder(profile):
            return queryset
        scope = permission_scope_dimensions(profile, "production.stage.manage")
        if scope is None:
            return queryset
        return queryset.filter(
            Q(staff=profile)
            | Q(job_card__division_id__in=scope["division_ids"])
            | Q(job_card__department_id__in=scope["department_ids"])
        ).distinct()

    @action(detail=False, methods=["post"], url_path="start")
    @transaction.atomic
    def start(self, request):
        profile = active_staff_profile(request.user)
        # Serialize timer creation per employee so concurrent requests cannot
        # create competing open timers before the unique constraint is checked.
        StaffProfile.objects.select_for_update().get(pk=profile.pk)
        serializer = WorkTimeEntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        job = serializer.validated_data["job_card"]
        stage = serializer.validated_data.get("production_stage")
        can_manage = has_permission(
            profile, "production.stage.manage", division_id=job.division_id,
            department_id=job.department_id,
        )
        if stage and stage.job_card_id != job.pk:
            raise APIValidationError({"production_stage": "Stage must belong to the selected job card."})
        if stage:
            assigned = stage.assigned_to_id == profile.pk
        else:
            assigned = ProductionStage.objects.filter(
                job_card=job, assigned_to=profile
            ).exists()
        if not (can_manage or assigned):
            raise PermissionDenied("Only assigned production staff or an authorized manager may start a job timer.")
        if not staff_has_division_membership(profile.pk, job.division_id):
            from .permissions import is_founder
            if not is_founder(profile):
                raise PermissionDenied("You must belong to the job card division.")
        entry = WorkTimeEntry(
            staff=profile, job_card=job, production_stage=stage,
            started_at=timezone.now(),
            work_description=serializer.validated_data.get("work_description", ""),
        )
        try:
            entry.save()
        except ValidationError as exc:
            raise APIValidationError(getattr(exc, "message_dict", exc.messages))
        AuditEvent.objects.create(
            actor=profile, entity_type="WorkTimeEntry", entity_id=entry.pk,
            action="started", after_data={"job_card_id": str(job.pk),
                                          "production_stage_id": str(stage.pk) if stage else None},
        )
        return Response(WorkTimeEntrySerializer(entry).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="stop")
    @transaction.atomic
    def stop(self, request, pk=None):
        entry = self.get_object()
        entry = WorkTimeEntry.objects.select_for_update().select_related(
            "job_card"
        ).get(pk=entry.pk)
        profile = active_staff_profile(request.user)
        can_manage = has_permission(
            profile, "production.stage.manage", division_id=entry.job_card.division_id,
            department_id=entry.job_card.department_id,
        )
        if entry.staff_id != profile.pk and not can_manage:
            raise PermissionDenied("Only the employee who started this timer or an authorized manager may stop it.")
        if entry.ended_at is not None:
            raise APIValidationError({"ended_at": "This work timer has already been stopped."})
        entry.ended_at = timezone.now()
        try:
            entry.save()
        except ValidationError as exc:
            raise APIValidationError(getattr(exc, "message_dict", exc.messages))
        AuditEvent.objects.create(
            actor=profile, entity_type="WorkTimeEntry", entity_id=entry.pk,
            action="stopped", after_data={"ended_at": entry.ended_at.isoformat(),
                                          "duration_seconds": entry.duration_seconds},
        )
        return Response(WorkTimeEntrySerializer(entry).data)


class StaffTaskViewSet(viewsets.ModelViewSet):
    serializer_class = StaffTaskSerializer
    permission_classes = [IsActiveStaff]
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return StaffTask.objects.none()
        queryset = StaffTask.objects.select_related(
            "division", "sales_order", "job_card", "production_stage",
            "assigned_to", "assigned_by",
        ).prefetch_related("updates", "updates__reported_by")
        if is_founder(profile):
            return queryset
        scope = permission_scope_dimensions(profile, "task.manage")
        if scope is None:
            return queryset
        return queryset.filter(
            Q(assigned_to=profile)
            | Q(division_id__in=scope["division_ids"])
            | Q(job_card__department_id__in=scope["department_ids"])
        ).distinct()

    def create(self, request, *args, **kwargs):
        profile = active_staff_profile(request.user)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        division = serializer.validated_data["division"]
        task_job = serializer.validated_data.get("job_card")
        if not has_permission(
            profile, "task.manage", division_id=division.pk,
            department_id=task_job.department_id if task_job else None,
        ):
            raise PermissionDenied("Only a manager with task-management permission may assign tasks.")
        try:
            with transaction.atomic():
                task = serializer.save(assigned_by=profile)
                AuditEvent.objects.create(
                    actor=profile, entity_type="StaffTask", entity_id=task.pk,
                    action="assigned",
                    after_data={
                        "task_number": task.task_number,
                        "division_id": str(task.division_id),
                        "assigned_to_id": str(task.assigned_to_id),
                        "sales_order_id": str(task.sales_order_id) if task.sales_order_id else None,
                        "job_card_id": str(task.job_card_id) if task.job_card_id else None,
                        "deadline": task.deadline.isoformat() if task.deadline else None,
                    },
                )
        except ValidationError as exc:
            raise APIValidationError(getattr(exc, "message_dict", exc.messages))
        return Response(self.get_serializer(task).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        raise APIValidationError({"detail": "Tasks are updated through task assignment and reporting workflows."})

    def partial_update(self, request, *args, **kwargs):
        return self.update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        raise APIValidationError({"detail": "Tasks cannot be silently deleted; retain the task and its audit history."})

    @action(detail=True, methods=["post"], url_path="updates")
    def add_update(self, request, pk=None):
        task = self.get_object()
        profile = active_staff_profile(request.user)
        can_manage = has_permission(
            profile, "task.manage", division_id=task.division_id,
            department_id=task.job_card.department_id if task.job_card_id else None,
        )
        if task.assigned_to_id != profile.pk and not can_manage:
            raise PermissionDenied("Only the assigned employee or an authorized manager may report on this task.")
        serializer = TaskUpdateSubmissionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        evidence = None
        evidence_id = serializer.validated_data.get("evidence_file")
        if evidence_id:
            evidence = get_object_or_404(StoredFile, pk=evidence_id)
            if evidence.uploaded_by_id != profile.pk:
                raise APIValidationError({"evidence_file": "Evidence must be uploaded by the reporting staff member."})
        update_type = serializer.validated_data["update_type"]
        try:
            with transaction.atomic():
                locked = StaffTask.objects.select_for_update().get(pk=task.pk)
                if locked.status == StaffTask.Status.COMPLETED:
                    raise APIValidationError({"status": "Completed tasks cannot receive further updates."})
                before = {"status": locked.status, "completed_at": None}
                now = timezone.now()
                if update_type == TaskUpdate.UpdateType.PROGRESS:
                    locked.status = StaffTask.Status.IN_PROGRESS
                elif update_type == TaskUpdate.UpdateType.COMPLETION:
                    locked.status = StaffTask.Status.COMPLETED
                    locked.completed_at = now
                locked.save(update_fields=["status", "completed_at", "updated_at"])
                update = TaskUpdate.objects.create(
                    staff_task=locked, reported_by=profile,
                    update_type=update_type,
                    note=serializer.validated_data.get("note", ""),
                    evidence_file=evidence, recorded_at=now,
                )
                AuditEvent.objects.create(
                    actor=profile, entity_type="StaffTask", entity_id=locked.pk,
                    action="update_reported", before_data=before,
                    after_data={
                        "status": locked.status,
                        "update_id": str(update.pk),
                        "update_type": update_type,
                        "evidence_file_id": str(evidence.pk) if evidence else None,
                    },
                    reason=serializer.validated_data.get("note", ""),
                )
        except ValidationError as exc:
            raise APIValidationError(getattr(exc, "message_dict", exc.messages))
        return Response(TaskUpdateReadSerializer(update).data, status=status.HTTP_201_CREATED)



class PrivateFileUploadView(APIView):
    permission_classes = [IsActiveStaff]
    parser_classes = [MultiPartParser, FormParser]
    allowed_extensions = {
        ".cdr", ".ai", ".svg", ".pdf", ".dxf", ".png", ".jpg", ".jpeg",
        ".webp", ".gif", ".tif", ".tiff", ".bmp", ".doc", ".docx",
        ".xls", ".xlsx", ".ppt", ".pptx", ".txt",
    }

    @staticmethod
    def _validate_file_content(uploaded, extension):
        """Reject empty files and mismatched signatures for formats with stable magic bytes.

        Native design formats (CDR/AI/DXF) have multiple legitimate encodings, so
        they are retained as opaque attachments rather than guessed from MIME labels.
        """
        header = uploaded.read(8192)
        uploaded.seek(0)
        if not header:
            raise APIValidationError({"file": "The selected file is empty."})

        signatures = {
            ".pdf": lambda data: data.startswith(b"%PDF-"),
            ".png": lambda data: data.startswith(b"\x89PNG\r\n\x1a\n"),
            ".jpg": lambda data: data.startswith(b"\xff\xd8\xff"),
            ".jpeg": lambda data: data.startswith(b"\xff\xd8\xff"),
            ".gif": lambda data: data.startswith((b"GIF87a", b"GIF89a")),
            ".tif": lambda data: data.startswith((b"II*\x00", b"MM\x00*")),
            ".tiff": lambda data: data.startswith((b"II*\x00", b"MM\x00*")),
            ".bmp": lambda data: data.startswith(b"BM"),
            ".webp": lambda data: len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP",
        }
        checker = signatures.get(extension)
        if checker and not checker(header):
            raise APIValidationError({"file": "The file content does not match its selected file type."})
        if extension == ".txt":
            try:
                uploaded.read().decode("utf-8")
            except UnicodeDecodeError:
                raise APIValidationError({"file": "Text attachments must use UTF-8 encoding."})
            finally:
                uploaded.seek(0)

    @transaction.atomic
    def post(self, request):
        profile = active_staff_profile(request.user)
        uploaded = request.FILES.get("file")
        context_type = str(request.data.get("context_type", "")).strip()
        context_id = request.data.get("context_id")
        if uploaded is None or not uploaded.name:
            raise APIValidationError({"file": "Select a file to upload."})
        extension = Path(uploaded.name).suffix.lower()
        if extension not in self.allowed_extensions:
            raise APIValidationError({"file": "This file type is not supported for SADACO attachments."})
        self._validate_file_content(uploaded, extension)
        if not context_id or context_type not in {"task", "production_stage", "design_revision", "division_logo", "quotation_item_image", "site_visit"}:
            raise APIValidationError({"context": "Select a valid attachment destination."})
        if context_type in {"division_logo", "quotation_item_image"} and extension not in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".tif", ".tiff", ".bmp"}:
            raise APIValidationError({"file": "Only supported image formats can be used for logos and quotation product images."})

        division_id = None
        design_revision = None
        division = None
        quotation_item = None
        if context_type == "task":
            task = get_object_or_404(StaffTask.objects.select_related("division"), pk=context_id)
            division_id = task.division_id
            if task.assigned_to_id != profile.pk and not has_permission(
                profile, "task.manage", division_id=division_id,
                department_id=task.job_card.department_id if task.job_card_id else None,
            ):
                raise PermissionDenied("Only the assigned employee or an authorized task manager may upload task evidence.")
        elif context_type == "production_stage":
            stage = get_object_or_404(
                ProductionStage.objects.select_related("job_card"), pk=context_id
            )
            division_id = stage.job_card.division_id
            if stage.assigned_to_id != profile.pk and not has_permission(
                profile, "production.stage.manage", division_id=division_id,
                department_id=stage.job_card.department_id,
            ):
                raise PermissionDenied("Only the assigned employee or an authorized production manager may upload stage evidence.")
        elif context_type == "design_revision":
            # Approval locks this same revision row. Taking the row lock
            # here serializes attachment creation against approval so a file
            # cannot slip in after the revision has been approved.
            design_revision = get_object_or_404(
                DesignRevision.objects.select_for_update().select_related("design_record__sales_order"),
                pk=context_id,
            )
            division_id = design_revision.design_record.sales_order.division_id
            if design_revision.locked_at is not None:
                raise APIValidationError({"design_revision": "Files cannot be added to an approved, locked design revision."})
            if design_revision.design_record.assigned_to_id != profile.pk and not has_permission(
                profile, "design.manage", division_id=division_id
            ):
                raise PermissionDenied("Only the assigned designer or an authorized design manager may upload revision files.")
        elif context_type == "division_logo":
            division = get_object_or_404(Division, pk=context_id)
            division_id = division.pk
            if not is_founder(profile):
                raise PermissionDenied("Only a Founder may upload division branding.")
        elif context_type == "site_visit":
            site_visit = get_object_or_404(SiteVisit.objects.select_related("division"), pk=context_id)
            division_id = site_visit.division_id
            if site_visit.status != SiteVisit.Status.SCHEDULED:
                raise APIValidationError({"site_visit": "Evidence can only be uploaded for a scheduled site visit."})
            if not has_permission(profile, "interior.sitevisit.record", division_id=division_id):
                raise PermissionDenied("Site visit recording permission is required to upload evidence.")
        else:
            quotation_item = get_object_or_404(QuotationItem.objects.select_related("quotation"), pk=context_id)
            division_id = quotation_item.quotation.division_id
            if not has_permission(profile, "quotation.manage", division_id=division_id):
                raise PermissionDenied("Quotation management permission is required to upload product images.")

        safe_name = get_valid_filename(Path(uploaded.name).name)[:240] or "attachment"
        digest = hashlib.sha256()
        for chunk in uploaded.chunks():
            digest.update(chunk)
        uploaded.seek(0)
        key = f"private_uploads/{division_id}/{uuid.uuid4().hex}{extension}"
        saved_key = default_storage.save(key, uploaded)
        try:
            stored = StoredFile.objects.create(
                storage_key=saved_key,
                original_name=safe_name,
                mime_type=mimetypes.guess_type(safe_name)[0] or "application/octet-stream",
                byte_size=uploaded.size,
                checksum_sha256=digest.hexdigest(),
                uploaded_by=profile,
                is_private=True,
            )
            if design_revision is not None:
                DesignRevisionFile.objects.create(
                    design_revision=design_revision, stored_file=stored
                )
            elif division is not None:
                division.logo_file = stored
                division.save(update_fields=["logo_file", "updated_at"])
            elif quotation_item is not None:
                quotation_item.image_file = stored
                quotation_item.save(update_fields=["image_file"])
            AuditEvent.objects.create(
                actor=profile, entity_type="StoredFile", entity_id=stored.pk,
                action="uploaded",
                after_data={"original_name": stored.original_name, "byte_size": stored.byte_size,
                            "context_type": context_type, "context_id": str(context_id)},
            )
        except Exception:
            default_storage.delete(saved_key)
            raise
        return Response({
            "id": str(stored.pk), "original_name": stored.original_name,
            "mime_type": stored.mime_type, "byte_size": stored.byte_size,
            "checksum_sha256": stored.checksum_sha256,
        }, status=status.HTTP_201_CREATED)


class PrivateFileDownloadView(APIView):
    permission_classes = [IsActiveStaff]

    def get(self, request, file_id):
        profile = active_staff_profile(request.user)
        stored = get_object_or_404(StoredFile, pk=file_id, is_private=True)
        allowed = stored.uploaded_by_id == profile.pk or is_founder(profile)
        if not allowed:
            task_updates = TaskUpdate.objects.filter(evidence_file=stored).select_related("staff_task")
            for update in task_updates:
                if update.staff_task.assigned_to_id == profile.pk or has_permission(
                    profile, "task.manage", division_id=update.staff_task.division_id,
                    department_id=update.staff_task.job_card.department_id if update.staff_task.job_card_id else None,
                ):
                    allowed = True
                    break
        if not allowed:
            production_updates = ProductionUpdate.objects.filter(
                evidence_file=stored
            ).select_related("production_stage__job_card")
            for update in production_updates:
                division_id = update.production_stage.job_card.division_id
                if update.staff_id == profile.pk or has_permission(
                    profile, "production.stage.manage", division_id=division_id,
                    department_id=update.production_stage.job_card.department_id,
                ):
                    allowed = True
                    break
        if not allowed:
            design_files = DesignRevisionFile.objects.filter(
                stored_file=stored
            ).select_related("design_revision__design_record__sales_order")
            for link in design_files:
                revision = link.design_revision
                division_id = revision.design_record.sales_order.division_id
                if revision.design_record.assigned_to_id == profile.pk or has_permission(
                    profile, "design.manage", division_id=division_id
                ):
                    allowed = True
                    break
        if not allowed:
            # Quotation assets are shared with staff who can access the
            # quotation in the same division; uploader-only access breaks
            # normal quotation review for other authorized staff.
            logo_divisions = Division.objects.filter(logo_file=stored)
            for division in logo_divisions:
                if has_permission(profile, "quotation.view", division_id=division.pk) or has_permission(
                    profile, "quotation.manage", division_id=division.pk
                ):
                    allowed = True
                    break
        if not allowed:
            quotation_items = QuotationItem.objects.filter(
                image_file=stored
            ).select_related("quotation")
            for item in quotation_items:
                division_id = item.quotation.division_id
                if has_permission(profile, "quotation.view", division_id=division_id) or has_permission(
                    profile, "quotation.manage", division_id=division_id
                ):
                    allowed = True
                    break
        if not allowed:
            # Site-visit evidence is shared with authorized reviewers in the
            # visit's division, rather than being restricted to its uploader.
            site_visits = SiteVisit.objects.filter(evidence_files=stored).only("division_id")
            for visit in site_visits:
                if has_permission(profile, "interior.sitevisit.view", division_id=visit.division_id):
                    allowed = True
                    break
        if not allowed:
            raise PermissionDenied("You do not have access to this private file.")
        try:
            handle = default_storage.open(stored.storage_key, "rb")
        except Exception as exc:
            raise Http404("Stored file is unavailable.") from exc
        response = FileResponse(handle, as_attachment=True, filename=stored.original_name)
        response["Content-Type"] = stored.mime_type
        response["X-Content-Type-Options"] = "nosniff"
        return response
