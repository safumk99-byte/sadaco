from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .machine_schedule_models import MachineAsset, MachineSchedule, MachineMaintenanceRecord
from .models import AuditEvent, StaffProfile, StoredFile, staff_has_division_access
from .permissions import IsActiveStaff, active_staff_profile, permission_scope_division_wide_ids


def _scope(qs, profile):
    ids = permission_scope_division_wide_ids(profile, "production.machine.record")
    return qs if ids is None else qs.filter(machine__division_id__in=ids) if ids else qs.none()


def _raise(exc):
    detail = getattr(exc, "message_dict", None) or getattr(exc, "messages", [str(exc)])
    raise ValidationError(detail)


class MaintenanceCreateSerializer(serializers.Serializer):
    machine = serializers.UUIDField()
    maintenance_type = serializers.ChoiceField(choices=MachineMaintenanceRecord.MaintenanceType.choices)
    description = serializers.CharField()
    scheduled_at = serializers.DateTimeField()
    notes = serializers.CharField(required=False, allow_blank=True)


class MaintenanceTransitionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["start", "complete", "cancel"])
    cost = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=0, required=False, default=Decimal("0"))
    downtime_minutes = serializers.IntegerField(min_value=0, required=False, default=0)
    performed_by = serializers.UUIDField(required=False, allow_null=True)
    evidence = serializers.UUIDField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True)


class MaintenanceReadSerializer(serializers.ModelSerializer):
    machine_name = serializers.CharField(source="machine.name", read_only=True)
    machine_code = serializers.CharField(source="machine.asset_code", read_only=True)
    performer_name = serializers.CharField(source="performed_by.display_name", read_only=True, allow_null=True)
    evidence_name = serializers.CharField(source="evidence.original_name", read_only=True, allow_null=True)

    class Meta:
        model = MachineMaintenanceRecord
        fields = ["id", "machine", "machine_name", "machine_code", "maintenance_type", "description",
                  "status", "scheduled_at", "started_at", "completed_at", "performed_by",
                  "performer_name", "cost", "downtime_minutes", "notes", "evidence",
                  "evidence_name", "created_by", "created_at", "updated_at"]
        read_only_fields = fields


class MachineMaintenanceView(APIView):
    permission_classes = [IsActiveStaff]

    def get_queryset(self, profile):
        return _scope(MachineMaintenanceRecord.objects.select_related("machine", "performed_by", "evidence", "created_by"), profile)

    def get(self, request):
        profile = active_staff_profile(request.user)
        qs = self.get_queryset(profile)
        machine = request.query_params.get("machine")
        state = request.query_params.get("status")
        if machine:
            qs = qs.filter(machine_id=machine)
        if state:
            qs = qs.filter(status=state)
        return Response(MaintenanceReadSerializer(qs[:500], many=True).data)

    def post(self, request):
        profile = active_staff_profile(request.user)
        serializer = MaintenanceCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        machine = MachineAsset.objects.filter(pk=data["machine"], is_active=True).first()
        allowed_divisions = permission_scope_division_wide_ids(profile, "production.machine.record")
        if machine is None or (allowed_divisions is not None and machine.division_id not in allowed_divisions):
            raise NotFound("Machine not found.")
        if machine.status == MachineAsset.Status.OUT_OF_SERVICE:
            raise ValidationError({"machine": "Out-of-service machines cannot be scheduled for maintenance."})
        record = MachineMaintenanceRecord.objects.create(
            machine=machine, maintenance_type=data["maintenance_type"], description=data["description"],
            scheduled_at=data["scheduled_at"], notes=data.get("notes", ""), created_by=profile,
        )
        AuditEvent.objects.create(actor=profile, entity_type="MachineMaintenanceRecord", entity_id=record.pk,
            action="scheduled", after_data={"machine_id": str(machine.pk), "maintenance_type": record.maintenance_type,
            "scheduled_at": record.scheduled_at.isoformat()})
        return Response(MaintenanceReadSerializer(record).data, status=status.HTTP_201_CREATED)


class MachineMaintenanceTransitionView(APIView):
    permission_classes = [IsActiveStaff]

    @transaction.atomic
    def post(self, request, record_id):
        profile = active_staff_profile(request.user)
        record = MachineMaintenanceRecord.objects.select_for_update().select_related("machine").filter(pk=record_id).first()
        if record is None:
            raise NotFound("Maintenance record not found.")
        scoped = permission_scope_division_wide_ids(profile, "production.machine.record")
        if scoped is not None and record.machine.division_id not in scoped:
            raise NotFound("Maintenance record not found.")
        serializer = MaintenanceTransitionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        machine = MachineAsset.objects.select_for_update().get(pk=record.machine_id)
        before = {"status": record.status, "machine_status": machine.status}
        now = timezone.now()
        if data["action"] == "start":
            if record.status != MachineMaintenanceRecord.Status.SCHEDULED:
                raise ValidationError({"status": "Only scheduled maintenance can be started."})
            if machine.status != MachineAsset.Status.ACTIVE:
                raise ValidationError({"machine": "Machine is not available to start maintenance."})
            if machine.schedules.filter(status__in=[MachineSchedule.Status.SCHEDULED, MachineSchedule.Status.IN_PROGRESS, MachineSchedule.Status.ON_HOLD]).exists():
                raise ValidationError({"machine": "Resolve active machine schedules before starting maintenance."})
            if machine.maintenance_records.filter(status=MachineMaintenanceRecord.Status.IN_PROGRESS).exclude(pk=record.pk).exists():
                raise ValidationError({"machine": "Another maintenance activity is already in progress."})
            record.status = MachineMaintenanceRecord.Status.IN_PROGRESS
            record.started_at = now
            machine.status = MachineAsset.Status.MAINTENANCE
            machine.save(update_fields=["status", "updated_at"])
        elif data["action"] == "complete":
            if record.status != MachineMaintenanceRecord.Status.IN_PROGRESS:
                raise ValidationError({"status": "Only in-progress maintenance can be completed."})
            performer = StaffProfile.objects.filter(pk=data.get("performed_by"), employment_status="active").first() if data.get("performed_by") else profile
            if not performer or not staff_has_division_access(performer.pk, machine.division_id):
                raise ValidationError({"performed_by": "Select an active performer with access to this division."})
            evidence = StoredFile.objects.filter(pk=data.get("evidence")).first() if data.get("evidence") else None
            if data.get("evidence") and (not evidence or not staff_has_division_access(evidence.uploaded_by_id, machine.division_id)):
                raise ValidationError({"evidence": "Evidence must be uploaded by staff with access to this division."})
            record.status = MachineMaintenanceRecord.Status.COMPLETED
            record.completed_at = now
            record.performed_by = performer
            record.cost = data.get("cost", Decimal("0"))
            record.downtime_minutes = data.get("downtime_minutes", 0)
            record.evidence = evidence
            record.notes = data.get("notes", record.notes)
            machine.status = MachineAsset.Status.ACTIVE
            machine.save(update_fields=["status", "updated_at"])
        elif data["action"] == "cancel":
            if record.status != MachineMaintenanceRecord.Status.SCHEDULED:
                raise ValidationError({"status": "Only scheduled maintenance can be cancelled."})
            record.status = MachineMaintenanceRecord.Status.CANCELLED
        record.save()
        AuditEvent.objects.create(actor=profile, entity_type="MachineMaintenanceRecord", entity_id=record.pk,
            action=data["action"], before_data=before, after_data={"status": record.status,
            "machine_status": machine.status, "cost": str(record.cost), "downtime_minutes": record.downtime_minutes})
        return Response(MaintenanceReadSerializer(record).data)


class MachineKPIView(APIView):
    permission_classes = [IsActiveStaff]

    def get(self, request):
        profile = active_staff_profile(request.user)
        machines = MachineAsset.objects.all()
        ids = permission_scope_division_wide_ids(profile, "production.machine.record")
        if ids is not None:
            machines = machines.filter(division_id__in=ids) if ids else machines.none()
        start_raw, end_raw = request.query_params.get("from"), request.query_params.get("to")
        try:
            start = date.fromisoformat(start_raw) if start_raw else None
            end = date.fromisoformat(end_raw) if end_raw else None
        except ValueError:
            raise ValidationError({"date": "Use ISO dates in YYYY-MM-DD format."})
        if start and end and end < start:
            raise ValidationError({"to": "End date must not be earlier than start date."})
        schedules = MachineSchedule.objects.filter(machine__in=machines, status=MachineSchedule.Status.COMPLETED)
        maintenance = MachineMaintenanceRecord.objects.filter(machine__in=machines, status=MachineMaintenanceRecord.Status.COMPLETED)
        if start:
            schedules = schedules.filter(actual_end__date__gte=start)
            maintenance = maintenance.filter(completed_at__date__gte=start)
        if end:
            schedules = schedules.filter(actual_end__date__lte=end)
            maintenance = maintenance.filter(completed_at__date__lte=end)
        rows = []
        total_runtime = 0
        total_downtime = 0
        total_jobs = 0
        total_maintenance_cost = Decimal("0")
        total_maintenance_downtime = 0
        waste_by_unit = {}
        for machine in machines:
            ms = list(schedules.filter(machine=machine).only("actual_start", "actual_end", "downtime_minutes", "waste_quantity", "waste_unit"))
            maint = list(maintenance.filter(machine=machine).only("cost", "downtime_minutes"))
            runtime = sum(max(0, (x.actual_end - x.actual_start).total_seconds()) for x in ms if x.actual_start and x.actual_end)
            downtime = sum(x.downtime_minutes for x in ms)
            waste = {}
            for x in ms:
                if x.waste_quantity is not None:
                    waste[x.waste_unit] = str(Decimal(str(waste.get(x.waste_unit, "0"))) + x.waste_quantity)
            cost = sum((x.cost for x in maint), Decimal("0"))
            maint_down = sum(x.downtime_minutes for x in maint)
            total_runtime += runtime
            total_downtime += downtime
            total_jobs += len(ms)
            total_maintenance_cost += cost
            total_maintenance_downtime += maint_down
            for unit, quantity in waste.items():
                waste_by_unit[unit] = str(Decimal(waste_by_unit.get(unit, "0")) + Decimal(quantity))
            rows.append({"machine_id": str(machine.pk), "machine_name": machine.name, "asset_code": machine.asset_code,
                "status": machine.status, "completed_jobs": len(ms), "schedule_runtime_hours": round(runtime / 3600, 2),
                "production_downtime_minutes": downtime, "waste_by_unit": waste,
                "maintenance_count": len(maint), "maintenance_cost": str(cost), "maintenance_downtime_minutes": maint_down})
        return Response({"period": {"from": start.isoformat() if start else None, "to": end.isoformat() if end else None},
            "definitions": {"schedule_runtime_hours": "Elapsed time from actual_start to actual_end; on-hold intervals are not separately subtracted.",
                "production_downtime_minutes": "Downtime minutes recorded on completed machine schedules.",
                "waste_by_unit": "Waste quantities are grouped by unit and are never added across unlike units."},
            "totals": {"completed_jobs": total_jobs, "schedule_runtime_hours": round(total_runtime / 3600, 2),
                "production_downtime_minutes": total_downtime, "waste_by_unit": waste_by_unit,
                "maintenance_cost": str(total_maintenance_cost), "maintenance_downtime_minutes": total_maintenance_downtime},
            "machines": rows})
