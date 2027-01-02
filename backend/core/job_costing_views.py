from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .job_costing_models import JobLabourRate
from .permissions import IsActiveStaff, active_staff_profile, is_founder, permission_scope_division_wide_ids
from .models import AuditEvent, Division, StaffProfile, staff_has_division_access


class JobLabourRateView(APIView):
    permission_classes = [IsActiveStaff]

    def get(self, request):
        profile = active_staff_profile(request.user)
        if profile is None:
            raise PermissionDenied("An active staff profile is required.")
        if not is_founder(profile) and permission_scope_division_wide_ids(profile, "finance.cashbook.view") == []:
            raise PermissionDenied("Finance rate access is not configured for your role.")
        rows = JobLabourRate.objects.select_related("division", "staff", "created_by")
        if not is_founder(profile):
            ids = permission_scope_division_wide_ids(profile, "finance.cashbook.view")
            if ids is not None:
                rows = rows.filter(division_id__in=ids)
        return Response([{
            "id": str(row.pk), "division": str(row.division_id),
            "division_name": row.division.name,
            "staff": str(row.staff_id) if row.staff_id else None,
            "staff_name": row.staff.display_name if row.staff_id else None,
            "hourly_rate": str(row.hourly_rate), "effective_from": row.effective_from.isoformat(),
            "created_by": row.created_by.display_name, "notes": row.notes,
        } for row in rows.order_by("division__name", "staff__display_name", "-effective_from")])

    @transaction.atomic
    def post(self, request):
        profile = active_staff_profile(request.user)
        if not is_founder(profile):
            raise PermissionDenied("Only Founder may configure job labour rates.")
        if request.data.get("action") == "seed_supplied":
            try:
                division = Division.objects.get(pk=request.data.get("division"), is_active=True)
            except (Division.DoesNotExist, ValueError, TypeError):
                raise ValidationError({"division": "Select a valid active division."})
            try:
                effective_from = date.fromisoformat(str(request.data.get("effective_from") or timezone.localdate().isoformat()))
            except (TypeError, ValueError):
                raise ValidationError({"effective_from": "Enter an effective date in YYYY-MM-DD format."})
            try:
                productive_hours = Decimal(str(request.data.get("productive_hours_month", "214.5")))
            except (InvalidOperation, ValueError, TypeError):
                raise ValidationError({"productive_hours_month": "Enter a valid monthly productive-hours value."})
            if not productive_hours.is_finite() or productive_hours <= 0:
                raise ValidationError({"productive_hours_month": "Monthly productive hours must be greater than zero."})
            supplied = (
                ("Abdul Basith", Decimal("25000.00")),
                ("Muhaimin Kadungapuram", Decimal("15000.00")),
                ("Junaid Edayur", Decimal("11000.00")),
                ("Ashiq Wandoor", Decimal("10000.00")),
            )
            created, existing, skipped = [], [], []
            for display_name, monthly_salary in supplied:
                hourly_rate = (monthly_salary / productive_hours).quantize(Decimal("0.01"))
                staff = StaffProfile.objects.filter(
                    display_name__iexact=display_name, employment_status="active",
                ).first()
                if staff is None:
                    skipped.append({"employee": display_name, "reason": "active staff profile not found"})
                    continue
                if not staff_has_division_access(staff.pk, division.pk):
                    skipped.append({"employee": display_name, "reason": "employee is not assigned to this division"})
                    continue
                rate, was_created = JobLabourRate.objects.get_or_create(
                    division=division, staff=staff, effective_from=effective_from,
                    defaults={
                        "hourly_rate": hourly_rate,
                        "created_by": profile,
                        "notes": (
                            f"SADACO Final Requirements v2 supplied monthly salary ₹{monthly_salary}; "
                            f"hourly allocation uses {productive_hours} productive hours/month. "
                            "Seeded value is rounded to the two decimal places specified in the document."
                        ),
                    },
                )
                if was_created:
                    created.append({"employee": display_name, "monthly_salary": str(monthly_salary), "hourly_rate": str(rate.hourly_rate)})
                    AuditEvent.objects.create(
                        actor=profile, entity_type="JobLabourRate", entity_id=rate.pk,
                        action="seeded_from_srs", after_data={
                            "division_id": str(division.pk), "staff_id": str(staff.pk),
                            "monthly_salary": str(monthly_salary), "productive_hours_month": str(productive_hours),
                            "hourly_rate": str(rate.hourly_rate), "effective_from": effective_from.isoformat(),
                            "source": "SADACO Final Requirements v2",
                        },
                    )
                else:
                    existing.append(display_name)
            return Response({
                "division": str(division.pk), "effective_from": effective_from.isoformat(),
                "productive_hours_month": str(productive_hours), "created": created,
                "existing": existing, "skipped": skipped,
            }, status=status.HTTP_200_OK)
        try:
            division = Division.objects.get(pk=request.data.get("division"), is_active=True)
        except (Division.DoesNotExist, ValueError, TypeError):
            raise ValidationError({"division": "Select a valid active division."})
        staff_id = request.data.get("staff") or None
        staff = None
        if staff_id:
            try:
                staff = StaffProfile.objects.get(pk=staff_id, employment_status="active")
            except (StaffProfile.DoesNotExist, ValueError, TypeError):
                raise ValidationError({"staff": "Select a valid active employee."})
        try:
            hourly_rate = Decimal(str(request.data.get("hourly_rate", "")))
        except (InvalidOperation, ValueError):
            raise ValidationError({"hourly_rate": "Enter a valid hourly rate."})
        if not hourly_rate.is_finite():
            raise ValidationError({"hourly_rate": "Hourly rate must be a finite number."})
        if hourly_rate < 0:
            raise ValidationError({"hourly_rate": "Hourly rate cannot be negative."})
        try:
            effective_from = date.fromisoformat(str(request.data.get("effective_from", "")))
        except ValueError:
            raise ValidationError({"effective_from": "Enter an effective date in YYYY-MM-DD format."})
        rate = JobLabourRate.objects.create(
            division=division, staff=staff, hourly_rate=hourly_rate,
            effective_from=effective_from, created_by=profile,
            notes=str(request.data.get("notes", "")).strip(),
        )
        AuditEvent.objects.create(
            actor=profile, entity_type="JobLabourRate", entity_id=rate.pk,
            action="rate_created", after_data={
                "division_id": str(division.pk), "staff_id": str(staff.pk) if staff else None,
                "hourly_rate": str(hourly_rate), "effective_from": effective_from.isoformat(),
            },
        )
        return Response({
            "id": str(rate.pk), "division": str(division.pk),
            "staff": str(staff.pk) if staff else None,
            "hourly_rate": str(rate.hourly_rate), "effective_from": rate.effective_from.isoformat(),
        }, status=201)


class JobPricingCalculatorView(APIView):
    """Transparent quote calculator; it never persists or invents a selling price."""

    permission_classes = [IsActiveStaff]

    def post(self, request):
        profile = active_staff_profile(request.user)
        division_id = request.data.get("division")
        scope = permission_scope_division_wide_ids(profile, ("finance.cashbook.view",))
        if not (is_founder(profile) or (scope is not None and division_id and str(division_id) in {str(value) for value in scope})):
            raise PermissionDenied("Pricing calculations are restricted to authorized finance users.")

        def number(field, *, required=True, default=None):
            raw = request.data.get(field, default)
            if raw in (None, ""):
                if required:
                    raise ValidationError({field: "This value is required."})
                return None
            try:
                value = Decimal(str(raw))
            except (InvalidOperation, ValueError, TypeError):
                raise ValidationError({field: "Enter a valid number."})
            if not value.is_finite() or value < 0:
                raise ValidationError({field: "Enter a finite, non-negative number."})
            return value

        total_cost = number("total_cost")
        quantity = number("quantity", default="1")
        if quantity <= 0:
            raise ValidationError({"quantity": "Quantity must be greater than zero."})
        unit_cost = total_cost / quantity
        mode = str(request.data.get("pricing_mode", "")).strip()
        discount = number("discount_percentage", required=False, default="0") or Decimal("0")
        if discount > 100:
            raise ValidationError({"discount_percentage": "Discount cannot exceed 100%."})

        if mode == "fixed_profit":
            fixed_profit = number("fixed_profit_per_unit")
            base_price = unit_cost + fixed_profit
        elif mode == "percentage_markup":
            markup = number("markup_percentage")
            base_price = unit_cost * (Decimal("1") + markup / Decimal("100"))
        elif mode == "target_margin":
            margin = number("target_margin_percentage")
            if margin >= 100:
                raise ValidationError({"target_margin_percentage": "Target margin must be below 100%."})
            base_price = unit_cost / (Decimal("1") - margin / Decimal("100"))
        elif mode in {"manual", "wholesale", "retail", "bulk"}:
            base_price = number("entered_unit_price")
        else:
            raise ValidationError({"pricing_mode": "Choose fixed_profit, percentage_markup, target_margin, manual, wholesale, retail or bulk."})

        final_unit_price = base_price * (Decimal("1") - discount / Decimal("100"))
        revenue = final_unit_price * quantity
        profit = revenue - total_cost
        margin = (profit / revenue * Decimal("100")) if revenue > 0 else None
        markup_value = (profit / total_cost * Decimal("100")) if total_cost > 0 else None
        return Response({
            "currency": "INR", "pricing_mode": mode, "quantity": str(quantity),
            "total_cost": str(total_cost), "unit_cost": str(unit_cost),
            "base_unit_price": str(base_price), "discount_percentage": str(discount),
            "final_unit_price": str(final_unit_price), "total_revenue": str(revenue),
            "expected_profit": str(profit),
            "margin_percentage": str(margin) if margin is not None else None,
            "markup_percentage": str(markup_value) if markup_value is not None else None,
            "persisted": False,
            "note": "Calculation only. Verify actual costs, applicable tax and customer-approved price before recording a quotation.",
        })
