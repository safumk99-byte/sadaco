from rest_framework import serializers

from .machine_models import MachineOperation, MachineRate


class MachineRateReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = MachineRate
        fields = ["id", "division", "machine_type", "rate_code", "material_name",
            "thickness_specification", "unit", "rate", "effective_from",
            "source_reference", "notes", "created_at"]
        read_only_fields = fields


class MachineOperationCreateSerializer(serializers.Serializer):
    job_card = serializers.UUIDField()
    operation_type = serializers.ChoiceField(choices=MachineOperation.OperationType.choices)
    duration_minutes = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=0, required=False)
    area_sq_ft = serializers.DecimalField(max_digits=14, decimal_places=4, min_value=0, required=False)
    material_name = serializers.CharField(max_length=160, required=False, allow_blank=True)
    thickness_specification = serializers.CharField(max_length=80, required=False, allow_blank=True)
    quantity = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=0, required=False, default=1)
    description = serializers.CharField(max_length=240, required=False, allow_blank=True)
    performed_at = serializers.DateTimeField(required=False)
    notes = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        op = attrs["operation_type"]
        if op in {MachineOperation.OperationType.LASER_CUTTING, MachineOperation.OperationType.LASER_ENGRAVING}:
            if not attrs.get("duration_minutes"):
                raise serializers.ValidationError({"duration_minutes": "Enter actual machine minutes."})
            if attrs.get("area_sq_ft") is not None:
                raise serializers.ValidationError({"area_sq_ft": "Laser operations are costed by minutes."})
        elif op == MachineOperation.OperationType.CNC:
            if not attrs.get("area_sq_ft"):
                raise serializers.ValidationError({"area_sq_ft": "Enter actual CNC area in square feet."})
            if attrs.get("duration_minutes") is not None:
                raise serializers.ValidationError({"duration_minutes": "CNC operations are costed by area."})
            if not attrs.get("material_name") or not attrs.get("thickness_specification"):
                raise serializers.ValidationError({"material_name": "Select the CNC material and thickness."})
        return attrs


class MachineOperationReadSerializer(serializers.ModelSerializer):
    job_number = serializers.CharField(source="job_card.job_number", read_only=True)
    rate_code = serializers.CharField(source="rate.rate_code", read_only=True)
    performed_by_name = serializers.CharField(source="performed_by.display_name", read_only=True, allow_null=True)

    class Meta:
        model = MachineOperation
        fields = ["id", "division", "job_card", "job_number", "rate", "rate_code",
            "operation_type", "description", "material_name_snapshot", "thickness_snapshot",
            "duration_minutes", "area_sq_ft", "quantity", "rate_snapshot",
            "rate_unit_snapshot", "total_cost", "performed_by", "performed_by_name",
            "performed_at", "notes", "created_at"]
        read_only_fields = fields
