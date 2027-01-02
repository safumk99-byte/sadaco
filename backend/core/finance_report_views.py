from datetime import date
from decimal import Decimal

from django.db.models import F, Q, Sum
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from rest_framework.views import APIView

from .finance_models import ExpenseRecord
from .models import Department, DepartmentRevenueAllocation, Division, JobCard, PaymentRecord, SalesOrder
from .job_costing_services import calculate_job_cost
from .permissions import IsActiveStaff, active_staff_profile, permission_scope_division_wide_ids
from .purchasing_models import SupplierInvoice, SupplierPayment


class FinanceReportsView(APIView):
    permission_classes = [IsActiveStaff]

    def get(self,request):
        profile=active_staff_profile(request.user)
        ids=permission_scope_division_wide_ids(profile,("finance.cashbook.view","finance.expense.record"))
        if ids == []:
            ids=permission_scope_division_wide_ids(profile,("finance.expense.record",))
        if ids == []:
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Finance reporting access is not configured for your role.")

        orders=SalesOrder.objects.exclude(status=SalesOrder.Status.CANCELLED)
        receipts=PaymentRecord.objects.select_related("sales_order")
        expenses=ExpenseRecord.objects.filter(Q(approval_required=False) | Q(approvals__decision="approved")).distinct()
        invoices=SupplierInvoice.objects.select_related("purchase_order","supplier").prefetch_related("payments")
        supplier_payments=SupplierPayment.objects.select_related("supplier_invoice","supplier_invoice__purchase_order")
        if ids is not None:
            orders=orders.filter(division_id__in=ids)
            receipts=receipts.filter(sales_order__division_id__in=ids)
            expenses=expenses.filter(division_id__in=ids)
            invoices=invoices.filter(purchase_order__division_id__in=ids)
            supplier_payments=supplier_payments.filter(supplier_invoice__purchase_order__division_id__in=ids)
        division=request.query_params.get("division")
        if division:
            orders=orders.filter(division_id=division)
            receipts=receipts.filter(sales_order__division_id=division)
            expenses=expenses.filter(division_id=division)
            invoices=invoices.filter(purchase_order__division_id=division)
            supplier_payments=supplier_payments.filter(supplier_invoice__purchase_order__division_id=division)
        date_from=request.query_params.get("date_from")
        date_to=request.query_params.get("date_to")
        def parse_report_date(name, value):
            if not value:
                return None
            try:
                parsed = date.fromisoformat(value)
            except (TypeError, ValueError):
                raise ValidationError({name: "Use a valid date in YYYY-MM-DD format."})
            if parsed.isoformat() != value:
                raise ValidationError({name: "Use a valid date in YYYY-MM-DD format."})
            return parsed
        parsed_from = parse_report_date("date_from", date_from)
        parsed_to = parse_report_date("date_to", date_to)
        if parsed_from and parsed_to and parsed_from > parsed_to:
            raise ValidationError({"date_to": "Must be on or after date_from."})
        if date_from:
            orders=orders.filter(order_date__gte=date_from)
            receipts=receipts.filter(recorded_at__date__gte=date_from)
            expenses=expenses.filter(expense_date__gte=date_from)
            invoices=invoices.filter(invoice_date__gte=date_from)
            supplier_payments=supplier_payments.filter(payment_date__gte=date_from)
        if date_to:
            orders=orders.filter(order_date__lte=date_to)
            receipts=receipts.filter(recorded_at__date__lte=date_to)
            expenses=expenses.filter(expense_date__lte=date_to)
            invoices=invoices.filter(invoice_date__lte=date_to)
            supplier_payments=supplier_payments.filter(payment_date__lte=date_to)

        sales_total=orders.aggregate(total=Sum("grand_total"))["total"] or Decimal("0")
        receivables=orders.filter(balance_due__gt=0).aggregate(total=Sum("balance_due"))["total"] or Decimal("0")
        receipts_total=receipts.aggregate(total=Sum("amount"))["total"] or Decimal("0")
        expenses_total=expenses.aggregate(total=Sum("amount"))["total"] or Decimal("0")
        supplier_payments_total=supplier_payments.aggregate(total=Sum("amount"))["total"] or Decimal("0")
        supplier_payables=Decimal("0")
        for invoice in invoices:
            supplier_payables += invoice.total_amount - sum((payment.amount for payment in invoice.payments.all()),Decimal("0"))

        order_ids = set(orders.values_list("pk", flat=True))
        job_cards = list(JobCard.objects.filter(sales_order_id__in=order_ids).select_related("sales_order", "division"))
        job_cost_rows = [(job, calculate_job_cost(job)) for job in job_cards]
        covered_order_ids = {job.sales_order_id for job, _ in job_cost_rows}
        job_cost_complete = bool(order_ids) and covered_order_ids == order_ids and all(
            result["complete"] for _, result in job_cost_rows
        )
        job_cost_total = sum(
            (result["actual_cost"] for _, result in job_cost_rows),
            Decimal("0"),
        ) if job_cost_complete else None
        gross_profit = sales_total - job_cost_total if job_cost_total is not None else None

        def period_summary(monthly=False):
            buckets = {}
            sources = [
                (orders, "order_date", "sales", "grand_total"),
                (receipts, "recorded_at", "receipts", "amount"),
                (expenses, "expense_date", "expenses", "amount"),
                (supplier_payments, "payment_date", "supplier_payments", "amount"),
            ]
            for queryset, field, key, amount_field in sources:
                for row in queryset.values(field, amount_field).iterator():
                    period_value = row[field]
                    if hasattr(period_value, "date"):
                        period_value = period_value.date()
                    bucket_key = period_value.strftime("%Y-%m") if monthly else period_value.isoformat()
                    item = buckets.setdefault(bucket_key, {
                        "sales": Decimal("0"), "receipts": Decimal("0"),
                        "expenses": Decimal("0"), "supplier_payments": Decimal("0"),
                    })
                    item[key] += row[amount_field] or Decimal("0")
            output = []
            for bucket_key in sorted(buckets):
                item = buckets[bucket_key]
                item["net_cash_movement"] = item["receipts"] - item["expenses"] - item["supplier_payments"]
                output.append({"period": bucket_key, **{key: str(value) for key, value in item.items()}})
            return output

        daily_summary = period_summary(monthly=False)
        monthly_summary = period_summary(monthly=True)

        division_rows=[]
        divisions=Division.objects.filter(pk__in=ids) if ids is not None else Division.objects.all()
        if division:
            divisions=divisions.filter(pk=division)
        for item in divisions.order_by("name"):
            scoped_orders = orders.filter(division=item)
            scoped_order_ids = set(scoped_orders.values_list("pk", flat=True))
            scoped_jobs = [(job, result) for job, result in job_cost_rows if job.division_id == item.pk]
            covered_scoped_order_ids = {job.sales_order_id for job, _ in scoped_jobs}
            scoped_cost_complete = bool(scoped_order_ids) and covered_scoped_order_ids == scoped_order_ids and all(
                result["complete"] for _, result in scoped_jobs
            )
            scoped_job_cost_total = (
                sum((result["actual_cost"] for _, result in scoped_jobs), Decimal("0"))
                if scoped_cost_complete else None
            )
            scoped_sales_total = scoped_orders.aggregate(total=Sum("grand_total"))["total"] or Decimal("0")
            division_rows.append({
                "division_id": str(item.pk),
                "division_name": item.name,
                "sales_total": str(scoped_sales_total),
                "customer_receivables": str(scoped_orders.filter(balance_due__gt=0).aggregate(total=Sum("balance_due"))["total"] or Decimal("0")),
                "expenses": str(expenses.filter(division=item).aggregate(total=Sum("amount"))["total"] or Decimal("0")),
                "supplier_payments": str(supplier_payments.filter(supplier_invoice__purchase_order__division=item).aggregate(total=Sum("amount"))["total"] or Decimal("0")),
                "job_cost_total": str(scoped_job_cost_total) if scoped_job_cost_total is not None else None,
                "gross_profit": str(scoped_sales_total - scoped_job_cost_total) if scoped_job_cost_total is not None else None,
                "job_cost_coverage": {
                    "orders": len(scoped_order_ids),
                    "orders_with_job_cards": len(covered_scoped_order_ids),
                    "job_cards": len(scoped_jobs),
                    "jobs_with_complete_costs": sum(1 for _, result in scoped_jobs if result["complete"]),
                },
                "profit_status": "gross_profit_ready_net_profit_pending" if scoped_job_cost_total is not None else "pending_job_costing_integration",
                "net_profit": None,
            })

        # Department revenue is recognized only from the latest Founder-approved
        # allocation revision for each order. Missing allocations remain explicit.
        allocated_revenue = {}
        allocated_order_ids = set()
        allocated_order_ids_by_department = {}
        allocation_revisions = {}
        for order in orders.select_related("division"):
            latest = DepartmentRevenueAllocation.objects.filter(
                sales_order=order
            ).order_by("-revision").values_list("revision", flat=True).first()
            if latest is None:
                continue
            allocation_revisions[order.pk] = latest
            allocated_order_ids.add(order.pk)
            for line in DepartmentRevenueAllocation.objects.filter(
                sales_order=order, revision=latest
            ).select_related("department"):
                key = line.department_id
                allocated_revenue[key] = allocated_revenue.get(key, Decimal("0.00")) + line.amount
                allocated_order_ids_by_department.setdefault(key, set()).add(order.pk)
        unallocated_order_count = len(order_ids - allocated_order_ids)
        relevant_divisions = Division.objects.filter(pk__in=ids) if ids is not None else Division.objects.all()
        if division:
            relevant_divisions = relevant_divisions.filter(pk=division)
        department_rows = []
        department_ids = set(allocated_revenue)
        department_ids.update(job.department_id for job, _ in job_cost_rows if job.department_id)
        department_ids.update(
            Department.objects.filter(
                division__in=relevant_divisions, is_active=True
            ).values_list("pk", flat=True)
        )
        for department in Department.objects.filter(
            division__in=relevant_divisions, is_active=True
        ).filter(pk__in=department_ids).select_related("division").order_by("division__name", "name"):
            dept_jobs = [(job, result) for job, result in job_cost_rows if job.department_id == department.pk]
            allocated_dept_order_ids = allocated_order_ids_by_department.get(department.pk, set())
            dept_job_order_ids = {job.sales_order_id for job, _ in dept_jobs}
            dept_cost_complete = (
                bool(allocated_dept_order_ids)
                and allocated_dept_order_ids == dept_job_order_ids
                and bool(dept_jobs)
                and all(result["complete"] for _, result in dept_jobs)
            )
            dept_cost_total = sum((result["actual_cost"] for _, result in dept_jobs), Decimal("0.00")) if dept_cost_complete else None
            dept_revenue = allocated_revenue.get(department.pk, Decimal("0.00"))
            division_unallocated_orders = orders.filter(division=department.division).exclude(pk__in=allocated_order_ids).count()
            allocation_complete = division_unallocated_orders == 0
            department_rows.append({
                "department_id": str(department.pk),
                "department_name": department.name,
                "division_id": str(department.division_id),
                "division_name": department.division.name,
                "allocated_revenue": str(dept_revenue),
                "job_cost_total": str(dept_cost_total) if dept_cost_total is not None else None,
                "gross_profit": str(dept_revenue - dept_cost_total) if allocation_complete and dept_cost_total is not None else None,
                "allocation_status": "complete" if allocation_complete else "pending_allocation",
                "unallocated_orders": division_unallocated_orders,
                "job_cost_status": "complete" if dept_cost_total is not None else "pending_job_costing",
                "job_cards": len(dept_jobs),
            })

        return Response({
            "accounting_basis":"accrual",
            "report_type":"management_profitability",
            "profit_recognition_status":"partially_configured",
            "net_profit_status":"blocked_by_unconfigured_accounting_policies",
            "net_profit_blockers":[
                {"code":"expense_classification","status":"unconfigured","detail":"Expense categories are free text and have no approved operating/direct/overhead classification."},
                {"code":"overhead_allocation","status":"unconfigured","detail":"No approved overhead pool, allocation driver or effective-dated rate is configured."},
                {"code":"salary_non_duplication","status":"policy_required","detail":"Salary expense must be recognized once; job labour snapshots are cost attribution only."},
                {"code":"inventory_accrual_recognition","status":"policy_required","detail":"GRN, supplier invoice, stock issue and payment recognition need an approved accrual policy to avoid duplicate cost recognition."},
                {"code":"tax_revenue_basis","status":"unconfigured","detail":"Tax-inclusive versus tax-exclusive revenue recognition basis is not configured."}
            ],
            "overhead_allocation_status":"unconfigured",
            "expense_classification_status":"unconfigured",
            "sales_total":str(sales_total),
            "customer_receivables":str(receivables),
            "supplier_payables":str(supplier_payables),
            "customer_receipts":str(receipts_total),
            "operating_expenses":str(expenses_total),
            "supplier_payments":str(supplier_payments_total),
            "net_cash_movement":str(receipts_total-expenses_total-supplier_payments_total),
            "job_cost_total":str(job_cost_total) if job_cost_total is not None else None,
            "job_cost_coverage":{
                "orders":len(order_ids),
                "orders_with_job_cards":len(covered_order_ids),
                "job_cards":len(job_cost_rows),
                "jobs_with_complete_costs":sum(1 for _, result in job_cost_rows if result["complete"]),
            },
            "gross_profit":str(gross_profit) if gross_profit is not None else None,
            "net_profit":None,
            "profit_status":"gross_profit_ready_net_profit_pending" if gross_profit is not None else "pending_job_costing_integration",
            "profit_note":"Gross profit is reported only when every in-period order has job cards and every job has complete material, labour, machine and additional cost capture. Net profit remains pending until all overhead and operating-cost allocations are verified; salary is not double-counted.",
            "division_summary":division_rows,
            "department_profitability":department_rows,
            "department_profitability_status":"pending_allocation" if unallocated_order_count else "allocation_complete_pending_costs",
            "unallocated_orders":unallocated_order_count,
            "daily_summary":daily_summary,
            "monthly_summary":monthly_summary,
        })
