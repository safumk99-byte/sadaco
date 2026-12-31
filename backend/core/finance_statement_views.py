from datetime import date
from decimal import Decimal

from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Customer, PaymentRecord, SalesOrder
from .permissions import IsActiveStaff, active_staff_profile, permission_scope_division_wide_ids
from .purchasing_models import Supplier, SupplierInvoice, SupplierPayment


def _finance_division_scope(profile):
    ids = permission_scope_division_wide_ids(profile, ("finance.cashbook.view", "finance.expense.record"))
    if ids == []:
        ids = permission_scope_division_wide_ids(profile, ("finance.expense.record",))
    if ids == []:
        raise PermissionDenied("Finance account statement access is not configured for your role.")
    return ids


def _statement_dates(request):
    date_from = request.query_params.get("date_from")
    date_to = request.query_params.get("date_to")
    try:
        start = date.fromisoformat(date_from) if date_from else None
        end = date.fromisoformat(date_to) if date_to else None
    except ValueError:
        raise ValidationError({"date": "Use YYYY-MM-DD for statement date filters."})
    if start and end and end < start:
        raise ValidationError({"date_to": "To date must be on or after From date."})
    return start, end


def _statement_response(*, account, account_type, transactions, date_from, date_to):
    transactions.sort(key=lambda row: (row["date"], row["created_at"], row["id"]))
    balance_delta = (lambda row: row["credit"] - row["debit"]) if account_type == "supplier" else (lambda row: row["debit"] - row["credit"])
    brought_forward = sum(
        (balance_delta(row) for row in transactions if date_from and row["date"] < date_from),
        Decimal("0.00"),
    ) if date_from else Decimal("0.00")
    in_period = [
        row for row in transactions
        if (date_from is None or row["date"] >= date_from)
        and (date_to is None or row["date"] <= date_to)
    ]
    running = brought_forward
    output = []
    for row in in_period:
        running += balance_delta(row)
        output.append({
            "date": row["date"].isoformat(),
            "transaction_type": row["transaction_type"],
            "reference": row["reference"],
            "description": row["description"],
            "division_id": row["division_id"],
            "division_name": row["division_name"],
            "debit": str(row["debit"]),
            "credit": str(row["credit"]),
            "balance": str(running),
        })
    return {
        "account_type": account_type,
        "account": account,
        "opening_balance": None,
        "opening_balance_status": "not_configured",
        "brought_forward_balance": str(brought_forward),
        "brought_forward_basis": "recorded_transactions_before_date_from" if date_from else "no_date_from",
        "period_debits": str(sum((row["debit"] for row in in_period), Decimal("0.00"))),
        "period_credits": str(sum((row["credit"] for row in in_period), Decimal("0.00"))),
        "closing_balance": str(running),
        "date_from": date_from.isoformat() if date_from else None,
        "date_to": date_to.isoformat() if date_to else None,
        "transaction_count": len(output),
        "transactions": output,
        "note": "Balances are derived only from recorded orders/invoices and receipts/payments. No unconfigured opening balance is assumed.",
    }


class FinanceStatementOptionsView(APIView):
    permission_classes = [IsActiveStaff]

    def get(self, request):
        profile = active_staff_profile(request.user)
        division_ids = _finance_division_scope(profile)
        division_id = request.query_params.get("division")
        if division_id and division_ids is not None and str(division_id) not in {str(value) for value in division_ids}:
            raise PermissionDenied("You do not have finance access to this division.")
        orders = SalesOrder.objects.exclude(status=SalesOrder.Status.CANCELLED)
        invoices = SupplierInvoice.objects.select_related("supplier")
        if division_ids is not None:
            orders = orders.filter(division_id__in=division_ids)
            invoices = invoices.filter(purchase_order__division_id__in=division_ids)
        if division_id:
            orders = orders.filter(division_id=division_id)
            invoices = invoices.filter(purchase_order__division_id=division_id)
        customers = Customer.objects.filter(orders__in=orders).distinct().order_by("display_name")
        suppliers = Supplier.objects.filter(invoices__in=invoices).distinct().order_by("name")
        return Response({
            "customers": [{
                "id": str(row.pk), "customer_code": row.customer_code,
                "display_name": row.display_name,
            } for row in customers],
            "suppliers": [{
                "id": str(row.pk), "supplier_code": row.supplier_code,
                "name": row.name,
            } for row in suppliers],
        })


class CustomerAccountStatementView(APIView):
    permission_classes = [IsActiveStaff]

    def get(self, request):
        profile = active_staff_profile(request.user)
        division_ids = _finance_division_scope(profile)
        customer_id = request.query_params.get("customer")
        if not customer_id:
            raise ValidationError({"customer": "Select a customer."})
        customer = Customer.objects.filter(pk=customer_id).first()
        if customer is None:
            raise ValidationError({"customer": "Customer not found."})
        division_id = request.query_params.get("division")
        orders = SalesOrder.objects.filter(customer=customer).exclude(status=SalesOrder.Status.CANCELLED).select_related("division")
        if division_ids is not None:
            orders = orders.filter(division_id__in=division_ids)
        if division_id:
            if division_ids is not None and str(division_id) not in {str(value) for value in division_ids}:
                raise PermissionDenied("You do not have finance access to this division.")
            orders = orders.filter(division_id=division_id)
        start, end = _statement_dates(request)
        order_rows = list(orders)
        order_ids = [order.pk for order in order_rows]
        payments = PaymentRecord.objects.filter(sales_order_id__in=order_ids).select_related("sales_order__division")
        transactions = []
        for order in order_rows:
            transactions.append({
                "id": str(order.pk), "date": order.order_date,
                "created_at": order.created_at.isoformat(), "transaction_type": "sales_order",
                "reference": order.order_number, "description": "Sales order",
                "division_id": str(order.division_id), "division_name": order.division.name,
                "debit": order.grand_total, "credit": Decimal("0.00"),
            })
        for payment in payments:
            transactions.append({
                "id": str(payment.pk), "date": payment.recorded_at.date(),
                "created_at": payment.recorded_at.isoformat(), "transaction_type": "receipt",
                "reference": payment.sales_order.order_number,
                "description": f"{payment.get_payment_type_display()} received ({payment.get_payment_method_display()})",
                "division_id": str(payment.sales_order.division_id),
                "division_name": payment.sales_order.division.name,
                "debit": Decimal("0.00"), "credit": payment.amount,
            })
        return Response(_statement_response(
            account={
                "id": str(customer.pk), "code": customer.customer_code,
                "name": customer.display_name, "mobile": customer.mobile,
            },
            account_type="customer", transactions=transactions,
            date_from=start, date_to=end,
        ))


class SupplierAccountStatementView(APIView):
    permission_classes = [IsActiveStaff]

    def get(self, request):
        profile = active_staff_profile(request.user)
        division_ids = _finance_division_scope(profile)
        supplier_id = request.query_params.get("supplier")
        if not supplier_id:
            raise ValidationError({"supplier": "Select a supplier."})
        supplier = Supplier.objects.filter(pk=supplier_id).first()
        if supplier is None:
            raise ValidationError({"supplier": "Supplier not found."})
        division_id = request.query_params.get("division")
        invoices = SupplierInvoice.objects.filter(supplier=supplier).select_related(
            "supplier", "purchase_order__division"
        )
        if division_ids is not None:
            invoices = invoices.filter(purchase_order__division_id__in=division_ids)
        if division_id:
            if division_ids is not None and str(division_id) not in {str(value) for value in division_ids}:
                raise PermissionDenied("You do not have finance access to this division.")
            invoices = invoices.filter(purchase_order__division_id=division_id)
        start, end = _statement_dates(request)
        invoice_rows = list(invoices)
        invoice_ids = [invoice.pk for invoice in invoice_rows]
        payments = SupplierPayment.objects.filter(supplier_invoice_id__in=invoice_ids).select_related(
            "supplier_invoice__purchase_order__division"
        )
        transactions = []
        for invoice in invoice_rows:
            division = invoice.purchase_order.division
            transactions.append({
                "id": str(invoice.pk), "date": invoice.invoice_date,
                "created_at": invoice.created_at.isoformat(), "transaction_type": "supplier_invoice",
                "reference": invoice.invoice_number, "description": "Supplier invoice",
                "division_id": str(division.pk), "division_name": division.name,
                "debit": Decimal("0.00"), "credit": invoice.total_amount,
            })
        for payment in payments:
            invoice = payment.supplier_invoice
            division = invoice.purchase_order.division
            transactions.append({
                "id": str(payment.pk), "date": payment.payment_date,
                "created_at": payment.created_at.isoformat(), "transaction_type": "payment",
                "reference": payment.reference or invoice.invoice_number,
                "description": "Supplier payment",
                "division_id": str(division.pk), "division_name": division.name,
                "debit": payment.amount, "credit": Decimal("0.00"),
            })
        return Response(_statement_response(
            account={
                "id": str(supplier.pk), "code": supplier.supplier_code,
                "name": supplier.name, "phone": supplier.phone,
            },
            account_type="supplier", transactions=transactions,
            date_from=start, date_to=end,
        ))
