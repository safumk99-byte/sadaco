from decimal import Decimal

from rest_framework import serializers

from .inventory_models import InventoryMaterial
from .purchasing_models import (
    GoodsReceiptLine, GoodsReceiptNote, PurchaseOrder, PurchaseOrderLine,
    PurchaseRequest, PurchaseRequestLine, Supplier, SupplierInvoice, SupplierPayment,
)


class SupplierSerializer(serializers.ModelSerializer):
    class Meta:
        model = Supplier
        fields = ["id", "division", "supplier_code", "name", "contact_person", "phone",
            "whatsapp", "email", "address", "gst_number", "notes", "is_active",
            "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate(self, attrs):
        division = attrs.get("division", getattr(self.instance, "division", None))
        if self.instance and division and division.pk != self.instance.division_id:
            raise serializers.ValidationError({"division": "Supplier cannot be moved between divisions."})
        return attrs


class PurchaseRequestLineInputSerializer(serializers.Serializer):
    material = serializers.PrimaryKeyRelatedField(queryset=InventoryMaterial.objects.filter(is_active=True))
    quantity = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0.001"))
    estimated_unit_rate = serializers.DecimalField(max_digits=14, decimal_places=4, min_value=Decimal("0"), required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True)


class PurchaseRequestCreateSerializer(serializers.Serializer):
    division = serializers.UUIDField()
    supplier = serializers.PrimaryKeyRelatedField(queryset=Supplier.objects.filter(is_active=True))
    request_number = serializers.CharField(max_length=60)
    required_by = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True)
    lines = PurchaseRequestLineInputSerializer(many=True, allow_empty=False)

    def validate(self, attrs):
        if attrs["supplier"].division_id != attrs["division"]:
            raise serializers.ValidationError({"supplier": "Supplier must belong to the selected division."})
        for line in attrs["lines"]:
            if line["material"].division_id != attrs["division"]:
                raise serializers.ValidationError({"lines": "Every requested material must belong to the selected division."})
        return attrs


class PurchaseRequestLineReadSerializer(serializers.ModelSerializer):
    material_code = serializers.CharField(source="material.material_code", read_only=True)
    material_name = serializers.CharField(source="material.name", read_only=True)

    class Meta:
        model = PurchaseRequestLine
        fields = ["id", "material", "material_code", "material_name", "quantity", "estimated_unit_rate", "notes"]


class PurchaseRequestReadSerializer(serializers.ModelSerializer):
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    requested_by_name = serializers.CharField(source="requested_by.display_name", read_only=True)
    approved_by_name = serializers.CharField(source="approved_by.display_name", read_only=True, allow_null=True)
    estimated_total = serializers.SerializerMethodField()
    lines = PurchaseRequestLineReadSerializer(many=True, read_only=True)
    purchase_order_id = serializers.SerializerMethodField()

    class Meta:
        model = PurchaseRequest
        fields = ["id", "division", "supplier", "supplier_name", "request_number",
            "requested_by", "requested_by_name", "required_by", "status", "submitted_at",
            "approved_by", "approved_by_name", "approved_at", "rejection_reason",
            "notes", "estimated_total", "lines", "purchase_order_id", "created_at", "updated_at"]

    def get_purchase_order_id(self, obj):
        order = getattr(obj, "purchase_order", None)
        return str(order.pk) if order else None

    def get_estimated_total(self, obj):
        value = obj.estimated_total
        return str(value) if value is not None else None


class PurchaseOrderLineReadSerializer(serializers.ModelSerializer):
    material_code = serializers.CharField(source="material.material_code", read_only=True)
    material_name = serializers.CharField(source="material.name", read_only=True)
    total_amount = serializers.SerializerMethodField()

    class Meta:
        model = PurchaseOrderLine
        fields = ["id", "request_line", "material", "material_code", "material_name",
            "quantity", "unit_rate", "total_amount"]

    def get_total_amount(self, obj):
        return str(obj.total_amount)


class PurchaseOrderReadSerializer(serializers.ModelSerializer):
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    total_amount = serializers.SerializerMethodField()
    lines = PurchaseOrderLineReadSerializer(many=True, read_only=True)

    class Meta:
        model = PurchaseOrder
        fields = ["id", "division", "purchase_request", "supplier", "supplier_name",
            "purchase_order_number", "order_date", "expected_date", "status", "notes",
            "total_amount", "lines", "created_by", "created_at"]

    def get_total_amount(self, obj):
        return str(obj.total_amount)


class PurchaseOrderLineRateSerializer(serializers.Serializer):
    request_line_id = serializers.UUIDField()
    unit_rate = serializers.DecimalField(max_digits=14, decimal_places=4, min_value=Decimal("0"))


class PurchaseOrderCreateSerializer(serializers.Serializer):
    purchase_order_number = serializers.CharField(max_length=60)
    order_date = serializers.DateField(required=False, allow_null=True)
    expected_date = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True)
    lines = PurchaseOrderLineRateSerializer(many=True, allow_empty=False)


class SupplierInvoiceCreateSerializer(serializers.Serializer):
    purchase_order = serializers.UUIDField()
    invoice_number = serializers.CharField(max_length=100)
    invoice_date = serializers.DateField()
    due_date = serializers.DateField(required=False, allow_null=True)
    total_amount = serializers.DecimalField(max_digits=16, decimal_places=2, min_value=Decimal("0"))
    variance_reason = serializers.CharField(required=False, allow_blank=True)
    reference = serializers.CharField(max_length=180, required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)


class SupplierInvoiceReadSerializer(serializers.ModelSerializer):
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    purchase_order_number = serializers.CharField(source="purchase_order.purchase_order_number", read_only=True)
    amount_paid = serializers.SerializerMethodField()
    balance_due = serializers.SerializerMethodField()
    payment_status = serializers.CharField(read_only=True)

    class Meta:
        model = SupplierInvoice
        fields = ["id", "supplier", "supplier_name", "purchase_order", "purchase_order_number",
            "invoice_number", "invoice_date", "due_date", "total_amount", "variance_reason",
            "reference", "notes", "amount_paid", "balance_due", "payment_status", "created_by", "created_at"]

    def get_amount_paid(self, obj):
        return str(obj.amount_paid)

    def get_balance_due(self, obj):
        return str(obj.balance_due)


class GoodsReceiptLineInputSerializer(serializers.Serializer):
    purchase_order_line = serializers.UUIDField()
    received_quantity = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0.001"))
    accepted_quantity = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0"))
    rejected_quantity = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0"), required=False, default=Decimal("0"))
    discrepancy_reason = serializers.CharField(required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        if attrs["accepted_quantity"] + attrs["rejected_quantity"] != attrs["received_quantity"]:
            raise serializers.ValidationError({"received_quantity": "Received must equal accepted plus rejected quantity."})
        if attrs["rejected_quantity"] > 0 and not attrs.get("discrepancy_reason", "").strip():
            raise serializers.ValidationError({"discrepancy_reason": "A reason is required for rejected quantity."})
        return attrs


class GoodsReceiptCreateSerializer(serializers.Serializer):
    purchase_order = serializers.UUIDField()
    supplier_invoice = serializers.UUIDField()
    grn_number = serializers.CharField(max_length=60)
    received_date = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True)
    lines = GoodsReceiptLineInputSerializer(many=True, allow_empty=False)


class GoodsReceiptLineReadSerializer(serializers.ModelSerializer):
    material_code = serializers.CharField(source="purchase_order_line.material.material_code", read_only=True)
    material_name = serializers.CharField(source="purchase_order_line.material.name", read_only=True)
    class Meta:
        model = GoodsReceiptLine
        fields = ["id", "purchase_order_line", "material_code", "material_name",
            "received_quantity", "accepted_quantity", "rejected_quantity", "discrepancy_reason", "notes"]


class GoodsReceiptReadSerializer(serializers.ModelSerializer):
    purchase_order_number = serializers.CharField(source="purchase_order.purchase_order_number", read_only=True)
    supplier_invoice_number = serializers.CharField(source="supplier_invoice.invoice_number", read_only=True)
    lines = GoodsReceiptLineReadSerializer(many=True, read_only=True)
    class Meta:
        model = GoodsReceiptNote
        fields = ["id", "division", "purchase_order", "purchase_order_number",
            "supplier_invoice", "supplier_invoice_number", "grn_number", "received_date",
            "received_by", "status", "posted_by", "posted_at", "notes", "lines", "created_at"]


class SupplierPaymentCreateSerializer(serializers.Serializer):
    supplier_invoice = serializers.UUIDField()
    payment_date = serializers.DateField(required=False, allow_null=True)
    amount = serializers.DecimalField(max_digits=16, decimal_places=2, min_value=Decimal("0.01"))
    method = serializers.ChoiceField(choices=SupplierPayment.Method.choices)
    reference = serializers.CharField(max_length=180, required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)


class SupplierPaymentReadSerializer(serializers.ModelSerializer):
    invoice_number = serializers.CharField(source="supplier_invoice.invoice_number", read_only=True)
    recorded_by_name = serializers.CharField(source="recorded_by.display_name", read_only=True)
    class Meta:
        model = SupplierPayment
        fields = ["id", "supplier_invoice", "invoice_number", "payment_date", "amount",
            "method", "reference", "notes", "recorded_by", "recorded_by_name", "created_at"]
