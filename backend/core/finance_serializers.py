from rest_framework import serializers

from .finance_models import ExpenseRecord
from .models import PaymentRecord


class ExpenseCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExpenseRecord
        fields = ["division","expense_date","category","description","amount","payment_method",
            "reference","supplier","sales_order","notes"]
        extra_kwargs = {"expense_date":{"required":False}}

    def validate(self, attrs):
        profile = self.context["profile"]
        division = attrs["division"]
        if not (profile.divisions.filter(pk=division.pk).exists() or self.context.get("is_founder")):
            raise serializers.ValidationError({"division":"You do not have access to this division."})
        supplier = attrs.get("supplier")
        if supplier and supplier.division_id != division.pk:
            raise serializers.ValidationError({"supplier":"Supplier must belong to the selected division."})
        order = attrs.get("sales_order")
        if order and order.division_id != division.pk:
            raise serializers.ValidationError({"sales_order":"Sales order must belong to the selected division."})
        return attrs


class ExpenseReadSerializer(serializers.ModelSerializer):
    division_name = serializers.CharField(source="division.name",read_only=True)
    supplier_name = serializers.CharField(source="supplier.name",read_only=True,allow_null=True)
    order_number = serializers.CharField(source="sales_order.order_number",read_only=True,allow_null=True)
    created_by_name = serializers.CharField(source="created_by.display_name",read_only=True)

    class Meta:
        model = ExpenseRecord
        fields = ["id","division","division_name","expense_date","category","description","amount",
            "payment_method","reference","supplier","supplier_name","sales_order","order_number",
            "created_by","created_by_name","created_at","notes"]
        read_only_fields = fields


class PaymentReadSerializer(serializers.ModelSerializer):
    division_id = serializers.UUIDField(source="sales_order.division_id",read_only=True)
    division_name = serializers.CharField(source="sales_order.division.name",read_only=True)
    order_number = serializers.CharField(source="sales_order.order_number",read_only=True)
    recorded_by_name = serializers.CharField(source="recorded_by.display_name",read_only=True)

    class Meta:
        model = PaymentRecord
        fields = ["id","sales_order","order_number","division_id","division_name","payment_type",
            "amount","payment_method","recorded_by","recorded_by_name","recorded_at","notes"]
        read_only_fields = fields
