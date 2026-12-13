from django.core.exceptions import ValidationError
from django.db import transaction
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from .permissions import HasConfiguredRolePermission, active_staff_profile, has_permission, permission_scope_division_ids
from .site_visit_models import SiteVisit
from .site_visit_serializers import SiteVisitSerializer
from .site_visit_services import complete_site_visit, decide_site_visit, submit_site_visit_for_approval


class SiteVisitViewSet(viewsets.ModelViewSet):
    serializer_class = SiteVisitSerializer
    permission_classes = [HasConfiguredRolePermission]
    permission_codes = {
        "list": "interior.sitevisit.view", "retrieve": "interior.sitevisit.view",
        "create": "interior.sitevisit.record", "update": "interior.sitevisit.record",
        "partial_update": "interior.sitevisit.record", "destroy": "interior.sitevisit.record",
        "complete": "interior.sitevisit.record", "submit_for_approval": "interior.sitevisit.record",
        "decide": "interior.sitevisit.approve",
    }

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return SiteVisit.objects.none()
        queryset = SiteVisit.objects.select_related("division", "customer", "enquiry", "created_by", "approved_by").prefetch_related("evidence_files")
        division_ids = permission_scope_division_ids(profile, self.permission_codes.get(self.action))
        if division_ids is not None:
            queryset = queryset.filter(division_id__in=division_ids)
        return queryset

    def perform_create(self, serializer):
        profile = active_staff_profile(self.request.user)
        division_id = serializer.validated_data["division"].pk
        if not has_permission(profile, "interior.sitevisit.record", division_id=division_id):
            raise PermissionDenied("You cannot create site visits in this division.")
        visit = serializer.save(created_by=profile)
        from .models import AuditEvent
        AuditEvent.objects.create(actor=profile, entity_type="SiteVisit", entity_id=visit.pk,
            action="scheduled", after_data={"visit_reference": visit.visit_reference,
                "division_id": str(visit.division_id), "customer_id": str(visit.customer_id),
                "scheduled_at": visit.scheduled_at.isoformat()})

    def update(self, request, *args, **kwargs):
        visit = self.get_object()
        if visit.status != SiteVisit.Status.SCHEDULED:
            return Response({"status": "Only scheduled visits can be edited."}, status=status.HTTP_400_BAD_REQUEST)
        return super().update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        visit = self.get_object()
        if visit.status != SiteVisit.Status.SCHEDULED:
            return Response({"status": "Only scheduled visits can be deleted."}, status=status.HTTP_400_BAD_REQUEST)
        return super().destroy(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="complete")
    @transaction.atomic
    def complete(self, request, pk=None):
        visit = self.get_object()
        try:
            visit = complete_site_visit(
                visit_id=visit.pk, actor=active_staff_profile(request.user),
                visited_at=request.data.get("visited_at"),
                measurements=request.data.get("measurements"),
                visit_report=request.data.get("visit_report", ""),
                wall_space_condition=request.data.get("wall_space_condition", ""),
                lighting_conditions=request.data.get("lighting_conditions", ""),
                viewing_angle=request.data.get("viewing_angle", ""),
                design_notes=request.data.get("design_notes", ""),
                evidence_file_ids=request.data.get("evidence_file_ids", []),
            )
        except ValidationError as exc:
            return Response(exc.message_dict if hasattr(exc, "message_dict") else {"detail": exc.messages}, status=400)
        return Response(self.get_serializer(visit).data)

    @action(detail=True, methods=["post"], url_path="submit-for-approval")
    def submit_for_approval(self, request, pk=None):
        try:
            visit = submit_site_visit_for_approval(visit_id=self.get_object().pk, actor=active_staff_profile(request.user))
        except ValidationError as exc:
            return Response(exc.message_dict if hasattr(exc, "message_dict") else {"detail": exc.messages}, status=400)
        return Response(self.get_serializer(visit).data)

    @action(detail=True, methods=["post"], url_path="decide")
    def decide(self, request, pk=None):
        try:
            visit = decide_site_visit(visit_id=self.get_object().pk,
                actor=active_staff_profile(request.user),
                approve=request.data.get("approve") is True,
                note=request.data.get("note", ""))
        except ValidationError as exc:
            return Response(exc.message_dict if hasattr(exc, "message_dict") else {"detail": exc.messages}, status=400)
        return Response(self.get_serializer(visit).data)
