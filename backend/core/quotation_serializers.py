from rest_framework import serializers

from .models import Quotation, QuotationItem
from .permissions import active_staff_profile, is_founder


class QuotationItemSerializer(serializers.ModelSerializer):
    quotation = serializers.PrimaryKeyRelatedField(queryset=Quotation.objects.all(), required=False, write_only=True)

    class Meta:
        model = QuotationItem
        fields = [
            "id", "quotation", "line_number", "description", "dimensions", "quantity", "unit",
            "material_cost", "labour_cost", "machine_cost", "finishing_cost",
            "packing_cost", "delivery_installation_cost", "unit_price", "line_total",
        ]
        read_only_fields = ["id"]

    def validate(self, attrs):
        quotation = attrs.get("quotation") or self.context.get("quotation") or getattr(self.instance, "quotation", None)
        if quotation is not None and quotation.status != Quotation.Status.DRAFT:
            raise serializers.ValidationError("Items can only be changed while the quotation is Draft.")
        if self.instance and quotation is not None and self.instance.quotation_id != quotation.pk:
            raise serializers.ValidationError({"quotation": "A quotation item cannot be moved to another quotation."})
        quantity = attrs.get("quantity", getattr(self.instance, "quantity", None) if self.instance else None)
        if quantity is not None and quantity <= 0:
            raise serializers.ValidationError({"quantity": "Quantity must be greater than zero."})
        for field in ("unit_price", "line_total"):
            value = attrs.get(field, getattr(self.instance, field, None) if self.instance else None)
            if value is not None and value < 0:
                raise serializers.ValidationError({field: "Amount cannot be negative."})
        for field in (
            "material_cost", "labour_cost", "machine_cost", "finishing_cost",
            "packing_cost", "delivery_installation_cost",
        ):
            value = attrs.get(field)
            if value is not None and value < 0:
                raise serializers.ValidationError({field: "Cost cannot be negative."})
        return attrs


class QuotationNestedItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = QuotationItem
        fields = [
            "id", "line_number", "description", "dimensions", "quantity", "unit",
            "material_cost", "labour_cost", "machine_cost", "finishing_cost",
            "packing_cost", "delivery_installation_cost", "unit_price", "line_total",
        ]
        read_only_fields = ["id"]


class QuotationSerializer(serializers.ModelSerializer):
    items = QuotationNestedItemSerializer(many=True, required=False)

    class Meta:
        model = Quotation
        fields = [
            "id", "quotation_number", "customer", "enquiry", "division", "status",
            "issue_date", "valid_until", "subtotal", "discount_amount", "tax_rate",
            "tax_amount", "total_amount", "currency", "terms", "notes",
            "prepared_by", "approved_by", "approved_at", "items", "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "status", "prepared_by", "approved_by", "approved_at",
            "created_at", "updated_at",
        ]

    def validate(self, attrs):
        profile = active_staff_profile(self.context["request"].user)
        division = attrs.get("division", getattr(self.instance, "division", None))
        customer = attrs.get("customer", getattr(self.instance, "customer", None))
        enquiry = attrs.get("enquiry", getattr(self.instance, "enquiry", None))
        if self.instance and self.instance.status != Quotation.Status.DRAFT:
            raise serializers.ValidationError("Only Draft quotations can be edited.")
        if self.instance and (
            (division and division.pk != self.instance.division_id)
            or (customer and customer.pk != self.instance.customer_id)
        ):
            raise serializers.ValidationError("Quotation division and customer cannot be changed.")
        if enquiry and division and enquiry.division_id != division.pk:
            raise serializers.ValidationError({"enquiry": "Enquiry must belong to the quotation division."})
        if enquiry and customer and enquiry.customer_id != customer.pk:
            raise serializers.ValidationError({"customer": "Customer must match the selected enquiry."})
        if not is_founder(profile) and division and not profile.divisions.filter(pk=division.pk).exists():
            raise serializers.ValidationError({"division": "You are not assigned to this division."})
        items_data = attrs.get("items")
        if items_data is not None:
            line_numbers = [item["line_number"] for item in items_data]
            if len(line_numbers) != len(set(line_numbers)):
                raise serializers.ValidationError({"items": "Quotation item line numbers must be unique."})
        for field in ("subtotal", "discount_amount", "total_amount", "tax_amount"):
            value = attrs.get(field, getattr(self.instance, field, None) if self.instance else None)
            if value is not None and value < 0:
                raise serializers.ValidationError({field: "Amount cannot be negative."})
        tax_rate = attrs.get("tax_rate", getattr(self.instance, "tax_rate", None) if self.instance else None)
        if tax_rate is not None and tax_rate < 0:
            raise serializers.ValidationError({"tax_rate": "Tax rate cannot be negative."})
        return attrs

    def create(self, validated_data):
        items_data = validated_data.pop("items", [])
        profile = active_staff_profile(self.context["request"].user)
        quotation = Quotation.objects.create(prepared_by=profile, **validated_data)
        for item in items_data:
            QuotationItem.objects.create(quotation=quotation, **item)
        return quotation

    def update(self, instance, validated_data):
        items_data = validated_data.pop("items", None)
        for key, value in validated_data.items():
            setattr(instance, key, value)
        instance.save()
        if items_data is not None:
            instance.items.all().delete()
            for item in items_data:
                QuotationItem.objects.create(quotation=instance, **item)
        return instance
