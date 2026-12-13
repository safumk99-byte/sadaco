from datetime import date
from decimal import Decimal, InvalidOperation

from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .job_costing_models import JobLabourRate
from .permissions import IsActiveStaff, active_staff_profile, is_founder, permission_scope_division_ids
from .models import AuditEvent, Division, StaffProfile


class JobLabourRateView(APIView):
    permission_classes = [IsActiveStaff]

    def get(self, request):
        profile = active_staff_profile(request.user)
        if profile is None:
            raise PermissionDenied("An active staff profile is required.")
        if not is_founder(profile) and permission_scope_division_ids(profile, "finance.cashbook.view") == []:
            raise PermissionDenied("Finance rate access is not configured for your role.")
        rows = JobLabourRate.objects.select_related("division", "staff", "created_by")
        if not is_founder(profile):
            ids = permission_scope_division_ids(profile, "finance.cashbook.view")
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

    def post(self, request):
        profile = active_staff_profile(request.user)
        if not is_founder(profile):
            raise PermissionDenied("Only Founder may configure job labour rates.")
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
