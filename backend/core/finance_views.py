from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .finance_models import ExpenseApproval, ExpenseRecord, FinanceAccount
from .finance_services import record_expense, decide_expense
from .finance_serializers import ExpenseCreateSerializer, ExpenseReadSerializer, PaymentReadSerializer
from .models import AuditEvent, PaymentRecord
from .purchasing_models import SupplierPayment
from .permissions import IsActiveStaff, active_staff_profile, is_founder, permission_scope_division_wide_ids


class ExpenseRecordViewSet(viewsets.ModelViewSet):
    permission_classes = [IsActiveStaff]
    serializer_class = ExpenseReadSerializer
    http_method_names = ["get","post","head","options"]

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return ExpenseRecord.objects.none()
        ids = permission_scope_division_wide_ids(profile,("finance.cashbook.view","finance.expense.record"))
        if ids == []:
            ids = permission_scope_division_wide_ids(profile,("finance.expense.record",))
        queryset = ExpenseRecord.objects.select_related("division","supplier","sales_order","created_by")
        if ids is not None:
            queryset = queryset.filter(division_id__in=ids)
        division = self.request.query_params.get("division")
        if division:
            queryset = queryset.filter(division_id=division)
        date_from = self.request.query_params.get("date_from")
        date_to = self.request.query_params.get("date_to")
        if date_from:
            queryset = queryset.filter(expense_date__gte=date_from)
        if date_to:
            queryset = queryset.filter(expense_date__lte=date_to)
        return queryset

    @transaction.atomic
    def create(self,request,*args,**kwargs):
        profile = active_staff_profile(request.user)
        expense_scope = permission_scope_division_wide_ids(profile,"finance.expense.record")
        if not is_founder(profile) and expense_scope == []:
            raise ValidationError({"permission":"Expense recording permission is not configured for your role."})
        serializer = ExpenseCreateSerializer(
            data=request.data,context={"request":request,"profile":profile,"is_founder":is_founder(profile)}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        division = data["division"]
        if not is_founder(profile) and expense_scope is not None and division.pk not in expense_scope:
            raise ValidationError({"division":"You cannot record expenses for this division."})
        try:
            expense = record_expense(
                division_id=division.pk, expense_date=data.get("expense_date"),
                category=data["category"], description=data["description"], amount=data["amount"],
                payment_method=data["payment_method"], reference=data.get("reference",""),
                supplier_id=data["supplier"].pk if data.get("supplier") else None,
                sales_order_id=data["sales_order"].pk if data.get("sales_order") else None,
                notes=data.get("notes",""), actor=profile,
            )
        except DjangoValidationError as exc:
            detail = getattr(exc,"message_dict",None) or getattr(exc,"messages",[str(exc)])
            raise ValidationError(detail)
        return Response(self.get_serializer(expense).data,status=status.HTTP_201_CREATED)

    @action(detail=True,methods=["post"],url_path="approval")
    @transaction.atomic
    def approval(self,request,pk=None):
        expense=self.get_object()
        profile=active_staff_profile(request.user)
        if not is_founder(profile):
            raise ValidationError({"permission":"Only Founder may approve or reject expenses."})
        decision=request.data.get("decision")
        if decision not in {"approved","rejected"}:
            raise ValidationError({"decision":"Choose approved or rejected."})
        reason=str(request.data.get("reason","")).strip()
        try:
            decide_expense(expense_id=expense.pk,actor=profile,approve=decision=="approved",reason=reason)
        except DjangoValidationError as exc:
            detail=getattr(exc,"message_dict",None) or getattr(exc,"messages",[str(exc)])
            raise ValidationError(detail)
        expense.refresh_from_db()
        return Response(self.get_serializer(expense).data)

    def update(self,request,*args,**kwargs):
        raise ValidationError({"detail":"Expense records are immutable; record a correcting entry instead."})

    def partial_update(self,request,*args,**kwargs):
        return self.update(request,*args,**kwargs)

    def destroy(self,request,*args,**kwargs):
        raise ValidationError({"detail":"Expense records cannot be deleted."})


class CashbookView(APIView):
    permission_classes = [IsActiveStaff]

    def get(self,request):
        profile = active_staff_profile(request.user)
        ids = permission_scope_division_wide_ids(profile,"finance.cashbook.view")
        if ids == []:
            ids = permission_scope_division_wide_ids(profile,"finance.expense.record")
        if ids == []:
            raise ValidationError({"permission":"Cashbook access is not configured for your role."})
        payments = PaymentRecord.objects.select_related("sales_order","sales_order__division","recorded_by")
        expenses = ExpenseRecord.objects.select_related("division","created_by","supplier").filter(Q(approval_required=False)|Q(approvals__decision="approved")).distinct()
        supplier_payments = SupplierPayment.objects.select_related("supplier_invoice","supplier_invoice__purchase_order","supplier_invoice__supplier","recorded_by")
        if ids is not None:
            payments = payments.filter(sales_order__division_id__in=ids)
            expenses = expenses.filter(division_id__in=ids)
            supplier_payments = supplier_payments.filter(supplier_invoice__purchase_order__division_id__in=ids)
        division = request.query_params.get("division")
        if division:
            payments = payments.filter(sales_order__division_id=division)
            expenses = expenses.filter(division_id=division)
            supplier_payments = supplier_payments.filter(supplier_invoice__purchase_order__division_id=division)
        # Keep unfiltered-by-period querysets for point-in-time account balances.
        balance_payments = payments
        balance_expenses = expenses
        balance_supplier_payments = supplier_payments
        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")
        for qs_name, qs in (("payments",payments),("expenses",expenses)):
            if date_from:
                if qs_name == "payments":
                    payments = qs.filter(recorded_at__date__gte=date_from)
                elif qs_name == "expenses":
                    expenses = qs.filter(expense_date__gte=date_from)
            if date_to:
                if qs_name == "payments":
                    payments = payments.filter(recorded_at__date__lte=date_to)
                elif qs_name == "expenses":
                    expenses = expenses.filter(expense_date__lte=date_to)
        if date_from:
            supplier_payments = supplier_payments.filter(payment_date__gte=date_from)
        if date_to:
            supplier_payments = supplier_payments.filter(payment_date__lte=date_to)
        payment_total = payments.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        expense_total = expenses.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        supplier_payment_total = supplier_payments.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        payment_by_method = {row["payment_method"]:str(row["total"]) for row in payments.values("payment_method").annotate(total=Sum("amount"))}
        expense_by_method = {row["payment_method"]:str(row["total"]) for row in expenses.values("payment_method").annotate(total=Sum("amount"))}
        supplier_payment_by_method = {row["method"]:str(row["total"]) for row in supplier_payments.values("method").annotate(total=Sum("amount"))}
        as_of_date = date.fromisoformat(date_to) if date_to else timezone.localdate()
        accounts = FinanceAccount.objects.filter(is_active=True)
        if ids is not None:
            accounts = accounts.filter(division_id__in=ids)
        if division:
            accounts = accounts.filter(division_id=division)
        account_balances = []
        for account in accounts.select_related("division").order_by("division__name", "account_type"):
            start_date = account.opening_date
            account_receipts = balance_payments.filter(
                sales_order__division_id=account.division_id,
                payment_method=account.account_type,
                recorded_at__date__gte=start_date,
                recorded_at__date__lte=as_of_date,
            ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
            account_expenses = balance_expenses.filter(
                division_id=account.division_id,
                payment_method=account.account_type,
                expense_date__gte=start_date,
                expense_date__lte=as_of_date,
            ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
            account_supplier_payments = balance_supplier_payments.filter(
                supplier_invoice__purchase_order__division_id=account.division_id,
                method=account.account_type,
                payment_date__gte=start_date,
                payment_date__lte=as_of_date,
            ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
            current_balance = account.opening_balance + account_receipts - account_expenses - account_supplier_payments
            account_balances.append({
                "id": str(account.pk), "division": str(account.division_id),
                "division_name": account.division.name, "account_type": account.account_type,
                "account_name": account.account_name, "opening_balance": str(account.opening_balance),
                "opening_date": start_date.isoformat(), "as_of_date": as_of_date.isoformat(),
                "receipts_since_opening": str(account_receipts),
                "expenses_since_opening": str(account_expenses),
                "supplier_payments_since_opening": str(account_supplier_payments),
                "balance": str(current_balance),
            })
        entries = []
        for item in payments[:500]:
            entries.append({
                "id":str(item.pk),"entry_type":"receipt","date":item.recorded_at.isoformat(),
                "division":str(item.sales_order.division_id),"division_name":item.sales_order.division.name,
                "reference":item.sales_order.order_number,"description":item.get_payment_type_display()+" received",
                "amount":str(item.amount),"payment_method":item.payment_method,
                "recorded_by":item.recorded_by.display_name,
            })
        for item in supplier_payments[:500]:
            order = item.supplier_invoice.purchase_order
            entries.append({
                "id":str(item.pk),"entry_type":"supplier_payment","date":item.payment_date.isoformat(),
                "division":str(order.division_id),"division_name":order.division.name,
                "reference":item.reference or item.supplier_invoice.invoice_number,
                "description":"Supplier payment — "+item.supplier_invoice.supplier.name,
                "amount":str(item.amount),"payment_method":item.method,
                "recorded_by":item.recorded_by.display_name,
            })
        for item in expenses[:500]:
            entries.append({
                "id":str(item.pk),"entry_type":"expense","date":item.expense_date.isoformat(),
                "division":str(item.division_id),"division_name":item.division.name,
                "reference":item.reference,"description":item.category+" — "+item.description,
                "amount":str(item.amount),"payment_method":item.payment_method,
                "recorded_by":item.created_by.display_name,
            })
        entries.sort(key=lambda row:row["date"],reverse=True)
        return Response({
            "accounting_basis":"cash",
            "report_type":"cashbook",
            "receipts_total":str(payment_total),"expenses_total":str(expense_total),
            "supplier_payments_total":str(supplier_payment_total),
            "outflows_total":str(expense_total+supplier_payment_total),
            "net_cash_movement":str(payment_total-expense_total-supplier_payment_total),
            "receipts_by_method":payment_by_method,"expenses_by_method":expense_by_method,
            "supplier_payments_by_method":supplier_payment_by_method,
            "receipt_count":payments.count(),"expense_count":expenses.count(),
            "supplier_payment_count":supplier_payments.count(),
            "account_balances":account_balances,
            "account_balance_status":"configured" if account_balances else "opening_accounts_not_configured",
            "entries":entries[:500],
            "note":"Account balances use Founder-configured opening balances plus recorded receipts less recorded expenses and supplier payments from each account opening date. Transfers, bank fees and unrecorded transactions are not included; this is not yet a complete double-entry general ledger."
        })
