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
    approval_required = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)
    notes = models.TextField(blank=True)

    objects = ExpenseRecordManager()

    class Meta:
        ordering = ["-expense_date", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="ck_expense_amount_positive"),
            models.CheckConstraint(condition=Q(approval_required__in=[True, False]), name="ck_expense_approval_flag_valid"),
        ]
        indexes = [models.Index(fields=["division", "expense_date", "category"], name="ix_expense_div_date_cat")]

    @property
    def approval_status(self):
        if not self.approval_required:
            return "approved"
        decision = self.approvals.order_by("-created_at").first()
        return decision.decision if decision else "pending"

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


class ExpenseApprovalQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Expense approval history is immutable.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Expense approval history is immutable.")

    def bulk_create(self, objs, **kwargs):
        raise ValidationError("Expense approvals must be recorded through the approval service.")

    def delete(self):
        raise ValidationError("Expense approval history cannot be deleted.")


class ExpenseApprovalManager(models.Manager.from_queryset(ExpenseApprovalQuerySet)):
    pass


class ExpenseApproval(UUIDModel):
    class Decision(models.TextChoices):
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    expense = models.ForeignKey(ExpenseRecord, on_delete=models.PROTECT, related_name="approvals")
    decision = models.CharField(max_length=12, choices=Decision.choices)
    actor = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="expense_approvals")
    reason = models.TextField()
    created_at = models.DateTimeField(default=timezone.now)

    objects = ExpenseApprovalManager()

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["expense"], name="uq_expense_single_approval")]

    def clean(self):
        errors = {}
        from .permissions import is_founder
        if self.actor_id and not is_founder(self.actor):
            errors["actor"] = "Only Founder may approve or reject an expense."
        if self.expense_id and not self.expense.approval_required:
            errors["expense"] = "This expense does not require Founder approval."
        if not self.reason.strip():
            errors["reason"] = "An approval or rejection reason is required."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Expense approval history is immutable.")
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Expense approval history cannot be deleted.")


class FinanceAccountQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Finance account changes must use the audited account configuration workflow.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Finance account changes must use the audited account configuration workflow.")

    def bulk_create(self, objs, **kwargs):
        raise ValidationError("Finance accounts must be created through the validated account configuration workflow.")

    def delete(self):
        raise ValidationError("Finance accounts cannot be deleted; deactivate or correct through an audited workflow.")


class FinanceAccountManager(models.Manager.from_queryset(FinanceAccountQuerySet)):
    pass


class FinanceAccount(UUIDModel):
    class AccountType(models.TextChoices):
        CASH = "cash", "Cash"
        BANK = "bank", "Bank"
        UPI = "upi", "UPI"

    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="finance_accounts")
    account_type = models.CharField(max_length=12, choices=AccountType.choices)
    account_name = models.CharField(max_length=120)
    opening_balance = models.DecimalField(max_digits=16, decimal_places=2)
    opening_date = models.DateField()
    is_active = models.BooleanField(default=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="created_finance_accounts")
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    objects = FinanceAccountManager()

    class Meta:
        ordering = ["division__name", "account_type"]
        constraints = [
            models.UniqueConstraint(fields=["division", "account_type"], name="uq_finance_account_div_type"),
        ]

    def clean(self):
        if self.created_by_id and self.division_id and not staff_has_division_access(self.created_by_id, self.division_id):
            from .permissions import is_founder
            if not is_founder(self.created_by):
                raise ValidationError({"created_by": "Account author must have access to the division."})
        if not self.account_name.strip():
            raise ValidationError({"account_name": "Account name is required."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Finance accounts cannot be deleted.")


class FinanceStatementReconciliation(UUIDModel):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        RECONCILED = "reconciled", "Reconciled"

    account = models.ForeignKey(FinanceAccount, on_delete=models.PROTECT, related_name="reconciliations")
    period_start = models.DateField()
    period_end = models.DateField()
    statement_opening_balance = models.DecimalField(max_digits=16, decimal_places=2)
    statement_closing_balance = models.DecimalField(max_digits=16, decimal_places=2)
    book_closing_balance = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    variance = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OPEN)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="created_finance_reconciliations")
    reconciled_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, null=True, blank=True, related_name="completed_finance_reconciliations")
    reconciled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-period_end", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(period_end__gte=models.F("period_start")), name="ck_fin_recon_period"),
            models.UniqueConstraint(fields=["account", "period_start", "period_end"], name="uq_fin_recon_account_period"),
        ]

    def clean(self):
        if self.account_id and self.period_start and self.period_end and self.period_start < self.account.opening_date:
            raise ValidationError({"period_start": "Reconciliation cannot start before the account opening date."})
        if self.status == self.Status.RECONCILED:
            if self.variance is None or self.variance != 0:
                raise ValidationError({"status": "A reconciliation can be completed only when the variance is zero."})
            if not self.reconciled_by_id or not self.reconciled_at:
                raise ValidationError({"status": "Completed reconciliation requires actor and timestamp."})

    def save(self, *args, **kwargs):
        if not self._state.adding:
            previous = type(self).objects.get(pk=self.pk)
            if previous.status == self.Status.RECONCILED:
                raise ValidationError("Completed reconciliations are immutable.")
        self.full_clean()
        super().save(*args, **kwargs)


class FinanceStatementLine(UUIDModel):
    class Direction(models.TextChoices):
        CREDIT = "credit", "Credit"
        DEBIT = "debit", "Debit"

    reconciliation = models.ForeignKey(FinanceStatementReconciliation, on_delete=models.PROTECT, related_name="lines")
    transaction_date = models.DateField()
    description = models.CharField(max_length=240)
    reference = models.CharField(max_length=180, blank=True)
    direction = models.CharField(max_length=8, choices=Direction.choices)
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    source_type = models.CharField(max_length=24, blank=True)
    source_id = models.UUIDField(null=True, blank=True)
    matched_at = models.DateTimeField(null=True, blank=True)
    matched_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, null=True, blank=True, related_name="matched_statement_lines")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["transaction_date", "created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="ck_fin_statement_line_positive"),
            models.UniqueConstraint(fields=["source_type", "source_id"], condition=Q(source_id__isnull=False), name="uq_fin_statement_source_match"),
        ]

    def clean(self):
        if self.reconciliation_id:
            recon = self.reconciliation
            if not recon.period_start <= self.transaction_date <= recon.period_end:
                raise ValidationError({"transaction_date": "Statement line must fall within the reconciliation period."})
            if recon.status != FinanceStatementReconciliation.Status.OPEN:
                raise ValidationError("Completed reconciliation lines are immutable.")
        if bool(self.source_type) != bool(self.source_id):
            raise ValidationError("A matched source requires both source type and source ID.")
        if self.source_id and (not self.matched_by_id or not self.matched_at):
            raise ValidationError("Matched statement lines require matcher and timestamp.")

    def save(self, *args, **kwargs):
        if not self._state.adding:
            previous = type(self).objects.get(pk=self.pk)
            if previous.reconciliation.status != FinanceStatementReconciliation.Status.OPEN:
                raise ValidationError("Completed reconciliation lines are immutable.")
        self.full_clean()
        super().save(*args, **kwargs)
