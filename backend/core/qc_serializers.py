from rest_framework import serializers

from .qc_models import QCInspection


class QCInspectionCreateSerializer(serializers.Serializer):
    job_card = serializers.UUIDField()
    checklist_results = serializers.JSONField()
    defects = serializers.ListField(child=serializers.DictField(), required=False, default=list)
    remarks = serializers.CharField(required=False, allow_blank=True)
    evidence_file = serializers.UUIDField(required=False, allow_null=True)
    reinspection_of = serializers.UUIDField(required=False, allow_null=True)
    inspected_at = serializers.DateTimeField(required=False)


class QCInspectionReadSerializer(serializers.ModelSerializer):
    job_number = serializers.CharField(source="job_card.job_number", read_only=True)
    inspector_name = serializers.CharField(source="inspector.display_name", read_only=True)
    reinspection_number = serializers.IntegerField(source="reinspection_of.inspection_number", read_only=True, allow_null=True)

    class Meta:
        model = QCInspection
        fields = ["id", "division", "job_card", "job_number", "inspection_number", "status",
            "checklist_results", "defects", "inspector", "inspector_name", "inspected_at",
            "remarks", "evidence_file", "reinspection_of", "reinspection_number", "created_at"]
        read_only_fields = fields
