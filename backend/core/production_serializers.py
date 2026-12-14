from rest_framework import serializers
from django.db.models import Sum

from decimal import Decimal

from .inventory_models import StockMovement
from .models import Department, JobCard, JobCardMaterialLine, ProductionStage, ProductionUpdate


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
    site_visit = serializers.SerializerMethodField()
    approved_design_files = serializers.SerializerMethodField()

    def get_approved_design_files(self, obj):
        revision = obj.approved_design_revision
        if revision.status != "approved" or not revision.locked_at:
            return []
        return [{"id": str(item.pk), "original_name": item.original_name, "mime_type": item.mime_type}
                for item in revision.files.all()]

    def get_site_visit(self, obj):
        visit = getattr(getattr(obj.sales_order, "quotation", None), "site_visit", None)
        if visit is None:
            return None
        return {
            "id": str(visit.pk),
            "visit_reference": visit.visit_reference,
            "status": visit.status,
            "visited_at": visit.visited_at.isoformat() if visit.visited_at else None,
            "site_address": visit.site_address,
            "measurements": visit.measurements,
            "wall_space_condition": visit.wall_space_condition,
            "lighting_conditions": visit.lighting_conditions,
            "viewing_angle": visit.viewing_angle,
            "design_notes": visit.design_notes,
            "visit_report": visit.visit_report,
        }

    class Meta:
        model = JobCard
        fields = [
            "id", "job_number", "sales_order", "approved_design_revision", "approved_design_files", "site_visit",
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
    issued_quantity = serializers.SerializerMethodField()
    recorded_wastage_quantity = serializers.SerializerMethodField()
    reusable_offcut_quantity = serializers.SerializerMethodField()
    unallocated_issue_quantity = serializers.SerializerMethodField()
    issue_reconciliation_status = serializers.SerializerMethodField()
    issue_unit_rate = serializers.SerializerMethodField()
    actual_consumption_cost = serializers.SerializerMethodField()
    recorded_wastage_cost = serializers.SerializerMethodField()
    reusable_offcut_credit = serializers.SerializerMethodField()
    unallocated_issue_value = serializers.SerializerMethodField()

    def _source_issue(self, obj):
        return obj.source_issue if obj.source_issue_id else None

    def _derived_issue_quantity(self, obj, movement_type):
        issue = self._source_issue(obj)
        if issue is None:
            return None
        return StockMovement.objects.filter(
            source_issue=issue,
            movement_type=movement_type,
            reversal_of__isnull=True,
            reversed_by__isnull=True,
        ).aggregate(total=Sum("quantity"))["total"] or Decimal("0")

    def get_issued_quantity(self, obj):
        issue = self._source_issue(obj)
        return str(issue.quantity) if issue else None

    def get_recorded_wastage_quantity(self, obj):
        value = self._derived_issue_quantity(obj, StockMovement.MovementType.WASTAGE)
        return str(value) if value is not None else None

    def get_reusable_offcut_quantity(self, obj):
        value = self._derived_issue_quantity(obj, StockMovement.MovementType.OFFCUT_RETURN)
        return str(value) if value is not None else None

    def get_unallocated_issue_quantity(self, obj):
        issue = self._source_issue(obj)
        if issue is None or obj.actual_quantity is None:
            return None
        wastage = self._derived_issue_quantity(obj, StockMovement.MovementType.WASTAGE) or Decimal("0")
        offcuts = self._derived_issue_quantity(obj, StockMovement.MovementType.OFFCUT_RETURN) or Decimal("0")
        return str(issue.quantity - obj.actual_quantity - wastage - offcuts)

    def get_issue_reconciliation_status(self, obj):
        issue = self._source_issue(obj)
        if issue is None:
            return "not_linked"
        if obj.actual_quantity is None:
            return "awaiting_actual"
        remaining = Decimal(self.get_unallocated_issue_quantity(obj))
        if remaining < 0:
            return "over_allocated"
        return "balanced" if remaining == 0 else "remaining"

    def get_issue_unit_rate(self, obj):
        issue = self._source_issue(obj)
        return str(issue.unit_rate) if issue and issue.unit_rate is not None else None

    def _issue_value(self, obj, quantity):
        issue = self._source_issue(obj)
        if issue is None or issue.unit_rate is None or quantity is None:
            return None
        return str((Decimal(str(quantity)) * issue.unit_rate).quantize(Decimal("0.0001")))

    def get_actual_consumption_cost(self, obj):
        return self._issue_value(obj, obj.actual_quantity)

    def get_recorded_wastage_cost(self, obj):
        quantity = self._derived_issue_quantity(obj, StockMovement.MovementType.WASTAGE)
        return self._issue_value(obj, quantity)

    def get_reusable_offcut_credit(self, obj):
        quantity = self._derived_issue_quantity(obj, StockMovement.MovementType.OFFCUT_RETURN)
        return self._issue_value(obj, quantity)

    def get_unallocated_issue_value(self, obj):
        quantity = self.get_unallocated_issue_quantity(obj)
        return self._issue_value(obj, quantity)

    class Meta:
        model = JobCardMaterialLine
        fields = [
            "id", "job_card", "line_number", "material_name", "brand", "specification",
            "colour_or_variant", "inventory_material", "source_issue", "unit",
            "planned_quantity", "actual_quantity", "estimated_area_sq_ft",
            "actual_area_sq_ft", "sheets_used", "layout_notes",
            "issued_quantity", "recorded_wastage_quantity", "reusable_offcut_quantity",
            "unallocated_issue_quantity", "issue_reconciliation_status",
            "issue_unit_rate", "actual_consumption_cost", "recorded_wastage_cost",
            "reusable_offcut_credit", "unallocated_issue_value",
            "notes", "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "job_card", "issued_quantity", "recorded_wastage_quantity",
            "reusable_offcut_quantity", "unallocated_issue_quantity",
            "issue_reconciliation_status", "issue_unit_rate",
            "actual_consumption_cost", "recorded_wastage_cost",
            "reusable_offcut_credit", "unallocated_issue_value",
            "created_at", "updated_at",
        ]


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
