from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from .machine_models import MachineOperation, MachineRate
from .machine_serializers import (
    MachineOperationCreateSerializer, MachineOperationReadSerializer, MachineRateReadSerializer,
)
from .machine_services import record_machine_operation, seed_supplied_machine_rates
from .models import AuditEvent
from .permissions import IsActiveStaff, active_staff_profile, is_founder, permission_scope_division_wide_ids, permission_scope_dimensions


def _machine_scope(queryset, profile, *, job_linked=False):
    scope = permission_scope_dimensions(profile, "production.machine.record")
    if scope is None:
        return queryset
    if job_linked:
        from django.db.models import Q
        return queryset.filter(
            Q(division_id__in=scope["division_ids"])
            | Q(job_card__department_id__in=scope["department_ids"])
        )
    # Machine rates are division-level configuration, not department-owned.
    division_ids = permission_scope_division_wide_ids(profile, "production.machine.record")
    if division_ids is None:
        return queryset
    return queryset.filter(division_id__in=division_ids)


class MachineRateViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsActiveStaff]
    serializer_class = MachineRateReadSerializer

    @action(detail=False, methods=["post"], url_path="seed-supplied")
    @transaction.atomic
    def seed_supplied(self, request):
        profile = active_staff_profile(request.user)
        if not is_founder(profile):
            raise PermissionDenied("Only the Founder can load supplied machine rates.")
        division_id = request.data.get("division")
        if not division_id:
            raise ValidationError({"division": "Select a division."})
        try:
            result = seed_supplied_machine_rates(division_id=division_id, actor=profile)
        except DjangoValidationError as exc:
            detail = getattr(exc, "message_dict", None)
            if detail is None:
                detail = getattr(exc, "messages", [str(exc)])
            raise ValidationError(detail)
        return Response(result, status=status.HTTP_200_OK)

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return MachineRate.objects.none()
        return _machine_scope(MachineRate.objects.select_related("division", "created_by"), profile)


class MachineOperationViewSet(viewsets.ModelViewSet):
    permission_classes = [IsActiveStaff]
    serializer_class = MachineOperationReadSerializer
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return MachineOperation.objects.none()
        qs = MachineOperation.objects.select_related("division", "job_card", "rate", "performed_by")
        return _machine_scope(qs, profile, job_linked=True)

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        profile = active_staff_profile(request.user)
        serializer = MachineOperationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            operation = record_machine_operation(
                job_card_id=data["job_card"], operation_type=data["operation_type"],
                duration_minutes=data.get("duration_minutes"), area_sq_ft=data.get("area_sq_ft"),
                quantity=data.get("quantity", 1), material_name=data.get("material_name", ""),
                thickness_specification=data.get("thickness_specification", ""), description=data.get("description", ""),
                performed_by=profile, performed_at=data.get("performed_at"),
                notes=data.get("notes", ""), actor=profile,
            )
        except DjangoValidationError as exc:
            detail = getattr(exc, "message_dict", None)
            if detail is None:
                detail = getattr(exc, "messages", [str(exc)])
            raise ValidationError(detail)
        return Response(self.get_serializer(operation).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        raise ValidationError({"detail": "Machine operation cost records are immutable."})

    def partial_update(self, request, *args, **kwargs):
        return self.update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        raise ValidationError({"detail": "Machine operation cost records cannot be deleted."})
