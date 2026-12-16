from decimal import Decimal\n\nfrom rest_framework import serializers

from .models import DepartmentRevenueAllocation, OrderAssignment, OrderItem, PaymentRecord, Quotation, SalesOrder


class OrderItemReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = [
            "id", "line_number", "description", "quantity", "unit",
            "dimensions", "unit_price", "line_total", "requirements",
        ]
        read_only_fields = fields


class SalesOrderCreateItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = [
            "line_number", "description", "quantity", "unit",
            "dimensions", "unit_price", "line_total", "requirements",
        ]


class OrderAssignmentReadSerializer(serializers.ModelSerializer):
    staff_name = serializers.CharField(source="staff.display_name", read_only=True)
    assigned_by_name = serializers.CharField(source="assigned_by.display_name", read_only=True)

    class Meta:
        model = OrderAssignment
        fields = ["id", "staff", "staff_name", "assignment_type", "assigned_by",
                  "assigned_by_name", "assigned_at", "unassigned_at"]
        read_only_fields = fields


class PaymentRecordReadSerializer(serializers.ModelSerializer):
    recorded_by_name = serializers.CharField(source="recorded_by.display_name", read_only=True)

    class Meta:
        model = PaymentRecord
        fields = ["id","payment_type","amount","payment_method","recorded_by","recorded_by_name","recorded_at","notes"]
        read_only_fields = fields


class SalesOrderSerializer(serializers.ModelSerializer):
    items = OrderItemReadSerializer(many=True, read_only=True)
    payment_records = PaymentRecordReadSerializer(many=True, read_only=True)
    assignments = OrderAssignmentReadSerializer(many=True, read_only=True)
    resume_status = serializers.SerializerMethodField()
    department_revenue_allocations = serializers.SerializerMethodField()

    def get_department_revenue_allocations(self, obj):
        latest_revision = DepartmentRevenueAllocation.objects.filter(sales_order=obj).order_by("-revision").values_list("revision", flat=True).first()
        if latest_revision is None:
            return {"status": "pending_allocation", "revision": None, "allocated_total": "0.00", "lines": []}
        lines = DepartmentRevenueAllocation.objects.filter(sales_order=obj, revision=latest_revision).select_related("department", "allocated_by").order_by("department__name")
        total = sum((line.amount for line in lines), start=Decimal("0.00"))
        return {"status": "allocated", "revision": latest_revision, "allocated_total": str(total), "lines": [{"id": str(line.pk), "department": str(line.department_id), "department_name": line.department.name, "amount": str(line.amount), "allocated_by": line.allocated_by.display_name, "allocated_at": line.allocated_at.isoformat()} for line in lines]}

    def get_resume_status(self, obj):
        if obj.status != SalesOrder.Status.ON_HOLD:
            return None
        event = obj.status_events.order_by("-changed_at", "-pk").first()
        return event.from_status if event and event.to_status == SalesOrder.Status.ON_HOLD else None

    class Meta:
        model = SalesOrder
        fields = [
            "id", "order_number", "customer", "division", "quotation", "status",
            "order_date", "delivery_due_date", "installation_required",
            "installation_address", "subtotal", "discount_amount", "tax_amount",
            "grand_total", "advance_required", "advance_received", "balance_due",
            "approved_credit", "confirmed_at", "closed_at", "created_by",
            "items", "assignments", "payment_records", "resume_status", "department_revenue_allocations", "created_at", "updated_at",
        ]
        read_only_fields = fields


class SalesOrderCreateSerializer(serializers.Serializer):
    order_number = serializers.CharField(max_length=40)
    quotation = serializers.PrimaryKeyRelatedField(queryset=Quotation.objects.all())
    order_date = serializers.DateField(required=False)
    delivery_due_date = serializers.DateField(required=False, allow_null=True)
    installation_required = serializers.BooleanField(required=False, default=False)
    installation_address = serializers.CharField(required=False, allow_blank=True)

    def validate_quotation(self, quotation):
        if quotation.status != Quotation.Status.ACCEPTED:
            raise serializers.ValidationError("Only an Accepted quotation can be converted to a sales order.")
        return quotation

    def validate(self, attrs):
        quotation = attrs["quotation"]
        if SalesOrder.objects.filter(quotation=quotation).exists():
            raise serializers.ValidationError({"quotation": "This accepted quotation already has a sales order."})
        if attrs.get("delivery_due_date") and attrs.get("order_date") and attrs["delivery_due_date"] < attrs["order_date"]:
            raise serializers.ValidationError({"delivery_due_date": "Delivery date cannot be before the order date."})
        return attrs
