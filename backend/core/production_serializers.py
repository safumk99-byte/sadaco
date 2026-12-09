from rest_framework import serializers

from .models import Department, JobCard, ProductionStage, ProductionUpdate


class ProductionUpdateReadSerializer(serializers.ModelSerializer):
    staff_name = serializers.CharField(source="staff.display_name", read_only=True)

    class Meta:
        model = ProductionUpdate
        fields = ["id", "staff", "staff_name", "status", "note", "evidence_file", "recorded_at"]
        read_only_fields = fields


class ProductionStageSerializer(serializers.ModelSerializer):
    assigned_to_name = serializers.CharField(source="assigned_to.display_name", read_only=True)
    updates = ProductionUpdateReadSerializer(many=True, read_only=True)

    class Meta:
        model = ProductionStage
        fields = [
            "id", "job_card", "stage_code", "stage_name", "sequence_number",
            "status", "planned_start", "expected_completion", "actual_start",
            "actual_completion", "assigned_to", "assigned_to_name", "remarks",
            "updates", "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "job_card", "stage_code", "stage_name", "sequence_number",
            "status", "actual_start", "actual_completion", "assigned_to",
            "remarks", "created_at", "updated_at",
        ]


class JobCardSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", read_only=True)
    stages = ProductionStageSerializer(many=True, read_only=True)

    class Meta:
        model = JobCard
        fields = [
            "id", "job_number", "sales_order", "approved_design_revision",
            "division", "department", "department_name", "status", "planned_start", "planned_completion",
            "actual_start", "actual_completion", "requirements", "notes",
            "stages", "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "status", "actual_start", "actual_completion",
            "stages", "created_at", "updated_at",
        ]


class JobCardCreateSerializer(serializers.ModelSerializer):
    department = serializers.PrimaryKeyRelatedField(
        queryset=Department.objects.filter(is_active=True), required=True
    )

    class Meta:
        model = JobCard
        fields = [
            "id", "job_number", "sales_order", "approved_design_revision",
            "division", "department", "planned_start", "planned_completion", "requirements", "notes",
        ]
        read_only_fields = ["id"]


class ProductionStageAssignmentSerializer(serializers.Serializer):
    assigned_to = serializers.UUIDField()
    expected_completion = serializers.DateTimeField(required=False, allow_null=True)
    remarks = serializers.CharField(required=False, allow_blank=True)


class ProductionProgressSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=ProductionStage.Status.choices)
    note = serializers.CharField(required=False, allow_blank=True, max_length=10000)
    evidence_file = serializers.UUIDField(required=False, allow_null=True)


from .models import JobCardMaterialLine, WorkTimeEntry


class JobCardMaterialLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = JobCardMaterialLine
        fields = [
            "id", "job_card", "line_number", "material_name", "brand", "specification",
            "colour_or_variant", "inventory_material", "source_issue", "unit",
            "planned_quantity", "actual_quantity", "estimated_area_sq_ft",
            "actual_area_sq_ft", "sheets_used", "layout_notes",
            "notes", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "job_card", "created_at", "updated_at"]


class WorkTimeEntrySerializer(serializers.ModelSerializer):
    staff_name = serializers.CharField(source="staff.display_name", read_only=True)
    duration_seconds = serializers.IntegerField(read_only=True)

    class Meta:
        model = WorkTimeEntry
        fields = [
            "id", "staff", "staff_name", "job_card", "production_stage",
            "started_at", "ended_at", "duration_seconds", "work_description",
            "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "staff", "staff_name", "started_at", "ended_at",
            "duration_seconds", "created_at", "updated_at",
        ]


from .models import StaffTask, TaskUpdate


class TaskUpdateReadSerializer(serializers.ModelSerializer):
    reported_by_name = serializers.CharField(source="reported_by.display_name", read_only=True)

    class Meta:
        model = TaskUpdate
        fields = ["id", "update_type", "note", "evidence_file", "reported_by", "reported_by_name", "recorded_at"]
        read_only_fields = fields


class StaffTaskSerializer(serializers.ModelSerializer):
    assigned_to_name = serializers.CharField(source="assigned_to.display_name", read_only=True)
    assigned_by_name = serializers.CharField(source="assigned_by.display_name", read_only=True)
    updates = TaskUpdateReadSerializer(many=True, read_only=True)

    class Meta:
        model = StaffTask
        fields = [
            "id", "task_number", "division", "sales_order", "job_card",
            "production_stage", "assigned_to", "assigned_to_name",
            "assigned_by", "assigned_by_name", "title", "description",
            "priority", "assigned_at", "deadline", "status", "completed_at",
            "updates", "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "assigned_by", "assigned_at", "status", "completed_at",
            "updates", "created_at", "updated_at",
        ]


class TaskUpdateSubmissionSerializer(serializers.Serializer):
    update_type = serializers.ChoiceField(choices=TaskUpdate.UpdateType.choices)
    note = serializers.CharField(required=False, allow_blank=True, max_length=10000)
    evidence_file = serializers.UUIDField(required=False, allow_null=True)
