from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from .models import Division, StaffProfile, UUIDModel, staff_has_division_access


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
