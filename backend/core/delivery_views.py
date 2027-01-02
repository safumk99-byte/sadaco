from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from .delivery_models import DeliveryJob
from .delivery_serializers import DeliveryCreateSerializer, DeliveryJobReadSerializer, DeliveryTransitionSerializer
from .delivery_services import create_delivery_job, transition_delivery
from .permissions import IsActiveStaff, active_staff_profile, permission_scope_dimensions


class DeliveryJobViewSet(viewsets.ModelViewSet):
    permission_classes = [IsActiveStaff]
    serializer_class = DeliveryJobReadSerializer
    http_method_names = ["get","post","head","options"]

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return DeliveryJob.objects.none()
        scope = permission_scope_dimensions(profile, "production.delivery.manage")
        qs = DeliveryJob.objects.select_related("division","sales_order","job_card","assigned_staff","created_by","evidence_file").prefetch_related("events__actor")
        if scope is not None:
            qs = qs.filter(
                Q(division_id__in=scope["division_ids"])
                | Q(job_card__department_id__in=scope["department_ids"])
            )
        status_filter = self.request.query_params.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter)
        return qs

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        profile = active_staff_profile(request.user)
        serializer = DeliveryCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            delivery = create_delivery_job(
                job_card_id=data["job_card"], delivery_address=data["delivery_address"],
                contact_name=data["contact_name"], contact_phone=data["contact_phone"],
                installation_required=data["installation_required"], actor=profile,
            )
        except DjangoValidationError as exc:
            detail = getattr(exc,"message_dict",None)
            if detail is None:
                detail = getattr(exc,"messages",[str(exc)])
            raise ValidationError(detail)
        return Response(self.get_serializer(delivery).data,status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="transition")
    @transaction.atomic
    def transition(self, request, pk=None):
        delivery = self.get_object()
        serializer = DeliveryTransitionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            delivery = transition_delivery(
                delivery_id=delivery.pk,new_status=data["status"],actor=active_staff_profile(request.user),
                notes=data.get("notes",""),scheduled_at=data.get("scheduled_at"),
                assigned_staff_id=data.get("assigned_staff"),
                customer_confirmation=data.get("customer_confirmation",""),
                evidence_file_id=data.get("evidence_file"),
            )
        except DjangoValidationError as exc:
            detail = getattr(exc,"message_dict",None)
            if detail is None:
                detail = getattr(exc,"messages",[str(exc)])
            raise ValidationError(detail)
        return Response(self.get_serializer(delivery).data)

    def update(self, request, *args, **kwargs):
        raise ValidationError({"detail":"Use the controlled delivery transition action."})

    def partial_update(self, request, *args, **kwargs):
        return self.update(request,*args,**kwargs)

    def destroy(self, request, *args, **kwargs):
        raise ValidationError({"detail":"Delivery records cannot be deleted."})
