from rest_framework import serializers

from .site_visit_models import SiteVisit


class SiteVisitSerializer(serializers.ModelSerializer):
    evidence_file_ids = serializers.SerializerMethodField()

    class Meta:
        model = SiteVisit
        fields = (
            "id", "division", "customer", "enquiry", "visit_reference",
            "scheduled_at", "visited_at", "site_address", "measurements",
            "wall_space_condition", "lighting_conditions", "viewing_angle",
            "design_notes", "visit_report", "evidence_file_ids", "status",
            "created_by", "approved_by", "approved_at", "approval_note",
            "created_at", "updated_at",
        )
        read_only_fields = (
            "id", "visited_at", "measurements", "wall_space_condition",
            "lighting_conditions", "viewing_angle", "design_notes",
            "visit_report", "evidence_file_ids", "status", "created_by",
            "approved_by", "approved_at", "approval_note", "created_at", "updated_at",
        )

    def get_evidence_file_ids(self, obj):
        return [str(value) for value in obj.evidence_files.values_list("pk", flat=True)]
