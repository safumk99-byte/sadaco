from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from .models import AuditEvent, Division, JobCard, StaffProfile, UUIDModel, staff_has_division_access


class MachineRateQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Machine rate history is append-only; add a new effective-dated rate.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Machine rate history is append-only; add a new effective-dated rate.")

    def bulk_create(self, objs, **kwargs):
        raise ValidationError("Machine rates must be created through the validated service.")

    def delete(self):
        raise ValidationError("Machine rate history cannot be deleted.")


class MachineRateManager(models.Manager.from_queryset(MachineRateQuerySet)):
    pass


class MachineRate(UUIDModel):
    class MachineType(models.TextChoices):
        LASER_CUTTING = "laser_cutting", "Laser Cutting"
        LASER_ENGRAVING = "laser_engraving", "Laser Engraving"
        CNC = "cnc", "CNC"
        OTHER = "other", "Other Machine"

    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="machine_rates")
    machine_type = models.CharField(max_length=24, choices=MachineType.choices)
    rate_code = models.CharField(max_length=80)
    material_name = models.CharField(max_length=160, blank=True)
    thickness_specification = models.CharField(max_length=80, blank=True)
    unit = models.CharField(max_length=24)
    rate = models.DecimalField(max_digits=14, decimal_places=4)
    effective_from = models.DateField()
    source_reference = models.CharField(max_length=180, blank=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="created_machine_rates")
    created_at = models.DateTimeField(default=timezone.now)

    objects = MachineRateManager()

    class Meta:
        ordering = ["machine_type", "material_name", "thickness_specification", "-effective_from"]
        constraints = [
            models.UniqueConstraint(fields=["division", "rate_code", "effective_from"], name="uq_machine_rate_effective"),
            models.CheckConstraint(condition=Q(rate__gte=0), name="ck_machine_rate_nonnegative"),
        ]
        indexes = [models.Index(fields=["division", "machine_type", "effective_from"], name="ix_machine_rate_lookup")]

    def clean(self):
        if self.created_by_id and self.division_id and not staff_has_division_access(self.created_by_id, self.division_id):
            raise ValidationError({"created_by": "Machine rate author must have access to the selected division."})
        if not self._state.adding:
            raise ValidationError("Machine rate history is append-only.")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Machine rate history cannot be deleted.")


class MachineOperationQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Machine operation cost records are immutable.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Machine operation cost records are immutable.")

    def bulk_create(self, objs, **kwargs):
        raise ValidationError("Machine operations must be recorded through the validated service.")

    def delete(self):
        raise ValidationError("Machine operation cost records cannot be deleted.")


class MachineOperationManager(models.Manager.from_queryset(MachineOperationQuerySet)):
    pass


class MachineOperation(UUIDModel):
    class OperationType(models.TextChoices):
        LASER_CUTTING = "laser_cutting", "Laser Cutting"
        LASER_ENGRAVING = "laser_engraving", "Laser Engraving"
        CNC = "cnc", "CNC"
        OTHER = "other", "Other Machine"

    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="machine_operations")
    job_card = models.ForeignKey(JobCard, on_delete=models.PROTECT, related_name="machine_operations")
    rate = models.ForeignKey(MachineRate, on_delete=models.PROTECT, related_name="operations")
    operation_type = models.CharField(max_length=24, choices=OperationType.choices)
    description = models.CharField(max_length=240, blank=True)
    material_name_snapshot = models.CharField(max_length=160, blank=True)
    thickness_snapshot = models.CharField(max_length=80, blank=True)
    duration_minutes = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    area_sq_ft = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    quantity = models.DecimalField(max_digits=12, decimal_places=3, default=1)
    rate_snapshot = models.DecimalField(max_digits=14, decimal_places=4)
    rate_unit_snapshot = models.CharField(max_length=24)
    total_cost = models.DecimalField(max_digits=16, decimal_places=4)
    performed_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, null=True, blank=True, related_name="machine_operations")
    performed_at = models.DateTimeField(default=timezone.now)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    objects = MachineOperationManager()

    class Meta:
        ordering = ["-performed_at"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="ck_machine_op_quantity_positive"),
            models.CheckConstraint(condition=Q(duration_minutes__isnull=True) | Q(duration_minutes__gt=0), name="ck_machine_op_minutes_positive"),
            models.CheckConstraint(condition=Q(area_sq_ft__isnull=True) | Q(area_sq_ft__gt=0), name="ck_machine_op_area_positive"),
            models.CheckConstraint(condition=Q(rate_snapshot__gte=0) & Q(total_cost__gte=0), name="ck_machine_op_cost_nonnegative"),
        ]
        indexes = [models.Index(fields=["division", "job_card", "operation_type"], name="ix_machine_op_job_type")]

    def clean(self):
        errors = {}
        if self.job_card_id and self.division_id != self.job_card.division_id:
            errors["division"] = "Machine operation division must match the job card."
        if self.rate_id:
            if self.rate.division_id != self.division_id:
                errors["rate"] = "Machine rate must belong to the operation division."
            if self.rate.machine_type != self.operation_type:
                errors["rate"] = "Machine rate type must match the operation type."
            if self.rate_snapshot != self.rate.rate or self.rate_unit_snapshot != self.rate.unit:
                if self._state.adding:
                    errors["rate_snapshot"] = "Operation must snapshot the selected effective rate."
        if self.operation_type in {self.OperationType.LASER_CUTTING, self.OperationType.LASER_ENGRAVING}:
            if not self.duration_minutes or self.area_sq_ft is not None:
                errors["duration_minutes"] = "Laser operations require minutes and do not use area."
            expected_unit = "minute"
            basis = self.duration_minutes
        elif self.operation_type == self.OperationType.CNC:
            if not self.area_sq_ft or self.duration_minutes is not None:
                errors["area_sq_ft"] = "CNC operations require processed area and do not use laser minutes."
            expected_unit = "sq_ft"
            basis = self.area_sq_ft
        else:
            expected_unit = self.rate_unit_snapshot
            basis = self.quantity
        if self.rate_unit_snapshot != expected_unit:
            errors["rate_unit_snapshot"] = "Rate unit does not match the machine operation calculation basis."
        if basis is not None and self.total_cost != (basis * self.rate_snapshot).quantize(Decimal("0.0001")):
            errors["total_cost"] = "Machine operation total must equal its captured basis multiplied by its rate."
        if self.performed_by_id and self.division_id and not staff_has_division_access(self.performed_by_id, self.division_id):
            errors["performed_by"] = "Operator must belong to the job division or hold a global Founder role."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Machine operation cost records are immutable.")
        if self._state.adding and self.rate_id:
            self.rate_snapshot = self.rate.rate
            self.rate_unit_snapshot = self.rate.unit
            self.material_name_snapshot = self.rate.material_name
            self.thickness_snapshot = self.rate.thickness_specification
            basis = self.duration_minutes if self.operation_type in {self.OperationType.LASER_CUTTING, self.OperationType.LASER_ENGRAVING} else self.area_sq_ft if self.operation_type == self.OperationType.CNC else self.quantity
            if basis is not None:
                self.total_cost = (basis * self.rate_snapshot).quantize(Decimal("0.0001"))
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Machine operation cost records cannot be deleted.")
