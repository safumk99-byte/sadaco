from datetime import date
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .finance_models import FinanceAccount, FinanceStatementLine, FinanceStatementReconciliation, ExpenseRecord
from .models import AuditEvent, PaymentRecord
from .purchasing_models import SupplierPayment
from .permissions import IsActiveStaff, active_staff_profile, permission_scope_division_wide_ids


def _book_source(source_type, source_id):
    models = {
        "receipt": PaymentRecord,
        "expense": ExpenseRecord,
        "supplier_payment": SupplierPayment,
    }
    model = models.get(source_type)
    if not model:
        raise ValidationError({"source_type": "Choose receipt, expense or supplier_payment."})
    try:
        return model.objects.select_related().get(pk=source_id)
    except (model.DoesNotExist, ValueError, TypeError):
        raise ValidationError({"source_id": "The selected book transaction does not exist."})


def _source_facts(source_type, source):
    if source_type == "receipt":
        return source.sales_order.division_id, source.payment_method, source.recorded_at.date(), source.amount, "credit"
    if source_type == "expense":
        return source.division_id, source.payment_method, source.expense_date, source.amount, "debit"
    return (source.supplier_invoice.purchase_order.division_id, source.method,
            source.payment_date, source.amount, "debit")


class FinanceReconciliationView(APIView):
    permission_classes = [IsActiveStaff]

    def _scope(self, profile):
        ids = permission_scope_division_wide_ids(profile, ("finance.cashbook.view",))
        if ids == []:
            raise PermissionDenied("Cashbook permission is required for reconciliation.")
        return ids

    def get(self, request):
        profile = active_staff_profile(request.user)
        ids = self._scope(profile)
        qs = FinanceStatementReconciliation.objects.select_related("account", "account__division", "created_by", "reconciled_by")
        if ids is not None:
            qs = qs.filter(account__division_id__in=ids)
        return Response([self._serialize(row) for row in qs])

    @transaction.atomic
    def post(self, request):
        profile = active_staff_profile(request.user)
        ids = self._scope(profile)
        try:
            account = FinanceAccount.objects.select_for_update().select_related("division").get(pk=request.data.get("account"), is_active=True)
        except (FinanceAccount.DoesNotExist, ValueError, TypeError):
            raise ValidationError({"account": "Select an active finance account."})
        if ids is not None and account.division_id not in ids:
            raise PermissionDenied("This account is outside your permitted divisions.")
        try:
            start = date.fromisoformat(str(request.data.get("period_start", "")))
            end = date.fromisoformat(str(request.data.get("period_end", "")))
            opening = Decimal(str(request.data.get("statement_opening_balance", "")))
            closing = Decimal(str(request.data.get("statement_closing_balance", "")))
        except (ValueError, TypeError, ArithmeticError):
            raise ValidationError("Enter valid period dates and statement balances.")
        if start > end or start < account.opening_date:
            raise ValidationError({"period_start": "Period must be valid and cannot predate the account opening date."})
        if not opening.is_finite() or not closing.is_finite():
            raise ValidationError("Statement balances must be finite numbers.")
        row = FinanceStatementReconciliation.objects.create(
            account=account, period_start=start, period_end=end,
            statement_opening_balance=opening, statement_closing_balance=closing,
            notes=str(request.data.get("notes", "")).strip(), created_by=profile,
        )
        AuditEvent.objects.create(actor=profile, entity_type="FinanceStatementReconciliation",
            entity_id=row.pk, action="statement_reconciliation_opened",
            after_data={"account_id": str(account.pk), "period_start": start.isoformat(),
                        "period_end": end.isoformat(), "statement_closing_balance": str(closing)})
        return Response(self._serialize(row), status=201)

    @staticmethod
    def _serialize(row):
        lines = list(row.lines.all())
        return {
            "id": str(row.pk), "account": str(row.account_id),
            "account_name": row.account.account_name, "division": str(row.account.division_id),
            "period_start": row.period_start.isoformat(), "period_end": row.period_end.isoformat(),
            "statement_opening_balance": str(row.statement_opening_balance),
            "statement_closing_balance": str(row.statement_closing_balance),
            "book_closing_balance": str(row.book_closing_balance) if row.book_closing_balance is not None else None,
            "variance": str(row.variance) if row.variance is not None else None,
            "status": row.status, "line_count": len(lines),
            "matched_count": sum(1 for line in lines if line.source_id),
            "unmatched_statement_count": sum(1 for line in lines if not line.source_id),
        }


class FinanceReconciliationLinesView(APIView):
    permission_classes = [IsActiveStaff]

    def _get(self, request, reconciliation_id):
        profile = active_staff_profile(request.user)
        ids = permission_scope_division_wide_ids(profile, "finance.cashbook.view")
        if ids == []:
            raise PermissionDenied("Cashbook permission is required for reconciliation.")
        try:
            row = FinanceStatementReconciliation.objects.select_related("account").get(pk=reconciliation_id)
        except (FinanceStatementReconciliation.DoesNotExist, ValueError, TypeError):
            raise ValidationError({"reconciliation": "Reconciliation was not found."})
        if ids is not None and row.account.division_id not in ids:
            raise PermissionDenied("This reconciliation is outside your permitted divisions.")
        return row

    def get(self, request, reconciliation_id):
        row = self._get(request, reconciliation_id)
        return Response([{
            "id": str(line.pk), "date": line.transaction_date.isoformat(),
            "description": line.description, "reference": line.reference,
            "direction": line.direction, "amount": str(line.amount),
            "matched": bool(line.source_id), "source_type": line.source_type or None,
            "source_id": str(line.source_id) if line.source_id else None,
        } for line in row.lines.all()])

    @transaction.atomic
    def post(self, request, reconciliation_id):
        row = self._get(request, reconciliation_id)
        if row.status != FinanceStatementReconciliation.Status.OPEN:
            raise ValidationError("Completed reconciliation is immutable.")
        try:
            transaction_date = date.fromisoformat(str(request.data.get("transaction_date", "")))
            amount = Decimal(str(request.data.get("amount", "")))
        except (ValueError, TypeError, ArithmeticError):
            raise ValidationError("Enter a valid transaction date and amount.")
        if not row.period_start <= transaction_date <= row.period_end:
            raise ValidationError({"transaction_date": "Statement line must be within the reconciliation period."})
        if not amount.is_finite() or amount <= 0:
            raise ValidationError({"amount": "Amount must be greater than zero."})
        direction = request.data.get("direction")
        if direction not in FinanceStatementLine.Direction.values:
            raise ValidationError({"direction": "Choose credit or debit."})
        line = FinanceStatementLine.objects.create(
            reconciliation=row, transaction_date=transaction_date,
            description=str(request.data.get("description", "")).strip(),
            reference=str(request.data.get("reference", "")).strip(),
            direction=direction, amount=amount,
        )
        return Response({"id": str(line.pk)}, status=201)


class FinanceReconciliationMatchView(APIView):
    permission_classes = [IsActiveStaff]

    @transaction.atomic
    def post(self, request, reconciliation_id, line_id):
        profile = active_staff_profile(request.user)
        ids = permission_scope_division_wide_ids(profile, "finance.cashbook.view")
        if ids == []:
            raise PermissionDenied("Cashbook permission is required for reconciliation.")
        try:
            row = FinanceStatementReconciliation.objects.select_for_update().select_related("account").get(pk=reconciliation_id)
            line = FinanceStatementLine.objects.select_for_update().get(pk=line_id, reconciliation=row)
        except (FinanceStatementReconciliation.DoesNotExist, FinanceStatementLine.DoesNotExist, ValueError, TypeError):
            raise ValidationError("Reconciliation or statement line was not found.")
        if ids is not None and row.account.division_id not in ids:
            raise PermissionDenied("This reconciliation is outside your permitted divisions.")
        if row.status != FinanceStatementReconciliation.Status.OPEN or line.source_id:
            raise ValidationError("Only unmatched lines in an open reconciliation can be matched.")
        source_type = str(request.data.get("source_type", ""))
        source = _book_source(source_type, request.data.get("source_id"))
        division_id, method, source_date, amount, direction = _source_facts(source_type, source)
        account = row.account
        if (division_id != account.division_id or method != account.account_type
                or source_date != line.transaction_date or amount != line.amount or direction != line.direction):
            raise ValidationError("Book transaction does not match statement line division, account type, date, amount and direction.")
        if FinanceStatementLine.objects.filter(source_type=source_type, source_id=source.pk).exists():
            raise ValidationError("This book transaction is already matched to another statement line.")
        line.source_type = source_type
        line.source_id = source.pk
        line.matched_by = profile
        line.matched_at = timezone.now()
        try:
            line.save()
        except IntegrityError:
            raise ValidationError("This book transaction is already matched to another statement line.")
        AuditEvent.objects.create(actor=profile, entity_type="FinanceStatementLine",
            entity_id=line.pk, action="statement_line_matched",
            after_data={"source_type": source_type, "source_id": str(source.pk)})
        return Response({"id": str(line.pk), "matched": True})


class FinanceReconciliationCompleteView(APIView):
    permission_classes = [IsActiveStaff]

    @transaction.atomic
    def post(self, request, reconciliation_id):
        profile = active_staff_profile(request.user)
        ids = permission_scope_division_wide_ids(profile, "finance.cashbook.view")
        if ids == []:
            raise PermissionDenied("Cashbook permission is required for reconciliation.")
        try:
            row = FinanceStatementReconciliation.objects.select_for_update().select_related("account").get(pk=reconciliation_id)
        except (FinanceStatementReconciliation.DoesNotExist, ValueError, TypeError):
            raise ValidationError({"reconciliation": "Reconciliation was not found."})
        if ids is not None and row.account.division_id not in ids:
            raise PermissionDenied("This reconciliation is outside your permitted divisions.")
        if row.status != FinanceStatementReconciliation.Status.OPEN:
            raise ValidationError("Reconciliation is already completed.")
        lines = list(row.lines.all())
        if not lines:
            raise ValidationError("Add statement lines before completing reconciliation.")
        if any(not line.source_id for line in lines):
            raise ValidationError("Every statement line must be matched before completion.")
        from django.db.models import Sum
        # Calculate account balances directly from immutable ledger sources.
        from .models import PaymentRecord
        from .purchasing_models import SupplierPayment
        account = row.account
        receipts = PaymentRecord.objects.filter(
            sales_order__division_id=account.division_id, payment_method=account.account_type,
            recorded_at__date__gte=account.opening_date, recorded_at__date__lte=row.period_end
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0")
        expenses = ExpenseRecord.objects.filter(
            division_id=account.division_id, payment_method=account.account_type,
            expense_date__gte=account.opening_date, expense_date__lte=row.period_end
        ).filter(Q(approval_required=False) | Q(approvals__decision="approved")).aggregate(total=Sum("amount"))["total"] or Decimal("0")
        supplier_payments = SupplierPayment.objects.filter(
            supplier_invoice__purchase_order__division_id=account.division_id, method=account.account_type,
            payment_date__gte=account.opening_date, payment_date__lte=row.period_end
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0")
        book_balance = account.opening_balance + receipts - expenses - supplier_payments
        statement_credits = sum((line.amount for line in lines if line.direction == FinanceStatementLine.Direction.CREDIT), Decimal("0"))
        statement_debits = sum((line.amount for line in lines if line.direction == FinanceStatementLine.Direction.DEBIT), Decimal("0"))
        calculated_statement_close = row.statement_opening_balance + statement_credits - statement_debits
        if calculated_statement_close != row.statement_closing_balance:
            raise ValidationError({"statement_closing_balance": "Statement lines do not add up to the entered statement closing balance."})
        matched_sources = {(line.source_type, str(line.source_id)) for line in lines if line.source_id}
        book_entries = []
        book_entries.extend(("receipt", str(item.pk)) for item in PaymentRecord.objects.filter(
            sales_order__division_id=account.division_id, payment_method=account.account_type,
            recorded_at__date__gte=row.period_start, recorded_at__date__lte=row.period_end))
        book_entries.extend(("expense", str(item.pk)) for item in ExpenseRecord.objects.filter(
            division_id=account.division_id, payment_method=account.account_type,
            expense_date__gte=row.period_start, expense_date__lte=row.period_end
        ).filter(Q(approval_required=False) | Q(approvals__decision="approved")))
        book_entries.extend(("supplier_payment", str(item.pk)) for item in SupplierPayment.objects.filter(
            supplier_invoice__purchase_order__division_id=account.division_id,
            method=account.account_type, payment_date__gte=row.period_start,
            payment_date__lte=row.period_end))
        unmatched_book = [source for source in book_entries if source not in matched_sources]
        if unmatched_book:
            raise ValidationError({"unmatched_book_transactions": f"{len(unmatched_book)} book transaction(s) remain unmatched."})
        # Require the statement opening balance to equal the book balance immediately before this period.
        prior_receipts = PaymentRecord.objects.filter(
            sales_order__division_id=account.division_id, payment_method=account.account_type,
            recorded_at__date__gte=account.opening_date, recorded_at__date__lt=row.period_start
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0")
        prior_expenses = ExpenseRecord.objects.filter(
            division_id=account.division_id, payment_method=account.account_type,
            expense_date__gte=account.opening_date, expense_date__lt=row.period_start
        ).filter(Q(approval_required=False) | Q(approvals__decision="approved")).aggregate(total=Sum("amount"))["total"] or Decimal("0")
        prior_supplier = SupplierPayment.objects.filter(
            supplier_invoice__purchase_order__division_id=account.division_id, method=account.account_type,
            payment_date__gte=account.opening_date, payment_date__lt=row.period_start
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0")
        expected_opening = account.opening_balance + prior_receipts - prior_expenses - prior_supplier
        if expected_opening != row.statement_opening_balance:
            raise ValidationError({"statement_opening_balance": "Statement opening balance does not match the prior book closing balance."})
        variance = row.statement_closing_balance - book_balance
        row.book_closing_balance = book_balance
        row.variance = variance
        if variance != 0:
            row.save(update_fields=["book_closing_balance", "variance"])
            return Response({"status": "open", "book_closing_balance": str(book_balance),
                             "variance": str(variance), "unmatched_book_transactions": "Review unmatched book entries before closing."}, status=200)
        row.status = FinanceStatementReconciliation.Status.RECONCILED
        row.reconciled_by = profile
        row.reconciled_at = timezone.now()
        row.save()
        AuditEvent.objects.create(actor=profile, entity_type="FinanceStatementReconciliation",
            entity_id=row.pk, action="statement_reconciliation_completed",
            after_data={"book_closing_balance": str(book_balance), "variance": str(variance)})
        return Response({"status": row.status, "book_closing_balance": str(book_balance), "variance": str(variance)})
