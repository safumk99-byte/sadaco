import uuid

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class DepartmentRevenueAllocationQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Revenue allocation history is immutable.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Revenue allocation history is immutable.")

    def bulk_create(self, objs, **kwargs):
        raise ValidationError("Revenue allocation history must be created through validated append-only records.")

    def delete(self):
        raise ValidationError("Revenue allocation history cannot be deleted.")


class DepartmentRevenueAllocationManager(models.Manager.from_queryset(DepartmentRevenueAllocationQuerySet)):
    pass


class DepartmentRevenueAllocation(models.Model):
    """Immutable, revisioned Founder-approved revenue split for a sales order."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sales_order = models.ForeignKey("core.SalesOrder", on_delete=models.PROTECT, related_name="department_revenue_allocations")
    department = models.ForeignKey("core.Department", on_delete=models.PROTECT, related_name="revenue_allocations")
    revision = models.PositiveIntegerField()
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    allocated_by = models.ForeignKey("core.StaffProfile", on_delete=models.PROTECT, related_name="department_revenue_allocations_made")
    allocated_at = models.DateTimeField(auto_now_add=True)

    objects = DepartmentRevenueAllocationManager()

    class Meta:
        ordering = ["department__name", "id"]
        constraints = [
            models.UniqueConstraint(fields=["sales_order", "revision", "department"], name="uq_order_dept_revenue_revision"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="ck_dept_revenue_amount_positive"),
            models.CheckConstraint(condition=Q(revision__gt=0), name="ck_dept_revenue_revision_positive"),
        ]
        indexes = [models.Index(fields=["sales_order", "revision"], name="ix_dept_revenue_order_rev")]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Revenue allocation history is immutable; create a new revision.")
        if self.sales_order_id and self.department_id:
            if self.sales_order.division_id != self.department.division_id:
                raise ValidationError({"department": "Department must belong to the sales order division."})
            if not self.department.is_active:
                raise ValidationError({"department": "Only active departments can receive sales-order revenue."})
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Revenue allocation history cannot be deleted.")
