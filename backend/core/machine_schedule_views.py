from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from .machine_schedule_models import MachineAsset, MachineSchedule
from .machine_schedule_serializers import (
    MachineAssetSerializer, MachineScheduleActionSerializer,
    MachineScheduleCreateSerializer, MachineScheduleReadSerializer,
)
from .machine_schedule_services import (
    create_machine_asset, create_machine_schedule, transition_machine_schedule,
)
from .permissions import IsActiveStaff, active_staff_profile, is_founder, permission_scope_division_wide_ids, permission_scope_dimensions


def _scope(queryset, profile):
    # Registered machines are division-level assets; department-only grants
    # must not expose the division's full machine inventory.
    division_ids = permission_scope_division_wide_ids(profile, "production.machine.record")
    if division_ids is None:
        return queryset
    if not division_ids:
        return queryset.none()
    return queryset.filter(division_id__in=division_ids)


def _raise_validation(exc):
    detail = getattr(exc, "message_dict", None)
    if detail is None:
        detail = getattr(exc, "messages", [str(exc)])
    raise ValidationError(detail)


class MachineAssetViewSet(viewsets.ModelViewSet):
    permission_classes = [IsActiveStaff]
    serializer_class = MachineAssetSerializer
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return MachineAsset.objects.none()
        return _scope(MachineAsset.objects.select_related("division"), profile)

    def create(self, request, *args, **kwargs):
        profile = active_staff_profile(request.user)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            asset = create_machine_asset(
                division_id=data["division"].pk, asset_code=data["asset_code"],
                name=data["name"], machine_type=data["machine_type"],
                location=data.get("location", ""), notes=data.get("notes", ""), actor=profile,
            )
        except DjangoValidationError as exc:
            _raise_validation(exc)
        return Response(self.get_serializer(asset).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="set-status")
    @transaction.atomic
    def set_status(self, request, pk=None):
        profile = active_staff_profile(request.user)
        if not is_founder(profile):
            raise PermissionDenied("Only the Founder can change machine availability.")
        asset = MachineAsset.objects.select_for_update().filter(pk=pk).first()
        if asset is None:
            from rest_framework.exceptions import NotFound
            raise NotFound("Machine asset not found.")
        scoped_asset = self.get_queryset().filter(pk=asset.pk).exists()
        if not scoped_asset:
            from rest_framework.exceptions import NotFound
            raise NotFound("Machine asset not found.")
        new_status = request.data.get("status")
        if new_status not in MachineAsset.Status.values:
            raise ValidationError({"status": "Select a valid machine status."})
        if new_status != MachineAsset.Status.ACTIVE and asset.schedules.filter(
            status__in=[MachineSchedule.Status.SCHEDULED, MachineSchedule.Status.IN_PROGRESS, MachineSchedule.Status.ON_HOLD]
        ).exists():
            raise ValidationError({"status": "Machine has active schedules; resolve them before changing availability."})
        if asset.maintenance_records.filter(status="in_progress").exists():
            raise ValidationError({"status": "Machine has maintenance in progress; complete or resolve maintenance before changing availability."})
        before = asset.status
        asset.status = new_status
        asset.save()
        from .models import AuditEvent
        AuditEvent.objects.create(actor=profile, entity_type="MachineAsset", entity_id=asset.pk,
            action="status_changed", before_data={"status": before},
            after_data={"status": asset.status})
        return Response(self.get_serializer(asset).data)


class MachineScheduleViewSet(viewsets.ModelViewSet):
    http_method_names = ["get", "post", "head", "options"]
    permission_classes = [IsActiveStaff]
    serializer_class = MachineScheduleReadSerializer

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return MachineSchedule.objects.none()
        qs = MachineSchedule.objects.select_related(
            "machine", "job_card", "production_stage", "approved_design_revision",
            "cutting_file", "assigned_to", "completion_evidence",
        )
        scope = permission_scope_dimensions(profile, "production.machine.record")
        if scope is not None:
            division_ids = scope["division_ids"]
            department_ids = scope["department_ids"]
            qs = qs.filter(
                Q(machine__division_id__in=division_ids)
                | Q(job_card__department_id__in=department_ids)
            ) if division_ids or department_ids else qs.none()
        machine_id = self.request.query_params.get("machine")
        job_id = self.request.query_params.get("job_card")
        schedule_status = self.request.query_params.get("status")
        if machine_id:
            qs = qs.filter(machine_id=machine_id)
        if job_id:
            qs = qs.filter(job_card_id=job_id)
        if schedule_status:
            qs = qs.filter(status=schedule_status)
        return qs

    def create(self, request, *args, **kwargs):
        profile = active_staff_profile(request.user)
        serializer = MachineScheduleCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            schedule = create_machine_schedule(
                machine_id=data["machine"], job_card_id=data["job_card"],
                production_stage_id=data["production_stage"], cutting_file_id=data["cutting_file"],
                assigned_to_id=data["assigned_to"], scheduled_start=data["scheduled_start"],
                scheduled_end=data["scheduled_end"], notes=data.get("notes", ""), actor=profile,
            )
        except DjangoValidationError as exc:
            _raise_validation(exc)
        return Response(self.get_serializer(schedule).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="transition")
    def transition(self, request, pk=None):
        profile = active_staff_profile(request.user)
        serializer = MachineScheduleActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            schedule = transition_machine_schedule(
                schedule_id=pk, action=data["action"], actor=profile,
                downtime_minutes=data.get("downtime_minutes", 0),
                downtime_reason=data.get("downtime_reason", ""),
                waste_quantity=data.get("waste_quantity"),
                waste_unit=data.get("waste_unit", ""), waste_reason=data.get("waste_reason", ""),
                completion_evidence_id=data.get("completion_evidence"),
                notes=data.get("notes", ""),
            )
        except DjangoValidationError as exc:
            _raise_validation(exc)
        return Response(self.get_serializer(schedule).data)
