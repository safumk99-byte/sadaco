from rest_framework import serializers

from .machine_schedule_models import MachineAsset, MachineSchedule


class MachineAssetSerializer(serializers.ModelSerializer):
    division_name = serializers.CharField(source="division.name", read_only=True)

    class Meta:
        model = MachineAsset
        fields = ["id", "division", "division_name", "asset_code", "name", "machine_type",
                  "status", "location", "notes", "is_active", "created_at", "updated_at"]
        read_only_fields = ["id", "division_name", "created_at", "updated_at"]


class MachineScheduleCreateSerializer(serializers.Serializer):
    machine = serializers.UUIDField()
    job_card = serializers.UUIDField()
    production_stage = serializers.UUIDField()
    cutting_file = serializers.UUIDField()
    assigned_to = serializers.UUIDField()
    scheduled_start = serializers.DateTimeField()
    scheduled_end = serializers.DateTimeField()
    notes = serializers.CharField(required=False, allow_blank=True)


class MachineScheduleActionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["start", "hold", "resume", "complete", "cancel"])
    downtime_minutes = serializers.IntegerField(min_value=0, required=False, default=0)
    downtime_reason = serializers.CharField(required=False, allow_blank=True)
    waste_quantity = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=0, required=False, allow_null=True)
    waste_unit = serializers.CharField(max_length=30, required=False, allow_blank=True)
    waste_reason = serializers.CharField(required=False, allow_blank=True)
    completion_evidence = serializers.UUIDField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True)


class MachineScheduleReadSerializer(serializers.ModelSerializer):
    machine_name = serializers.CharField(source="machine.name", read_only=True)
    machine_code = serializers.CharField(source="machine.asset_code", read_only=True)
    job_number = serializers.CharField(source="job_card.job_number", read_only=True)
    stage_name = serializers.CharField(source="production_stage.stage_name", read_only=True)
    operator_name = serializers.CharField(source="assigned_to.display_name", read_only=True)
    cutting_file_name = serializers.CharField(source="cutting_file.original_name", read_only=True)
    evidence_file_name = serializers.CharField(source="completion_evidence.original_name", read_only=True, allow_null=True)

    class Meta:
        model = MachineSchedule
        fields = ["id", "machine", "machine_name", "machine_code", "job_card", "job_number",
                  "production_stage", "stage_name", "approved_design_revision", "cutting_file",
                  "cutting_file_name", "assigned_to", "operator_name", "scheduled_start",
                  "scheduled_end", "actual_start", "actual_end", "status", "downtime_minutes",
                  "downtime_reason", "waste_quantity", "waste_unit", "waste_reason",
                  "completion_evidence", "evidence_file_name", "notes", "created_at", "updated_at"]
        read_only_fields = fields
