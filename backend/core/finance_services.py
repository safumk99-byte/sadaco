from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from .finance_models import ExpenseRecord
from .models import AuditEvent, PaymentRecord, SalesOrder
from .permissions import has_permission, is_founder, permission_scope_division_ids
from .purchasing_models import SupplierInvoice, SupplierPayment


@transaction.atomic
def record_expense(*, division_id, expense_date=None, category, description, amount,
    payment_method, reference="", supplier_id=None, sales_order_id=None, notes="", actor):
    if not (is_founder(actor) or has_permission(actor, "finance.expense.record", division_id=division_id)):
        raise ValidationError({"permission": "You cannot record expenses in this division."})
    try:
        amount = Decimal(str(amount))
    except Exception:
        raise ValidationError({"amount": "Enter a valid expense amount."})
    if amount <= 0:
        raise ValidationError({"amount": "Expense amount must be greater than zero."})
    if payment_method not in ExpenseRecord.PaymentMethod.values:
        raise ValidationError({"payment_method": "Select Cash, Bank, UPI or Other."})
    expense = ExpenseRecord.objects.create(
        division_id=division_id, expense_date=expense_date or timezone.localdate(),
        category=category.strip(), description=description.strip(), amount=amount,
        payment_method=payment_method, reference=reference.strip(),
        supplier_id=supplier_id, sales_order_id=sales_order_id,
        created_by=actor, notes=notes,
    )
    AuditEvent.objects.create(actor=actor, entity_type="ExpenseRecord", entity_id=expense.pk,
        action="recorded", after_data={"division_id": str(expense.division_id),
        "expense_date": expense.expense_date.isoformat(), "category": expense.category,
        "amount": str(expense.amount), "payment_method": expense.payment_method,
        "supplier_id": str(expense.supplier_id) if expense.supplier_id else None,
        "sales_order_id": str(expense.sales_order_id) if expense.sales_order_id else None})
    return expense


def _total(queryset):
    return queryset.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")


def _by_method(queryset, field):
    values = queryset.values(field).annotate(total=Sum("amount")).order_by(field)
    return {row[field]: str(row["total"] or Decimal("0.00")) for row in values}


def cashbook_summary(*, profile, start_date=None, end_date=None):
    division_ids = permission_scope_division_ids(profile, "finance.expense.record")
    if division_ids is None:
        orders = SalesOrder.objects.all()
        expenses = ExpenseRecord.objects.all()
        supplier_payments = SupplierPayment.objects.all()
        invoices = SupplierInvoice.objects.all()
    else:
        orders = SalesOrder.objects.filter(division_id__in=division_ids)
        expenses = ExpenseRecord.objects.filter(division_id__in=division_ids)
        supplier_payments = SupplierPayment.objects.filter(supplier_invoice__purchase_order__division_id__in=division_ids)
        invoices = SupplierInvoice.objects.filter(purchase_order__division_id__in=division_ids)

    receipts = PaymentRecord.objects.filter(sales_order__in=orders)
    if start_date:
        receipts = receipts.filter(recorded_at__date__gte=start_date)
        supplier_payments = supplier_payments.filter(payment_date__gte=start_date)
        expenses = expenses.filter(expense_date__gte=start_date)
    if end_date:
        receipts = receipts.filter(recorded_at__date__lte=end_date)
        supplier_payments = supplier_payments.filter(payment_date__lte=end_date)
        expenses = expenses.filter(expense_date__lte=end_date)

    customer_receipts = _total(receipts)
    supplier_paid = _total(supplier_payments)
    all_supplier_paid = _total(SupplierPayment.objects.filter(supplier_invoice__purchase_order__division_id__in=division_ids) if division_ids is not None else SupplierPayment.objects.all())
    operating_expenses = _total(expenses)
    cash_outflow = supplier_paid + operating_expenses
    return {
        "period": {"start_date": start_date.isoformat() if start_date else None,
            "end_date": end_date.isoformat() if end_date else None},
        "customer_receipts_total": str(customer_receipts),
        "supplier_payments_total": str(supplier_paid),
        "operating_expenses_total": str(operating_expenses),
        "cash_inflow_total": str(customer_receipts),
        "cash_outflow_total": str(cash_outflow),
        "net_cash_movement": str(customer_receipts - cash_outflow),
        "receivables_outstanding": str(orders.filter(balance_due__gt=0).aggregate(total=Sum("balance_due"))["total"] or Decimal("0.00")),
        "payables_outstanding": str((invoices.aggregate(total=Sum("total_amount"))["total"] or Decimal("0.00")) - all_supplier_paid),
        "customer_receipts_by_method": _by_method(receipts, "payment_method"),
        "supplier_payments_by_method": _by_method(supplier_payments, "method"),
        "operating_expenses_by_method": _by_method(expenses, "payment_method"),
    }
