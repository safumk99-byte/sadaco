from rest_framework import serializers

from .models import Customer, CustomerCommunication, DesignApproval, DesignRevision, Enquiry, FollowUp, PaymentRecord, SalesOrder, StoredFile
from .models import staff_has_division_membership
from .permissions import active_staff_profile, is_founder


class CustomerPaymentReadSerializer(serializers.ModelSerializer):
    recorded_by_name = serializers.CharField(source="recorded_by.display_name", read_only=True)

    class Meta:
        model = PaymentRecord
        fields = ["id", "payment_type", "amount", "recorded_at", "recorded_by_name", "notes"]
        read_only_fields = fields


class CustomerOrderHistorySerializer(serializers.ModelSerializer):
    division_name = serializers.CharField(source="division.name", read_only=True)
    quotation_number = serializers.CharField(source="quotation.quotation_number", read_only=True, allow_null=True)
    payment_history = CustomerPaymentReadSerializer(source="payment_records", many=True, read_only=True)

    class Meta:
        model = SalesOrder
        fields = ["id", "order_number", "division", "division_name", "quotation_number",
                  "order_date", "status", "grand_total", "advance_received", "balance_due",
                  "payment_history"]
        read_only_fields = fields


class CustomerSerializer(serializers.ModelSerializer):
    order_history = serializers.SerializerMethodField()

    def get_order_history(self, obj):
        from .permissions import permission_scope_division_ids
        profile = active_staff_profile(self.context["request"].user)
        division_ids = permission_scope_division_ids(profile, "crm.customer.view")
        orders = obj.orders.select_related("division", "quotation").prefetch_related(
            "payment_records__recorded_by"
        )
        if division_ids is not None:
            orders = orders.filter(division_id__in=division_ids)
        return CustomerOrderHistorySerializer(orders.order_by("-order_date", "-created_at"), many=True).data

    class Meta:
        model = Customer
        fields = [
            "id", "customer_code", "display_name", "mobile", "whatsapp_mobile",
            "email", "address", "location", "customer_type", "notes", "is_active",
            "created_at", "updated_at", "order_history",
        ]
        read_only_fields = ["id", "mobile_normalized", "created_at", "updated_at", "order_history"]

    def validate(self, attrs):
        mobile = attrs.get("mobile", getattr(self.instance, "mobile", ""))
        normalized = "".join(character for character in mobile if character.isdigit())
        if normalized:
            duplicates = Customer.objects.filter(mobile_normalized=normalized)
            if self.instance:
                duplicates = duplicates.exclude(pk=self.instance.pk)
            if duplicates.exists():
                raise serializers.ValidationError({
                    "mobile": "A customer with this mobile number already exists. Use the existing customer record."
                })
        return attrs


class CustomerCommunicationSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source="customer.display_name", read_only=True)
    recorded_by_name = serializers.CharField(source="recorded_by.display_name", read_only=True)

    class Meta:
        model = CustomerCommunication
        fields = [
            "id", "customer", "customer_name", "enquiry", "division", "channel",
            "direction", "occurred_at", "summary", "external_reference",
            "recorded_by", "recorded_by_name",
        ]
        read_only_fields = ["id", "recorded_by", "recorded_by_name"]

    def validate(self, attrs):
        from .permissions import has_permission
        from .models import staff_has_division_access
        profile = active_staff_profile(self.context["request"].user)
        division = attrs.get("division", getattr(self.instance, "division", None))
        customer = attrs.get("customer", getattr(self.instance, "customer", None))
        enquiry = attrs.get("enquiry", getattr(self.instance, "enquiry", None))
        if division and not (
            is_founder(profile)
            or has_permission(profile, "crm.communication.view", division_id=division.pk)
            or has_permission(profile, "crm.communication.create", division_id=division.pk)
        ):
            raise serializers.ValidationError({"division": "You do not have access to this division."})
        if customer and division and enquiry:
            if enquiry.division_id != division.pk or enquiry.customer_id != customer.pk:
                raise serializers.ValidationError({"enquiry": "Enquiry must belong to the selected customer and division."})
        if customer and division and not is_founder(profile) and not staff_has_division_access(profile.pk, division.pk):
            raise serializers.ValidationError({"division": "You are not assigned to this division."})
        return attrs


class EnquirySerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source="customer.display_name", read_only=True)
    division_name = serializers.CharField(source="division.name", read_only=True)
    assigned_to_name = serializers.CharField(source="assigned_to.display_name", read_only=True, allow_null=True)

    class Meta:
        model = Enquiry
        fields = [
            "id", "enquiry_number", "customer", "customer_name", "division", "division_name", "enquiry_date", "source",
            "requested_product_service", "assigned_to", "assigned_to_name", "follow_up_at", "status",
            "notes", "created_by", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_by", "created_at", "updated_at", "status"]

    def validate(self, attrs):
        profile = active_staff_profile(self.context["request"].user)
        division = attrs.get("division", getattr(self.instance, "division", None))
        customer = attrs.get("customer", getattr(self.instance, "customer", None))
        if customer and not customer.is_active and (
            self.instance is None or self.instance.customer_id != customer.pk
        ):
            raise serializers.ValidationError({
                "customer": "Inactive customers cannot be linked to new enquiries. Reactivate the customer first."
            })
        if division and not is_founder(profile) and not profile.divisions.filter(pk=division.pk).exists():
            raise serializers.ValidationError({"division": "You are not assigned to this division."})
        assigned_to = attrs.get("assigned_to", getattr(self.instance, "assigned_to", None))
        if assigned_to and division and not staff_has_division_membership(assigned_to.pk, division.pk):
            raise serializers.ValidationError({"assigned_to": "Assignee must belong to the enquiry division."})
        if customer and division:
            if self.instance and (
                self.instance.customer_id != customer.id or self.instance.division_id != division.id
            ):
                raise serializers.ValidationError("Customer and division cannot be changed after enquiry creation.")
        return attrs


class FollowUpSerializer(serializers.ModelSerializer):
    enquiry_number = serializers.CharField(source="enquiry.enquiry_number", read_only=True)
    customer_name = serializers.CharField(source="enquiry.customer.display_name", read_only=True)
    assigned_to_name = serializers.CharField(source="assigned_to.display_name", read_only=True, allow_null=True)
    is_overdue = serializers.SerializerMethodField()
    is_due_today = serializers.SerializerMethodField()

    class Meta:
        model = FollowUp
        fields = ["id", "enquiry", "enquiry_number", "customer_name", "assigned_to", "assigned_to_name", "due_at", "status", "note", "completed_at", "is_overdue", "is_due_today", "created_at", "updated_at"]
        read_only_fields = ["id", "status", "completed_at", "is_overdue", "is_due_today", "created_at", "updated_at"]

    def get_is_overdue(self, obj):
        from django.utils import timezone
        return obj.status == FollowUp.Status.OPEN and obj.due_at < timezone.now()

    def get_is_due_today(self, obj):
        from django.utils import timezone
        return obj.status == FollowUp.Status.OPEN and timezone.localtime(obj.due_at).date() == timezone.localdate()

    def validate(self, attrs):
        profile = active_staff_profile(self.context["request"].user)
        enquiry = attrs.get("enquiry", getattr(self.instance, "enquiry", None))
        if enquiry and not is_founder(profile) and not profile.divisions.filter(pk=enquiry.division_id).exists():
            raise serializers.ValidationError({"enquiry": "You do not have access to this enquiry's division."})
        assigned_to = attrs.get("assigned_to", getattr(self.instance, "assigned_to", None))
        if assigned_to and enquiry and not staff_has_division_membership(assigned_to.pk, enquiry.division_id):
            raise serializers.ValidationError({"assigned_to": "Assignee must belong to the enquiry division."})
        if self.instance and enquiry and self.instance.enquiry_id != enquiry.id:
            raise serializers.ValidationError({"enquiry": "A follow-up cannot be moved to another enquiry."})
        return attrs



class DesignApprovalReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = DesignApproval
        fields = ["id", "reviewer_type", "decision", "reviewed_by", "reviewed_at", "comments"]
        read_only_fields = fields


class DesignApprovalSubmissionSerializer(serializers.Serializer):
    reviewer_type = serializers.ChoiceField(choices=["customer", "manager"])
    decision = serializers.ChoiceField(choices=["approved", "revision_required"])
    comments = serializers.CharField(required=False, allow_blank=True, max_length=10000)


class StoredFileReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = StoredFile
        fields = ["id", "original_name", "mime_type", "byte_size", "checksum_sha256"]
        read_only_fields = fields


class DesignRevisionSerializer(serializers.ModelSerializer):
    approvals = DesignApprovalReadSerializer(many=True, read_only=True)
    files = StoredFileReadSerializer(many=True, read_only=True)

    class Meta:
        model = DesignRevision
        fields = [
            "id", "design_record", "revision_number", "status", "dimensions",
            "change_summary", "submitted_at", "locked_at", "created_by",
            "files", "approvals", "created_at", "updated_at",
        ]
        read_only_fields = fields


from .models import DesignRecord, StoredFile


class DesignRecordSerializer(serializers.ModelSerializer):
    assigned_to_name = serializers.CharField(source="assigned_to.display_name", read_only=True)
    division = serializers.UUIDField(source="sales_order.division_id", read_only=True)

    class Meta:
        model = DesignRecord
        fields = [
            "id", "sales_order", "division", "title", "instructions",
            "status", "assigned_to", "assigned_to_name", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "division", "status", "created_at", "updated_at"]

    def validate(self, attrs):
        order = attrs.get("sales_order", getattr(self.instance, "sales_order", None))
        assignee = attrs.get("assigned_to", getattr(self.instance, "assigned_to", None))
        if self.instance and order and order.pk != self.instance.sales_order_id:
            raise serializers.ValidationError({"sales_order": "A design record cannot be moved to another sales order."})
        if assignee and order and not staff_has_division_membership(assignee.pk, order.division_id):
            raise serializers.ValidationError({"assigned_to": "Designer must belong to the sales order division."})
        return attrs


class DesignRevisionCreateSerializer(serializers.ModelSerializer):
    files = serializers.ListField(
        child=serializers.UUIDField(), required=False, write_only=True
    )

    class Meta:
        model = DesignRevision
        fields = ["id", "design_record", "dimensions", "change_summary", "files"]
        read_only_fields = ["id"]

    def validate(self, attrs):
        record = attrs["design_record"]
        profile = active_staff_profile(self.context["request"].user)
        if not is_founder(profile) and record.assigned_to_id != profile.pk:
            raise serializers.ValidationError({"design_record": "Only the assigned designer or Founder may create a revision."})
        file_ids = attrs.get("files", [])
        stored = list(StoredFile.objects.filter(pk__in=file_ids))
        if len(stored) != len(set(file_ids)):
            raise serializers.ValidationError({"files": "One or more stored files do not exist."})
        if any(item.uploaded_by_id != profile.pk for item in stored):
            raise serializers.ValidationError({"files": "You may attach only files uploaded by your staff profile."})
        attrs["_stored_files"] = stored
        return attrs
