from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from .models import (
    Division, JobCard, ProductionStage, StaffProfile, StoredFile, UUIDModel,
    TimeStampedModel, staff_has_division_access,
)


class MachineAsset(UUIDModel, TimeStampedModel):
    class MachineType(models.TextChoices):
        LASER = "laser", "Laser"
        CNC = "cnc", "CNC"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        MAINTENANCE = "maintenance", "Under maintenance"
        OUT_OF_SERVICE = "out_of_service", "Out of service"

    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="machine_assets")
    asset_code = models.CharField(max_length=60)
    name = models.CharField(max_length=160)
    machine_type = models.CharField(max_length=16, choices=MachineType.choices)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.ACTIVE)
    location = models.CharField(max_length=180, blank=True)
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["division__name", "name"]
        constraints = [
            models.UniqueConstraint(fields=["division", "asset_code"], name="uq_machine_asset_div_code"),
        ]

    def clean(self):
        if self.asset_code:
            self.asset_code = self.asset_code.strip().upper()
        if self.name:
            self.name = self.name.strip()
        if not self.asset_code or not self.name:
            raise ValidationError("Machine code and name are required.")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.asset_code} — {self.name}"


class MachineSchedule(UUIDModel, TimeStampedModel):
    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        IN_PROGRESS = "in_progress", "In progress"
        ON_HOLD = "on_hold", "On hold"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    machine = models.ForeignKey(MachineAsset, on_delete=models.PROTECT, related_name="schedules")
    job_card = models.ForeignKey(JobCard, on_delete=models.PROTECT, related_name="machine_schedules")
    production_stage = models.ForeignKey(ProductionStage, on_delete=models.PROTECT, related_name="machine_schedules")
    approved_design_revision = models.ForeignKey("core.DesignRevision", on_delete=models.PROTECT, related_name="machine_schedules")
    cutting_file = models.ForeignKey(StoredFile, on_delete=models.PROTECT, related_name="machine_schedules")
    assigned_to = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="machine_schedules")
    scheduled_start = models.DateTimeField()
    scheduled_end = models.DateTimeField()
    actual_start = models.DateTimeField(null=True, blank=True)
    actual_end = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SCHEDULED)
    downtime_minutes = models.PositiveIntegerField(default=0)
    downtime_reason = models.TextField(blank=True)
    waste_quantity = models.DecimalField(max_digits=14, decimal_places=3, null=True, blank=True)
    waste_unit = models.CharField(max_length=30, blank=True)
    waste_reason = models.TextField(blank=True)
    completion_evidence = models.ForeignKey(StoredFile, on_delete=models.PROTECT, null=True, blank=True, related_name="machine_schedule_completions")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["scheduled_start", "machine__name"]
        constraints = [
            models.CheckConstraint(condition=Q(scheduled_end__gt=models.F("scheduled_start")), name="ck_machine_sched_positive_window"),
        ]
        indexes = [
            models.Index(fields=["machine", "status", "scheduled_start"], name="ix_machine_sched_asset"),
            models.Index(fields=["job_card", "status"], name="ix_machine_sched_job"),
        ]

    def clean(self):
        errors = {}
        if self.machine_id and self.job_card_id and self.machine.division_id != self.job_card.division_id:
            errors["machine"] = "Machine and job card must belong to the same division."
        if self.production_stage_id and self.job_card_id and self.production_stage.job_card_id != self.job_card_id:
            errors["production_stage"] = "Production stage must belong to the selected job."
        if self.production_stage_id and self.machine_id:
            required_type = {
                "acrylic-laser-cutting": MachineAsset.MachineType.LASER,
                "wood-cnc-cutting": MachineAsset.MachineType.CNC,
            }.get(self.production_stage.stage_code)
            if required_type and self.machine.machine_type != required_type:
                errors["machine"] = "Machine type must match the selected production stage."
            elif required_type is None:
                errors["production_stage"] = "Machine schedules are only valid for Laser or CNC cutting stages."
        if self.approved_design_revision_id and self.job_card_id:
            if self.approved_design_revision_id != self.job_card.approved_design_revision_id:
                errors["approved_design_revision"] = "Schedule must use the job card's approved design revision."
            elif self.approved_design_revision.status != "approved" or not self.approved_design_revision.locked_at:
                errors["approved_design_revision"] = "Only a locked, approved design revision can be scheduled."
        if self.cutting_file_id and self.approved_design_revision_id:
            if not self.approved_design_revision.files.filter(pk=self.cutting_file_id).exists():
                errors["cutting_file"] = "Cutting file must be attached to the approved design revision."
        if self.assigned_to_id and self.job_card_id and not staff_has_division_access(
            self.assigned_to_id, self.job_card.division_id
        ):
            errors["assigned_to"] = "Machine operator must belong to the job division or be a global Founder."
        if self.completion_evidence_id and self.machine_id:
            if not staff_has_division_access(
                self.completion_evidence.uploaded_by_id, self.machine.division_id
            ):
                errors["completion_evidence"] = "Completion evidence must be uploaded by staff with access to the machine division."
        if self.status == self.Status.COMPLETED and self.actual_end is None:
            errors["actual_end"] = "A completed machine job must have an actual end time."
        if self.status != self.Status.COMPLETED and any([
            self.downtime_minutes, self.downtime_reason.strip(),
            self.waste_quantity is not None, self.waste_unit.strip(), self.waste_reason.strip(),
            self.completion_evidence_id,
        ]):
            errors["status"] = "Completion metrics and evidence can only be recorded when the machine job is completed."
        if self.scheduled_start and self.scheduled_end and self.scheduled_end <= self.scheduled_start:
            errors["scheduled_end"] = "Scheduled end must be later than scheduled start."
        if self.actual_start and self.actual_end and self.actual_end <= self.actual_start:
            errors["actual_end"] = "Actual end must be later than actual start."
        if self.downtime_minutes and not self.downtime_reason.strip():
            errors["downtime_reason"] = "A reason is required when downtime is recorded."
        if self.waste_quantity is not None:
            if self.waste_quantity < 0:
                errors["waste_quantity"] = "Waste quantity cannot be negative."
            if self.waste_quantity > 0 and (not self.waste_unit.strip() or not self.waste_reason.strip()):
                errors["waste_reason"] = "Waste unit and reason are required when waste is recorded."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


class MachineMaintenanceRecord(UUIDModel, TimeStampedModel):
    class MaintenanceType(models.TextChoices):
        PREVENTIVE = "preventive", "Preventive"
        CORRECTIVE = "corrective", "Corrective"

    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    machine = models.ForeignKey(MachineAsset, on_delete=models.PROTECT, related_name="maintenance_records")
    maintenance_type = models.CharField(max_length=16, choices=MaintenanceType.choices)
    description = models.TextField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.SCHEDULED)
    scheduled_at = models.DateTimeField()
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    performed_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, null=True, blank=True, related_name="machine_maintenance_performed")
    created_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="machine_maintenance_created")
    cost = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    downtime_minutes = models.PositiveIntegerField(default=0)
    notes = models.TextField(blank=True)
    evidence = models.ForeignKey(StoredFile, on_delete=models.PROTECT, null=True, blank=True, related_name="machine_maintenance_evidence")

    class Meta:
        ordering = ["-scheduled_at"]
        indexes = [
            models.Index(fields=["machine", "status", "scheduled_at"], name="ix_machine_maint_asset"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(cost__gte=0), name="ck_machine_maint_cost_nonnegative"),
        ]

    def clean(self):
        errors = {}
        if not self.description.strip():
            errors["description"] = "Maintenance description is required."
        if self.cost is None or self.cost < 0:
            errors["cost"] = "Maintenance cost cannot be negative."
        if self.machine_id and self.performed_by_id and not staff_has_division_access(self.performed_by_id, self.machine.division_id):
            errors["performed_by"] = "Maintenance performer must have access to the machine division."
        if self.machine_id and self.created_by_id and not staff_has_division_access(self.created_by_id, self.machine.division_id):
            errors["created_by"] = "Maintenance author must have access to the machine division."
        if self.evidence_id and self.machine_id and not staff_has_division_access(self.evidence.uploaded_by_id, self.machine.division_id):
            errors["evidence"] = "Evidence must be uploaded by staff with access to the machine division."
        if self.status == self.Status.IN_PROGRESS and self.started_at is None:
            errors["started_at"] = "Started time is required for in-progress maintenance."
        if self.status == self.Status.COMPLETED and (self.started_at is None or self.completed_at is None):
            errors["completed_at"] = "Completed maintenance requires start and completion timestamps."
        if self.started_at and self.completed_at and self.completed_at <= self.started_at:
            errors["completed_at"] = "Completion must be later than maintenance start."
        if self.status != self.Status.COMPLETED and (self.cost != 0 or self.downtime_minutes or self.performed_by_id or self.evidence_id):
            errors["status"] = "Final cost, downtime, performer and evidence can only be recorded on completion."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            previous = type(self).objects.filter(pk=self.pk).values("status").first()
            if previous and previous["status"] == self.Status.COMPLETED:
                raise ValidationError("Completed maintenance history is immutable.")
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Maintenance history cannot be deleted.")
