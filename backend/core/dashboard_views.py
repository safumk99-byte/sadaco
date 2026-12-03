from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, Sum
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import (
    ApprovalRequest, DesignRecord, DesignRevision, Division, Enquiry, FollowUp,
    JobCard, Quotation, SalesOrder, StaffTask, ProductionStage,
)
from .permissions import IsActiveStaff, active_staff_profile, is_founder


class FounderDashboardFilterSerializer(serializers.Serializer):
    start_date = serializers.DateField(required=False)
    end_date = serializers.DateField(required=False)
    division = serializers.UUIDField(required=False)


class FounderDashboardView(APIView):
    permission_classes = [IsActiveStaff]

    def get(self, request):
        profile = active_staff_profile(request.user)
        if not is_founder(profile):
            raise PermissionDenied("The Founder Dashboard is available only to Founder.")

        filters = FounderDashboardFilterSerializer(data=request.query_params)
        filters.is_valid(raise_exception=True)
        values = filters.validated_data
        today = timezone.localdate()
        start_date = values.get("start_date", today.replace(day=1))
        end_date = values.get("end_date", today)
        if start_date > end_date:
            raise serializers.ValidationError({
                "start_date": "Start date must be on or before end date."
            })

        divisions = Division.objects.filter(is_active=True).order_by("name")
        division_id = values.get("division")
        if division_id:
            divisions = divisions.filter(pk=division_id)
            if not divisions.exists():
                raise serializers.ValidationError({
                    "division": "The selected active division was not found."
                })

        division_ids = list(divisions.values_list("pk", flat=True))
        enquiries = Enquiry.objects.filter(
            division_id__in=division_ids, enquiry_date__range=(start_date, end_date)
        )
        quotations = Quotation.objects.filter(
            division_id__in=division_ids, created_at__date__range=(start_date, end_date)
        )
        orders = SalesOrder.objects.filter(
            division_id__in=division_ids, order_date__range=(start_date, end_date)
        )
        active_orders = SalesOrder.objects.filter(
            division_id__in=division_ids
        ).exclude(status__in=[SalesOrder.Status.CLOSED, SalesOrder.Status.CANCELLED])
        overdue_orders = active_orders.filter(
            delivery_due_date__lt=today
        ).exclude(delivery_due_date__isnull=True)
        overdue_tasks = StaffTask.objects.filter(
            division_id__in=division_ids,
            deadline__lt=timezone.now(),
        ).exclude(status=StaffTask.Status.COMPLETED)

        order_value = orders.aggregate(value=Sum("grand_total"))["value"] or Decimal("0.00")
        month_start = today.replace(day=1)
        year_start = today.replace(month=1, day=1)

        def sales_value(queryset):
            return str(queryset.aggregate(value=Sum("grand_total"))["value"] or Decimal("0.00"))

        sales_today = SalesOrder.objects.filter(
            division_id__in=division_ids, order_date=today
        )
        sales_month = SalesOrder.objects.filter(
            division_id__in=division_ids, order_date__range=(month_start, today)
        )
        sales_year = SalesOrder.objects.filter(
            division_id__in=division_ids, order_date__range=(year_start, today)
        )
        delivery_due_orders = active_orders.filter(
            delivery_due_date__range=(start_date, end_date)
        )

        overview = {
            "sales_today": sales_value(sales_today),
            "sales_month": sales_value(sales_month),
            "sales_year": sales_value(sales_year),
            "enquiries": enquiries.count(),
            "quotations_created": quotations.count(),
            "quotations_pending_approval": quotations.filter(
                status=Quotation.Status.PENDING
            ).count(),
            "orders_created": orders.count(),
            "orders_confirmed": SalesOrder.objects.filter(
                division_id__in=division_ids,
                confirmed_at__date__range=(start_date, end_date),
            ).count(),
            "orders_completed": SalesOrder.objects.filter(
                division_id__in=division_ids,
                closed_at__date__range=(start_date, end_date),
            ).count(),
            "orders_delivery_due": delivery_due_orders.count(),
            "orders_open": active_orders.count(),
            "orders_delayed": overdue_orders.count(),
            "orders_due_today": active_orders.filter(delivery_due_date=today).count(),
            "order_value": str(order_value),
            "order_value_currency": "INR",
            "pending_approval_requests": ApprovalRequest.objects.filter(
                division_id__in=division_ids,
                status=ApprovalRequest.Status.PENDING,
            ).count(),
            "design_revisions_awaiting_review": DesignRevision.objects.filter(
                design_record__sales_order__division_id__in=division_ids,
                status="submitted",
            ).count(),
            "overdue_follow_ups": FollowUp.objects.filter(
                enquiry__division_id__in=division_ids,
                status=FollowUp.Status.OPEN,
                due_at__lt=timezone.now(),
            ).count(),
            "overdue_tasks": overdue_tasks.count(),
        }

        order_statuses = list(
            orders.values("status").annotate(count=Count("id")).order_by("status")
        )
        design_statuses = list(
            DesignRecord.objects.filter(
                sales_order__division_id__in=division_ids
            ).values("status").annotate(count=Count("id")).order_by("status")
        )
        production_statuses = list(
            ProductionStage.objects.filter(
                job_card__division_id__in=division_ids
            ).values("status").annotate(count=Count("id")).order_by("status")
        )
        task_statuses = list(
            StaffTask.objects.filter(
                division_id__in=division_ids
            ).values("status").annotate(count=Count("id")).order_by("status")
        )

        division_summary = []
        for division in divisions:
            division_orders = orders.filter(division=division)
            division_active_orders = active_orders.filter(division=division)
            division_summary.append({
                "id": str(division.pk),
                "name": division.name,
                "enquiries": enquiries.filter(division=division).count(),
                "quotations": quotations.filter(division=division).count(),
                "orders": division_orders.count(),
                "open_orders": division_active_orders.count(),
                "delayed_orders": division_active_orders.filter(
                    delivery_due_date__lt=today
                ).exclude(delivery_due_date__isnull=True).count(),
                "order_value": str(
                    division_orders.aggregate(value=Sum("grand_total"))["value"]
                    or Decimal("0.00")
                ),
            })

        return Response({
            "period": {"start_date": start_date.isoformat(), "end_date": end_date.isoformat()},
            "overview": overview,
            "orders_by_status": order_statuses,
            "designs_by_status": design_statuses,
            "production_stages_by_status": production_statuses,
            "tasks_by_status": task_statuses,
            "divisions": division_summary,
            "scope": "Phase 1 operational metrics. Inventory, accounts, payroll and profit metrics are excluded until their approved implementation phases.",
        })
