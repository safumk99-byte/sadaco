from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q
from rest_framework import status, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from .permissions import IsActiveStaff, active_staff_profile, permission_scope_dimensions
from .qc_models import QCInspection
from .qc_serializers import QCInspectionCreateSerializer, QCInspectionReadSerializer
from .qc_services import record_qc_inspection


class QCInspectionViewSet(viewsets.ModelViewSet):
    permission_classes = [IsActiveStaff]
    serializer_class = QCInspectionReadSerializer
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return QCInspection.objects.none()
        scope = permission_scope_dimensions(profile, "production.qc.inspect")
        qs = QCInspection.objects.select_related("division", "job_card", "inspector", "evidence_file", "reinspection_of")
        if scope is not None:
            qs = qs.filter(
                Q(division_id__in=scope["division_ids"])
                | Q(job_card__department_id__in=scope["department_ids"])
            )
        job_card = self.request.query_params.get("job_card")
        if job_card:
            qs = qs.filter(job_card_id=job_card)
        return qs

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        profile = active_staff_profile(request.user)
        serializer = QCInspectionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            inspection = record_qc_inspection(
                job_card_id=data["job_card"], checklist_results=data["checklist_results"],
                defects=data.get("defects", []), actor=profile,
                remarks=data.get("remarks", ""), evidence_file_id=data.get("evidence_file"),
                reinspection_of_id=data.get("reinspection_of"), inspected_at=data.get("inspected_at"),
            )
        except DjangoValidationError as exc:
            detail = getattr(exc, "message_dict", None)
            if detail is None:
                detail = getattr(exc, "messages", [str(exc)])
            raise ValidationError(detail)
        return Response(self.get_serializer(inspection).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        raise ValidationError({"detail": "QC inspections are immutable; create a re-inspection."})

    def partial_update(self, request, *args, **kwargs):
        return self.update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        raise ValidationError({"detail": "QC inspection history cannot be deleted."})
