from decimal import Decimal

from django.db.models import Case, DecimalField, Exists, F, OuterRef, Q, Subquery, Sum, Value, When
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework import serializers

from .inventory_models import InventoryMaterial, MaterialRate, OffcutRecord, StockMovement
from .models import JobCard, SalesOrder, StaffProfile


class InventoryMaterialSerializer(serializers.ModelSerializer):
    current_stock = serializers.SerializerMethodField()
    purchase_rate = serializers.SerializerMethodField()
    retail_rate = serializers.SerializerMethodField()
    stock_value = serializers.SerializerMethodField()
    sheet_area_sq_ft = serializers.SerializerMethodField()
    purchase_rate_per_sq_ft = serializers.SerializerMethodField()
    retail_rate_per_sq_ft = serializers.SerializerMethodField()
    valuation_complete = serializers.SerializerMethodField()
    low_stock = serializers.SerializerMethodField()

    class Meta:
        model = InventoryMaterial
        fields = [
            "id", "division", "material_code", "name", "category", "brand",
            "thickness_specification", "variant_colour", "unit",
            "sheet_width_mm", "sheet_height_mm", "minimum_stock",
            "storage_location", "is_active", "notes", "current_stock",
            "purchase_rate", "retail_rate", "sheet_area_sq_ft", "purchase_rate_per_sq_ft",
            "retail_rate_per_sq_ft", "stock_value",
            "valuation_complete", "low_stock", "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "current_stock", "purchase_rate", "retail_rate",
            "stock_value", "valuation_complete", "low_stock",
            "created_at", "updated_at",
        ]

    def get_current_stock(self, obj):
        return getattr(obj, "ledger_balance", Decimal("0"))

    def get_purchase_rate(self, obj):
        return getattr(obj, "effective_purchase_rate", None)

    def get_retail_rate(self, obj):
        return getattr(obj, "effective_retail_rate", None)

    def get_sheet_area_sq_ft(self, obj):
        if not obj.sheet_width_mm or not obj.sheet_height_mm:
            return None
        area = (obj.sheet_width_mm * obj.sheet_height_mm) / Decimal("92903.04")
        return str(area.quantize(Decimal("0.0001")))

    def _rate_per_sq_ft(self, obj, rate):
        area_text = self.get_sheet_area_sq_ft(obj)
        if area_text is None or rate is None:
            return None
        return str((Decimal(str(rate)) / Decimal(area_text)).quantize(Decimal("0.0001")))

    def get_purchase_rate_per_sq_ft(self, obj):
        return self._rate_per_sq_ft(obj, self.get_purchase_rate(obj))

    def get_retail_rate_per_sq_ft(self, obj):
        return self._rate_per_sq_ft(obj, self.get_retail_rate(obj))

    def get_stock_value(self, obj):
        if not self.get_valuation_complete(obj):
            return None
        return str(getattr(obj, "ledger_value", Decimal("0")) or Decimal("0"))

    def get_valuation_complete(self, obj):
        if hasattr(obj, "has_unpriced_movements"):
            return not obj.has_unpriced_movements
        return not obj.stock_movements.filter(unit_rate__isnull=True).exists()

    def get_low_stock(self, obj):
        balance = getattr(obj, "ledger_balance", Decimal("0"))
        return obj.minimum_stock is not None and balance <= obj.minimum_stock

    def validate(self, attrs):
        division = attrs.get("division", getattr(self.instance, "division", None))
        if self.instance and division and division.pk != self.instance.division_id:
            raise serializers.ValidationError({"division": "A material cannot be moved to another division."})
        if division and not division.is_active:
            raise serializers.ValidationError({"division": "Inactive divisions cannot receive new material records."})
        return attrs


class MaterialRateSerializer(serializers.ModelSerializer):
    material_code = serializers.CharField(source="material.material_code", read_only=True)
    material_name = serializers.CharField(source="material.name", read_only=True)
    created_by_name = serializers.CharField(source="created_by.display_name", read_only=True)

    class Meta:
        model = MaterialRate
        fields = [
            "id", "material", "material_code", "material_name", "rate_type",
            "rate", "effective_from", "source_reference", "notes",
            "created_by", "created_by_name", "created_at",
        ]
        read_only_fields = ["id", "created_by", "created_by_name", "created_at"]


class StockMovementReadSerializer(serializers.ModelSerializer):
    material_code = serializers.CharField(source="material.material_code", read_only=True)
    material_name = serializers.CharField(source="material.name", read_only=True)
    job_number = serializers.CharField(source="job_card.job_number", read_only=True, allow_null=True)
    order_number = serializers.CharField(source="sales_order.order_number", read_only=True, allow_null=True)
    employee_name = serializers.CharField(source="employee.display_name", read_only=True, allow_null=True)
    created_by_name = serializers.CharField(source="created_by.display_name", read_only=True)

    class Meta:
        model = StockMovement
        fields = [
            "id", "division", "material", "material_code", "material_name",
            "movement_type", "direction", "quantity", "unit_rate",
            "movement_date", "job_card", "job_number", "sales_order",
            "order_number", "purchase_order_line", "supplier_invoice", "goods_receipt_note", "employee", "employee_name", "offcut",
            "source_issue", "reference", "reason", "created_by", "created_by_name",
            "created_at", "reversal_of",
        ]
        read_only_fields = fields


class StockMovementCreateSerializer(serializers.Serializer):
    material = serializers.PrimaryKeyRelatedField(queryset=InventoryMaterial.objects.filter(is_active=True))
    movement_type = serializers.ChoiceField(choices=[
        StockMovement.MovementType.OPENING,
        StockMovement.MovementType.JOB_ISSUE,
        StockMovement.MovementType.RETURN,
        StockMovement.MovementType.WASTAGE,
        StockMovement.MovementType.ADJUSTMENT_IN,
        StockMovement.MovementType.ADJUSTMENT_OUT,
        StockMovement.MovementType.CLOSING_IN,
        StockMovement.MovementType.CLOSING_OUT,
    ])
    quantity = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0.001"))
    movement_date = serializers.DateField(required=False)
    job_card = serializers.PrimaryKeyRelatedField(queryset=JobCard.objects.all(), required=False, allow_null=True)
    sales_order = serializers.PrimaryKeyRelatedField(queryset=SalesOrder.objects.all(), required=False, allow_null=True)
    employee = serializers.PrimaryKeyRelatedField(queryset=StaffProfile.objects.filter(employment_status="active"), required=False, allow_null=True)
    unit_rate = serializers.DecimalField(max_digits=14, decimal_places=4, min_value=Decimal("0"), required=False, allow_null=True)
    reference = serializers.CharField(max_length=180, required=False, allow_blank=True)
    reason = serializers.CharField(required=False, allow_blank=True)
    source_issue = serializers.PrimaryKeyRelatedField(queryset=StockMovement.objects.filter(movement_type=StockMovement.MovementType.JOB_ISSUE, direction=StockMovement.Direction.OUT), required=False, allow_null=True)

    def validate(self, attrs):
        kind = attrs["movement_type"]
        if kind == StockMovement.MovementType.JOB_ISSUE and not attrs.get("job_card"):
            raise serializers.ValidationError({"job_card": "Select the job card receiving the material."})
        if kind == StockMovement.MovementType.WASTAGE and not attrs.get("source_issue"):
            raise serializers.ValidationError({"source_issue": "Select the exact JOB_ISSUE for this wastage."})
        if kind == StockMovement.MovementType.WASTAGE and not attrs.get("job_card"):
            raise serializers.ValidationError({"job_card": "Wastage must be recorded against the source job card."})
        if kind not in {StockMovement.MovementType.PURCHASE_RECEIPT, StockMovement.MovementType.OPENING} and attrs.get("unit_rate") is not None:
            raise serializers.ValidationError({"unit_rate": "Rates are taken from effective-dated history for this movement type."})
        job = attrs.get("job_card")
        order = attrs.get("sales_order")
        material = attrs["material"]
        if job and job.division_id != material.division_id:
            raise serializers.ValidationError({"job_card": "Job card and material must belong to the same division."})
        if order and order.division_id != material.division_id:
            raise serializers.ValidationError({"sales_order": "Sales order and material must belong to the same division."})
        if job and order and job.sales_order_id != order.pk:
            raise serializers.ValidationError({"sales_order": "Sales order must match the selected job card."})
        source = attrs.get("source_issue")
        if source and (source.material_id != material.pk or (job and source.job_card_id != job.pk)):
            raise serializers.ValidationError({"source_issue": "Source issue must match the selected material and job."})
        return attrs


class OffcutRecordSerializer(serializers.ModelSerializer):
    material_code = serializers.CharField(source="material.material_code", read_only=True)
    material_name = serializers.CharField(source="material.name", read_only=True)
    source_job_number = serializers.CharField(source="source_job_card.job_number", read_only=True, allow_null=True)

    class Meta:
        model = OffcutRecord
        fields = [
            "id", "division", "material", "material_code", "material_name",
            "offcut_code", "width_mm", "height_mm", "usable_area_sq_mm",
            "quantity", "unit_rate_snapshot", "storage_location",
            "source_job_card", "source_job_number", "status", "notes",
            "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "division", "unit_rate_snapshot", "status",
            "created_at", "updated_at",
        ]


class OffcutCreateSerializer(serializers.Serializer):
    material = serializers.PrimaryKeyRelatedField(queryset=InventoryMaterial.objects.filter(is_active=True))
    offcut_code = serializers.CharField(max_length=60)
    width_mm = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=Decimal("0.001"))
    height_mm = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=Decimal("0.001"))
    usable_area_sq_mm = serializers.DecimalField(max_digits=16, decimal_places=3, min_value=Decimal("0.001"))
    quantity = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0.001"))
    source_job_card = serializers.PrimaryKeyRelatedField(queryset=JobCard.objects.all(), required=False, allow_null=True)
    source_issue = serializers.PrimaryKeyRelatedField(queryset=StockMovement.objects.filter(movement_type=StockMovement.MovementType.JOB_ISSUE, direction=StockMovement.Direction.OUT), required=False, allow_null=True)
    storage_location = serializers.CharField(max_length=180, required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        material = attrs["material"]
        job = attrs.get("source_job_card")
        if job and job.division_id != material.division_id:
            raise serializers.ValidationError({"source_job_card": "Source job must belong to the material division."})
        source = attrs.get("source_issue")
        if source and not job:
            raise serializers.ValidationError({"source_job_card": "A source job is required when selecting a source issue."})
        if job and not source:
            raise serializers.ValidationError({"source_issue": "Select the exact JOB_ISSUE that produced this offcut."})
        if source and (source.material_id != material.pk or source.division_id != material.division_id or (job and source.job_card_id != job.pk)):
            raise serializers.ValidationError({"source_issue": "Source issue must match the selected job and material."})
        if attrs["usable_area_sq_mm"] > attrs["width_mm"] * attrs["height_mm"]:
            raise serializers.ValidationError({"usable_area_sq_mm": "Usable area cannot exceed the offcut's full area."})
        return attrs


class OffcutConsumeSerializer(serializers.Serializer):
    job_card = serializers.PrimaryKeyRelatedField(queryset=JobCard.objects.all(), required=False, allow_null=True)
    reason = serializers.CharField(required=False, allow_blank=True)


from .inventory_models import StocktakeRecord


class StocktakeRecordSerializer(serializers.ModelSerializer):
    material_code = serializers.CharField(source="material.material_code", read_only=True)
    material_name = serializers.CharField(source="material.name", read_only=True)
    division_name = serializers.CharField(source="division.name", read_only=True)
    variance = serializers.DecimalField(max_digits=15, decimal_places=3, read_only=True)
    counted_by_name = serializers.CharField(source="counted_by.display_name", read_only=True)
    approved_by_name = serializers.CharField(source="approved_by.display_name", read_only=True, allow_null=True)

    class Meta:
        model = StocktakeRecord
        fields = [
            "id", "division", "division_name", "material", "material_code", "material_name",
            "counted_on", "book_quantity", "counted_quantity", "variance", "reason",
            "status", "counted_by", "counted_by_name", "approved_by", "approved_by_name",
            "adjustment_movement", "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "division", "division_name", "book_quantity", "variance", "status", "counted_by",
            "counted_by_name", "approved_by", "approved_by_name", "adjustment_movement",
            "created_at", "updated_at",
        ]

    def validate(self, attrs):
        material = attrs.get("material", getattr(self.instance, "material", None))
        if material and not material.is_active:
            raise serializers.ValidationError({"material": "Inactive materials cannot be counted."})
        return attrs
