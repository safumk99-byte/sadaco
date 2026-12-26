from rest_framework import serializers

from .delivery_models import DeliveryJob, DeliveryEvent


class DeliveryCreateSerializer(serializers.Serializer):
    job_card = serializers.UUIDField()
    delivery_address = serializers.CharField()
    contact_name = serializers.CharField(max_length=160)
    contact_phone = serializers.CharField(max_length=40)
    installation_required = serializers.BooleanField(default=False)


class DeliveryTransitionSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=DeliveryJob.Status.choices)
    scheduled_at = serializers.DateTimeField(required=False, allow_null=True)
    assigned_staff = serializers.UUIDField(required=False, allow_null=True)
    customer_confirmation = serializers.CharField(required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)
    evidence_file = serializers.UUIDField(required=False, allow_null=True)


class DeliveryEventReadSerializer(serializers.ModelSerializer):
    actor_name = serializers.CharField(source="actor.display_name", read_only=True)

    class Meta:
        model = DeliveryEvent
        fields = ["id","from_status","to_status","actor","actor_name","occurred_at","notes","evidence_file"]
        read_only_fields = fields


class DeliveryJobReadSerializer(serializers.ModelSerializer):
    job_number = serializers.CharField(source="job_card.job_number", read_only=True)
    order_number = serializers.CharField(source="sales_order.order_number", read_only=True)
    assigned_staff_name = serializers.CharField(source="assigned_staff.display_name", read_only=True, allow_null=True)
    events = DeliveryEventReadSerializer(many=True, read_only=True)

    class Meta:
        model = DeliveryJob
        fields = ["id","division","sales_order","order_number","job_card","job_number","status",
            "delivery_address","contact_name","contact_phone","installation_required","scheduled_at",
            "assigned_staff","assigned_staff_name","delivered_at","installation_completed_at",
            "customer_confirmation","evidence_file","created_by","created_at","updated_at","events"]
        read_only_fields = fields
