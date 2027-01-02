from decimal import Decimal
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from .models import Division, JobCard, StaffProfile, UUIDModel, TimeStampedModel, staff_has_division_access


class JobLabourRateQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Labour rate history is append-only; add a new effective-dated rate.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Labour rate history is append-only; add a new effective-dated rate.")

    def delete(self):
        raise ValidationError("Labour rate history cannot be deleted.")


class JobLabourRateManager(models.Manager.from_queryset(JobLabourRateQuerySet)):
    pass


class JobLabourRate(UUIDModel):
    """Founder-configured hourly labour cost. Null staff means division-wide fallback."""

    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="job_labour_rates")
    staff = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, null=True, blank=True, related_name="job_labour_rates")
    hourly_rate = models.DecimalField(max_digits=14, decimal_places=4)
    effective_from = models.DateField()
    created_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="created_job_labour_rates")
    notes = models.TextField(blank=True)

    objects = JobLabourRateManager()

    class Meta:
        ordering = ["division__name", "staff__display_name", "-effective_from"]
        constraints = [
            models.CheckConstraint(condition=Q(hourly_rate__gte=0), name="ck_job_labour_rate_nonnegative"),
            models.UniqueConstraint(fields=["division", "staff", "effective_from"], name="uq_job_labour_rate_staff_date", condition=Q(staff__isnull=False)),
            models.UniqueConstraint(fields=["division", "effective_from"], name="uq_job_labour_rate_div_date", condition=Q(staff__isnull=True)),
        ]

    def clean(self):
        if self.staff_id and not staff_has_division_access(self.staff_id, self.division_id):
            raise ValidationError({"staff": "The employee must belong to this division."})
        if self.created_by_id and not staff_has_division_access(self.created_by_id, self.division_id):
            from .permissions import is_founder
            if not is_founder(self.created_by):
                raise ValidationError({"created_by": "Rate author must have access to the division."})
        if not self._state.adding:
            raise ValidationError("Labour rate history is append-only.")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Labour rate history cannot be deleted.")



class JobCostAdjustmentQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Job cost entries are immutable; create a correcting entry.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Job cost entries are immutable; create a correcting entry.")

    def bulk_create(self, objs, **kwargs):
        raise ValidationError("Job cost entries must be recorded through the audited costing workflow.")

    def delete(self):
        raise ValidationError("Job cost entries cannot be deleted; retain the audit trail.")


class JobCostAdjustmentManager(models.Manager.from_queryset(JobCostAdjustmentQuerySet)):
    pass


class JobCostAdjustment(UUIDModel):
    class CostType(models.TextChoices):
        CONSUMABLES = "consumables", "Consumables"
        FINISHING = "finishing", "Finishing"
        OVERHEAD = "overhead", "Allocated Overhead"
        PACKING = "packing", "Packing"
        DELIVERY = "delivery", "Delivery"
        INSTALLATION = "installation", "Installation"
        OTHER = "other", "Other"

    job_card = models.ForeignKey(JobCard, on_delete=models.PROTECT, related_name="cost_adjustments")
    cost_type = models.CharField(max_length=20, choices=CostType.choices)
    description = models.CharField(max_length=240)
    amount = models.DecimalField(max_digits=16, decimal_places=4)
    source_reference = models.CharField(max_length=180, blank=True)
    created_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="job_cost_adjustments")
    created_at = models.DateTimeField(auto_now_add=True)

    objects = JobCostAdjustmentManager()

    class Meta:
        ordering = ["created_at"]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="ck_job_cost_adjustment_positive")]

    def clean(self):
        if not self._state.adding:
            raise ValidationError("Job cost entries are immutable; create a correcting entry.")
        if self.job_card_id and JobCostClosure.objects.filter(job_card_id=self.job_card_id).exists():
            raise ValidationError("Closed job costing is immutable; new actual costs cannot be recorded.")
        if self.job_card_id and self.created_by_id and not staff_has_division_access(self.created_by_id, self.job_card.division_id):
            from .permissions import is_founder
            if not is_founder(self.created_by):
                raise ValidationError({"created_by": "Cost entry author must have access to the job division."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Job cost entries cannot be deleted.")


class JobCostEstimateQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Job cost estimates are immutable; create a revised estimate.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Job cost estimates are immutable; create a revised estimate.")

    def bulk_create(self, objs, **kwargs):
        raise ValidationError("Job cost estimates must be recorded through the audited costing workflow.")

    def delete(self):
        raise ValidationError("Job cost estimates cannot be deleted; retain the estimate history.")


class JobCostEstimateManager(models.Manager.from_queryset(JobCostEstimateQuerySet)):
    pass


class JobCostEstimate(UUIDModel):
    class CostType(models.TextChoices):
        MATERIAL = "material", "Material"
        WASTAGE = "wastage", "Wastage"
        LABOUR = "labour", "Labour"
        MACHINE = "machine", "Other machine"
        LASER_CUTTING = "laser_cutting", "Laser cutting"
        LASER_ENGRAVING = "laser_engraving", "Laser engraving"
        CNC = "cnc", "CNC"
        CONSUMABLES = "consumables", "Consumables"
        FINISHING = "finishing", "Finishing"
        OVERHEAD = "overhead", "Allocated Overhead"
        PACKING = "packing", "Packing"
        DELIVERY = "delivery", "Delivery"
        INSTALLATION = "installation", "Installation"
        OTHER = "other", "Other"

    job_card = models.ForeignKey(JobCard, on_delete=models.PROTECT, related_name="cost_estimates")
    cost_type = models.CharField(max_length=20, choices=CostType.choices)
    description = models.CharField(max_length=240)
    amount = models.DecimalField(max_digits=16, decimal_places=4)
    # Optional physical planning dimensions required for Section 40 estimate/actual comparisons.
    planned_quantity = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    planned_unit = models.CharField(max_length=24, blank=True)
    planned_minutes = models.DecimalField(max_digits=14, decimal_places=3, null=True, blank=True)
    planned_area_sq_ft = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    planned_hours = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    planned_rate = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    planned_staff = models.ForeignKey(
        StaffProfile, on_delete=models.PROTECT, null=True, blank=True,
        related_name="planned_job_cost_estimates",
    )
    planned_layout_notes = models.TextField(blank=True)
    revision = models.PositiveIntegerField(default=1)
    source_reference = models.CharField(max_length=180, blank=True)
    created_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="job_cost_estimates")
    created_at = models.DateTimeField(auto_now_add=True)

    objects = JobCostEstimateManager()

    class Meta:
        ordering = ["revision", "created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="ck_job_cost_estimate_positive"),
        ]

    def clean(self):
        if not self._state.adding:
            raise ValidationError("Job cost estimates are immutable; create a revised estimate.")
        if self.job_card_id and JobCostClosure.objects.filter(job_card_id=self.job_card_id).exists():
            raise ValidationError("Closed job costing is immutable; new estimates cannot be recorded.")
        if self.job_card_id and self.created_by_id and not staff_has_division_access(self.created_by_id, self.job_card.division_id):
            from .permissions import is_founder
            if not is_founder(self.created_by):
                raise ValidationError({"created_by": "Estimate author must have access to the job division."})
        for field in ("planned_quantity", "planned_minutes", "planned_area_sq_ft", "planned_hours", "planned_rate"):
            value = getattr(self, field)
            if value is not None and value < 0:
                raise ValidationError({field: "Planned dimensions and rates cannot be negative."})
        if self.planned_staff_id and self.job_card_id and not staff_has_division_access(self.planned_staff_id, self.job_card.division_id):
            from .permissions import is_founder
            if not is_founder(self.planned_staff):
                raise ValidationError({"planned_staff": "Planned employee must have access to the job division."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Job cost estimates cannot be deleted.")


class JobCostClosureQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Job cost closures are immutable.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Job cost closures are immutable.")

    def bulk_create(self, objs, **kwargs):
        raise ValidationError("Job cost closures must use the audited close workflow.")

    def delete(self):
        raise ValidationError("Job cost closures cannot be deleted.")


class JobCostClosureManager(models.Manager.from_queryset(JobCostClosureQuerySet)):
    pass


class JobCostClosure(UUIDModel):
    job_card = models.ForeignKey(JobCard, on_delete=models.PROTECT, related_name="cost_closures")
    closed_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="closed_job_costs")
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = JobCostClosureManager()

    class Meta:
        ordering = ["-created_at"]

    def clean(self):
        if not self._state.adding:
            raise ValidationError("Job cost closures are immutable.")
        if self.job_card_id and self.closed_by_id and not staff_has_division_access(self.closed_by_id, self.job_card.division_id):
            from .permissions import is_founder
            if not is_founder(self.closed_by):
                raise ValidationError({"closed_by": "Closure author must have access to the job division."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Job cost closures cannot be deleted.")


class JobCostingTemplate(UUIDModel, TimeStampedModel):
    """Reusable, division-scoped cost structure; deliberately stores no assumed prices."""

    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="job_costing_templates")
    name = models.CharField(max_length=160)
    product_type = models.CharField(max_length=100, blank=True)
    description = models.TextField(blank=True)
    # Each line stores a cost category and optional physical planning dimensions only.
    # Rates and amounts are entered for the actual job and are never inferred here.
    template_lines = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="created_job_costing_templates")

    class Meta:
        ordering = ["division__name", "name"]
        constraints = [
            models.UniqueConstraint(fields=["division", "name"], name="uq_job_cost_template_div_name"),
        ]

    def clean(self):
        if not self._state.adding and self.division_id:
            previous = type(self).objects.filter(pk=self.pk).first()
            if previous and previous.division_id != self.division_id:
                raise ValidationError({"division": "A costing template cannot be moved between divisions."})
        if self.created_by_id and self.division_id and not staff_has_division_access(self.created_by_id, self.division_id):
            from .permissions import is_founder
            if not is_founder(self.created_by):
                raise ValidationError({"created_by": "Template author must have access to the selected division."})
        if not isinstance(self.template_lines, list):
            raise ValidationError({"template_lines": "Template lines must be a list."})
        allowed = set(JobCostEstimate.CostType.values)
        for index, line in enumerate(self.template_lines):
            if not isinstance(line, dict):
                raise ValidationError({"template_lines": f"Line {index + 1} must be an object."})
            if line.get("cost_type") not in allowed:
                raise ValidationError({"template_lines": f"Line {index + 1} has an invalid cost category."})
            if not str(line.get("description", "")).strip():
                raise ValidationError({"template_lines": f"Line {index + 1} requires a description."})
            for field in ("planned_quantity", "planned_minutes", "planned_area_sq_ft", "planned_hours", "planned_rate"):
                value = line.get(field)
                if value not in (None, ""):
                    try:
                        number = Decimal(str(value))
                    except Exception:
                        raise ValidationError({"template_lines": f"Line {index + 1} has an invalid {field}."})
                    if not number.is_finite() or number < 0:
                        raise ValidationError({"template_lines": f"Line {index + 1} {field} must be finite and non-negative."})
            if "amount" in line or "rate" in line:
                raise ValidationError({"template_lines": "Templates cannot store assumed prices or cost amounts; enter verified rates on the job."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Costing templates are retained for audit; deactivate them instead.")
