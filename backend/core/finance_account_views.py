from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .finance_models import FinanceAccount
from .models import AuditEvent, Division
from .permissions import IsActiveStaff, active_staff_profile, is_founder, permission_scope_division_wide_ids


class FinanceAccountView(APIView):
    permission_classes = [IsActiveStaff]

    def get(self, request):
        profile = active_staff_profile(request.user)
        ids = permission_scope_division_wide_ids(profile, ("finance.cashbook.view", "finance.expense.record"))
        if ids == []:
            ids = permission_scope_division_wide_ids(profile, ("finance.expense.record",))
        if ids == []:
            raise PermissionDenied("Finance account access is not configured for your role.")
        rows = FinanceAccount.objects.select_related("division", "created_by")
        if ids is not None:
            rows = rows.filter(division_id__in=ids)
        division = request.query_params.get("division")
        if division:
            rows = rows.filter(division_id=division)
        return Response([{
            "id": str(row.pk), "division": str(row.division_id),
            "division_name": row.division.name, "account_type": row.account_type,
            "account_name": row.account_name, "opening_balance": str(row.opening_balance),
            "opening_date": row.opening_date.isoformat(), "is_active": row.is_active,
            "notes": row.notes,
        } for row in rows.order_by("division__name", "account_type")])

    @transaction.atomic
    def post(self, request):
        profile = active_staff_profile(request.user)
        if not is_founder(profile):
            raise PermissionDenied("Only Founder may configure finance opening accounts.")
        try:
            division = Division.objects.get(pk=request.data.get("division"), is_active=True)
        except (Division.DoesNotExist, ValueError, TypeError):
            raise ValidationError({"division": "Select an active division."})
        account_type = str(request.data.get("account_type", "")).strip()
        if account_type not in FinanceAccount.AccountType.values:
            raise ValidationError({"account_type": "Select Cash, Bank or UPI."})
        account_name = str(request.data.get("account_name", "")).strip()
        try:
            opening_balance = Decimal(str(request.data.get("opening_balance", "")))
        except (InvalidOperation, ValueError):
            raise ValidationError({"opening_balance": "Enter a valid opening balance."})
        try:
            opening_date = date.fromisoformat(str(request.data.get("opening_date", "")))
        except ValueError:
            raise ValidationError({"opening_date": "Enter a date in YYYY-MM-DD format."})
        account = FinanceAccount.objects.create(
            division=division, account_type=account_type, account_name=account_name,
            opening_balance=opening_balance, opening_date=opening_date,
            notes=str(request.data.get("notes", "")).strip(), created_by=profile,
        )
        AuditEvent.objects.create(
            actor=profile, entity_type="FinanceAccount", entity_id=account.pk,
            action="account_opened", after_data={
                "division_id": str(division.pk), "account_type": account_type,
                "account_name": account_name, "opening_balance": str(opening_balance),
                "opening_date": opening_date.isoformat(),
            },
        )
        return Response({"id": str(account.pk), "account_type": account_type,
                         "opening_balance": str(opening_balance)}, status=201)

    @transaction.atomic
    def patch(self, request):
        profile = active_staff_profile(request.user)
        if not is_founder(profile):
            raise PermissionDenied("Only Founder may amend finance opening balances.")
        try:
            account = FinanceAccount.objects.select_for_update().get(pk=request.data.get("id"))
        except (FinanceAccount.DoesNotExist, ValueError, TypeError):
            raise ValidationError({"id": "Select a valid finance account."})
        before = {
            "account_name": account.account_name, "opening_balance": str(account.opening_balance),
            "opening_date": account.opening_date.isoformat(), "is_active": account.is_active,
            "notes": account.notes,
        }
        if "account_name" in request.data:
            account.account_name = str(request.data["account_name"]).strip()
        if "opening_balance" in request.data:
            try:
                account.opening_balance = Decimal(str(request.data["opening_balance"]))
            except (InvalidOperation, ValueError):
                raise ValidationError({"opening_balance": "Enter a valid opening balance."})
        if "opening_date" in request.data:
            try:
                account.opening_date = date.fromisoformat(str(request.data["opening_date"]))
            except ValueError:
                raise ValidationError({"opening_date": "Enter a date in YYYY-MM-DD format."})
        if "is_active" in request.data:
            account.is_active = bool(request.data["is_active"])
        if "notes" in request.data:
            account.notes = str(request.data["notes"])
        account.save()
        after = {
            "account_name": account.account_name, "opening_balance": str(account.opening_balance),
            "opening_date": account.opening_date.isoformat(), "is_active": account.is_active,
            "notes": account.notes,
        }
        AuditEvent.objects.create(
            actor=profile, entity_type="FinanceAccount", entity_id=account.pk,
            action="account_configuration_changed", before_data=before, after_data=after,
        )
        return Response({"id": str(account.pk), **after})
