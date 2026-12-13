from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from rest_framework import serializers

from .models import Quotation, QuotationItem, StoredFile
from .permissions import active_staff_profile, is_founder

CENT = Decimal("0.01")


def _money(value):
    return Decimal(value or 0).quantize(CENT, rounding=ROUND_HALF_UP)


def requires_special_discount_approval(quotation):
    if is_founder(quotation.prepared_by):
        return False
    limit = quotation.division.manager_discount_limit_percentage
    if quotation.subtotal <= 0 or limit is None:
        return quotation.discount_amount > 0
    return (quotation.discount_amount * Decimal("100") / quotation.subtotal) > limit


class QuotationItemSerializer(serializers.ModelSerializer):
    quotation = serializers.PrimaryKeyRelatedField(queryset=Quotation.objects.all(), required=False, write_only=True)
    line_total = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    image_file = serializers.PrimaryKeyRelatedField(queryset=StoredFile.objects.filter(is_private=True), required=False, allow_null=True)

    class Meta:
        model = QuotationItem
        fields = [
            "id", "quotation", "line_number", "description", "image_file", "dimensions", "quantity", "unit",
            "material_cost", "labour_cost", "machine_cost", "finishing_cost",
            "packing_cost", "delivery_installation_cost", "unit_price", "line_total",
        ]
        read_only_fields = ["id", "line_total"]

    def validate(self, attrs):
        quotation = attrs.get("quotation") or self.context.get("quotation") or getattr(self.instance, "quotation", None)
        if quotation is not None and quotation.status != Quotation.Status.DRAFT:
            raise serializers.ValidationError("Items can only be changed while the quotation is Draft.")
        image_file = attrs.get("image_file", getattr(self.instance, "image_file", None))
        if image_file is not None:
            profile = active_staff_profile(self.context["request"].user)
            if image_file.uploaded_by_id != profile.pk or not image_file.mime_type.startswith("image/"):
                raise serializers.ValidationError({"image_file": "Select an image uploaded by your account for this quotation item."})
        if self.instance and quotation is not None and self.instance.quotation_id != quotation.pk:
            raise serializers.ValidationError({"quotation": "A quotation item cannot be moved to another quotation."})
        quantity = attrs.get("quantity", getattr(self.instance, "quantity", None) if self.instance else None)
        if quantity is not None and quantity <= 0:
            raise serializers.ValidationError({"quantity": "Quantity must be greater than zero."})
        for field in ("unit_price", "material_cost", "labour_cost", "machine_cost", "finishing_cost", "packing_cost", "delivery_installation_cost"):
            value = attrs.get(field, getattr(self.instance, field, None) if self.instance else None)
            if value is not None and value < 0:
                raise serializers.ValidationError({field: "Amount cannot be negative."})
        return attrs

    def create(self, validated_data):
        validated_data.pop("quotation", None)
        validated_data["line_total"] = _money(validated_data["quantity"] * validated_data["unit_price"])
        return super().create(validated_data)

    def update(self, instance, validated_data):
        validated_data.pop("quotation", None)
        quantity = validated_data.get("quantity", instance.quantity)
        unit_price = validated_data.get("unit_price", instance.unit_price)
        validated_data["line_total"] = _money(quantity * unit_price)
        return super().update(instance, validated_data)


class QuotationNestedItemSerializer(serializers.ModelSerializer):
    image_file = serializers.PrimaryKeyRelatedField(queryset=StoredFile.objects.filter(is_private=True), required=False, allow_null=True)
    line_total = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)

    class Meta:
        model = QuotationItem
        fields = [
            "id", "line_number", "description", "image_file", "dimensions", "quantity", "unit",
            "material_cost", "labour_cost", "machine_cost", "finishing_cost",
            "packing_cost", "delivery_installation_cost", "unit_price", "line_total",
        ]
        read_only_fields = ["id", "line_total"]

    def validate(self, attrs):
        image_file = attrs.get("image_file")
        if image_file is not None:
            profile = active_staff_profile(self.context["request"].user)
            if image_file.uploaded_by_id != profile.pk or not image_file.mime_type.startswith("image/"):
                raise serializers.ValidationError({"image_file": "Select an image uploaded by your account for this quotation item."})
        if attrs.get("quantity", Decimal("1")) <= 0:
            raise serializers.ValidationError({"quantity": "Quantity must be greater than zero."})
        for field in ("unit_price", "material_cost", "labour_cost", "machine_cost", "finishing_cost", "packing_cost", "delivery_installation_cost"):
            if attrs.get(field) is not None and attrs[field] < 0:
                raise serializers.ValidationError({field: "Amount cannot be negative."})
        return attrs


class QuotationSerializer(serializers.ModelSerializer):
    items = QuotationNestedItemSerializer(many=True, required=False)
    requires_special_discount_approval = serializers.SerializerMethodField()
    subtotal = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    tax_amount = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    total_amount = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    site_visit = serializers.PrimaryKeyRelatedField(queryset=__import__("core.site_visit_models", fromlist=["SiteVisit"]).SiteVisit.objects.all(), required=False, allow_null=True)

    class Meta:
        model = Quotation
        fields = [
            "id", "quotation_number", "customer", "enquiry", "site_visit", "division", "status",
            "issue_date", "valid_until", "subtotal", "discount_amount", "tax_rate",
            "tax_amount", "total_amount", "currency", "terms", "notes",
            "prepared_by", "approved_by", "approved_at", "items", "requires_special_discount_approval", "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "status", "subtotal", "tax_amount", "total_amount",
            "prepared_by", "approved_by", "approved_at", "created_at", "updated_at",
        ]

    def get_requires_special_discount_approval(self, obj):
        return requires_special_discount_approval(obj)

    def validate(self, attrs):
        profile = active_staff_profile(self.context["request"].user)
        division = attrs.get("division", getattr(self.instance, "division", None))
        customer = attrs.get("customer", getattr(self.instance, "customer", None))
        enquiry = attrs.get("enquiry", getattr(self.instance, "enquiry", None))
        if self.instance and self.instance.status != Quotation.Status.DRAFT:
            raise serializers.ValidationError("Only Draft quotations can be edited.")
        if self.instance and ((division and division.pk != self.instance.division_id) or (customer and customer.pk != self.instance.customer_id)):
            raise serializers.ValidationError("Quotation division and customer cannot be changed.")
        if enquiry and division and enquiry.division_id != division.pk:
            raise serializers.ValidationError({"enquiry": "Enquiry must belong to the quotation division."})
        if enquiry and customer and enquiry.customer_id != customer.pk:
            raise serializers.ValidationError({"customer": "Customer must match the selected enquiry."})
        site_visit = attrs.get("site_visit", getattr(self.instance, "site_visit", None) if self.instance else None)
        if site_visit is not None:
            if site_visit.status != "approved":
                raise serializers.ValidationError({"site_visit": "Only Manager-approved site visits can be quoted."})
            if division and site_visit.division_id != division.pk:
                raise serializers.ValidationError({"site_visit": "Site visit must belong to the quotation division."})
            if customer and site_visit.customer_id != customer.pk:
                raise serializers.ValidationError({"site_visit": "Site visit customer must match the quotation customer."})
        if self.instance and self.instance.site_visit_id and "site_visit" in attrs and attrs["site_visit"].pk != self.instance.site_visit_id:
            raise serializers.ValidationError({"site_visit": "The site visit linked to a quotation cannot be replaced."})
        if not is_founder(profile) and division and not profile.divisions.filter(pk=division.pk).exists():
            raise serializers.ValidationError({"division": "You are not assigned to this division."})
        items_data = attrs.get("items")
        if items_data is not None:
            line_numbers = [item["line_number"] for item in items_data]
            if len(line_numbers) != len(set(line_numbers)):
                raise serializers.ValidationError({"items": "Quotation item line numbers must be unique."})
        discount = attrs.get("discount_amount", getattr(self.instance, "discount_amount", Decimal("0.00")) if self.instance else Decimal("0.00"))
        tax_rate = attrs.get("tax_rate", getattr(self.instance, "tax_rate", None) if self.instance else None)
        if discount is not None and discount < 0:
            raise serializers.ValidationError({"discount_amount": "Discount cannot be negative."})
        if tax_rate is not None and tax_rate < 0:
            raise serializers.ValidationError({"tax_rate": "Tax rate cannot be negative."})
        return attrs

    def _recalculate(self, quotation):
        items = list(quotation.items.all())
        subtotal = sum((_money(item.quantity * item.unit_price) for item in items), Decimal("0.00"))
        discount = _money(quotation.discount_amount)
        if discount > subtotal:
            raise serializers.ValidationError({"discount_amount": "Discount cannot exceed the quotation subtotal."})
        taxable = subtotal - discount
        tax = _money(taxable * quotation.tax_rate / Decimal("100")) if quotation.tax_rate is not None else Decimal("0.00")
        quotation.subtotal = subtotal
        quotation.tax_amount = tax
        quotation.total_amount = taxable + tax
        quotation.save(update_fields=["subtotal", "tax_amount", "total_amount", "updated_at"])

    @transaction.atomic
    def create(self, validated_data):
        items_data = validated_data.pop("items", [])
        profile = active_staff_profile(self.context["request"].user)
        quotation = Quotation.objects.create(prepared_by=profile, **validated_data)
        for item in items_data:
            QuotationItem.objects.create(
                quotation=quotation,
                line_total=_money(item["quantity"] * item["unit_price"]),
                **item,
            )
        self._recalculate(quotation)
        return quotation

    @transaction.atomic
    def update(self, instance, validated_data):
        items_data = validated_data.pop("items", None)
        for key, value in validated_data.items():
            setattr(instance, key, value)
        instance.save()
        if items_data is not None:
            instance.items.all().delete()
            for item in items_data:
                QuotationItem.objects.create(
                    quotation=instance,
                    line_total=_money(item["quantity"] * item["unit_price"]),
                    **item,
                )
        self._recalculate(instance)
        return instance
