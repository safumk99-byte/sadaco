from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError as APIValidationError
from rest_framework.response import Response
from rest_framework.permissions import BasePermission

from .models import (
    AuditEvent, JobCard, ProductionStage, ProductionUpdate, StaffProfile, StoredFile,
    staff_has_division_membership,
)
from .permissions import active_staff_profile, has_permission, is_founder
from .production_serializers import (
    JobCardCreateSerializer, JobCardSerializer, ProductionProgressSerializer,
    ProductionStageAssignmentSerializer, ProductionStageSerializer,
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


def _require_production_permission(profile, code, division_id):
    if not has_permission(profile, code, division_id=division_id):
        raise PermissionDenied("Your active role does not grant this production action.")


class JobCardViewSet(viewsets.ModelViewSet):
    permission_classes = [BasePermission]

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return JobCard.objects.none()
        if is_founder(profile):
            return JobCard.objects.select_related(
                "sales_order", "approved_design_revision", "division"
            ).prefetch_related("stages")
        manager_divisions = set()
        from .permissions import permission_scope_division_ids
        scoped = permission_scope_division_ids(profile, "production.jobcard.view")
        if scoped is None:
            manager_divisions = set(JobCard.objects.values_list("division_id", flat=True))
        else:
            manager_divisions = set(scoped)
        assigned_ids = ProductionStage.objects.filter(
            assigned_to=profile
        ).values_list("job_card_id", flat=True)
        return JobCard.objects.filter(
            Q(division_id__in=manager_divisions) | Q(pk__in=assigned_ids)
        ).select_related(
            "sales_order", "approved_design_revision", "division"
        ).prefetch_related("stages").distinct()

    def get_serializer_class(self):
        if self.action == "create":
            return JobCardCreateSerializer
        return JobCardSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = active_staff_profile(request.user)
        division = serializer.validated_data["division"]
        _require_production_permission(profile, "production.jobcard.create", division.pk)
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


class ProductionStageViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = ProductionStageSerializer
    permission_classes = [BasePermission]

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return ProductionStage.objects.none()
        queryset = ProductionStage.objects.select_related(
            "job_card", "job_card__division", "assigned_to"
        ).prefetch_related("updates", "updates__staff")
        if is_founder(profile):
            return queryset
        from .permissions import permission_scope_division_ids
        division_ids = set()
        for code in (
            "production.stage.view", "production.stage.assign", "production.stage.manage"
        ):
            scoped = permission_scope_division_ids(profile, code)
            if scoped is None:
                return queryset
            division_ids.update(scoped)
        return queryset.filter(
            Q(job_card__division_id__in=division_ids) | Q(assigned_to=profile)
        ).distinct()

    @action(detail=True, methods=["post"], url_path="assign")
    def assign(self, request, pk=None):
        stage = self.get_object()
        profile = active_staff_profile(request.user)
        _require_production_permission(profile, "production.stage.assign", stage.job_card.division_id)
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
            profile, "production.stage.manage", division_id=stage.job_card.division_id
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
