from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from .models import Division, SalesOrder, StaffProfile, UUIDModel, staff_has_division_access


class ExpenseRecordQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Expense records are immutable; record a correcting entry instead.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Expense records are immutable.")

    def bulk_create(self, objs, **kwargs):
        raise ValidationError("Expenses must be recorded through the audited finance service.")

    def delete(self):
        raise ValidationError("Expense records cannot be deleted.")


class ExpenseRecordManager(models.Manager.from_queryset(ExpenseRecordQuerySet)):
    pass


class ExpenseRecord(UUIDModel):
    class PaymentMethod(models.TextChoices):
        CASH = "cash", "Cash"
        BANK = "bank", "Bank"
        UPI = "upi", "UPI"
        OTHER = "other", "Other"

    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="expense_records")
    expense_date = models.DateField(default=timezone.localdate)
    category = models.CharField(max_length=120)
    description = models.TextField()
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    payment_method = models.CharField(max_length=16, choices=PaymentMethod.choices)
    reference = models.CharField(max_length=180, blank=True)
    supplier = models.ForeignKey("core.Supplier", on_delete=models.PROTECT, null=True, blank=True, related_name="expense_records")
    sales_order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, null=True, blank=True, related_name="expense_records")
    created_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="expense_records")
    created_at = models.DateTimeField(default=timezone.now)
    notes = models.TextField(blank=True)

    objects = ExpenseRecordManager()

    class Meta:
        ordering = ["-expense_date", "-created_at"]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="ck_expense_amount_positive")]
        indexes = [models.Index(fields=["division", "expense_date", "category"], name="ix_expense_div_date_cat")]

    def clean(self):
        errors = {}
        if self.created_by_id and self.division_id:
            from .permissions import has_permission
            if not has_permission(self.created_by, "finance.expense.record", division_id=self.division_id):
                errors["created_by"] = "Expense recorder must have finance expense permission in this division."
        if self.supplier_id and self.supplier.division_id != self.division_id:
            errors["supplier"] = "Supplier must belong to the expense division."
        if self.sales_order_id and self.sales_order.division_id != self.division_id:
            errors["sales_order"] = "Sales order must belong to the expense division."
        if not self._state.adding:
            raise ValidationError("Expense records are immutable; record a correcting entry instead.")
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Expense records cannot be deleted.")
