from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.http import JsonResponse
from django.views.decorators.http import require_GET
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied

from .models import AuditEvent, Customer, CustomerCommunication, Department, DesignRecord, DesignRevision, Enquiry, FollowUp, StaffProfile
from .permissions import (HasConfiguredRolePermission, IsActiveStaff, IsFounderOrScopedDivisionMember, active_staff_profile, is_founder, permission_scope_division_ids, has_permission)
from .serializers import (
    CustomerSerializer, CustomerCommunicationSerializer, DesignApprovalReadSerializer, DesignApprovalSubmissionSerializer,
    DesignRevisionSerializer, DesignRecordSerializer, DesignRevisionCreateSerializer, EnquirySerializer, FollowUpSerializer,
)
from .services import complete_follow_up, record_design_approval, transition_enquiry


@require_GET
def health(request):
    return JsonResponse({"status": "ok", "service": "sadaco-erp-api"})


@require_GET
def crm_form_options(request):
    profile = active_staff_profile(request.user)
    if profile is None:
        return JsonResponse({"detail": "Authentication required."}, status=401)

    followup_divisions = permission_scope_division_ids(profile, "crm.followup.create")
    communication_divisions = permission_scope_division_ids(profile, "crm.communication.create")
    customer_divisions = permission_scope_division_ids(profile, "crm.customer.view")

    from .models import Division

    # Shared form options must reflect the module permissions that consume them.
    # Otherwise production/design/task-only managers receive empty division and
    # staff selectors even though their APIs correctly authorize those actions.
    division_option_permissions = (
        "crm.enquiry.create", "crm.communication.create", "quotation.manage",
        "sales_order.manage", "design.manage", "task.manage",
        "production.jobcard.create", "production.stage.assign",
        "production.stage.manage", "inventory.material.view",
        "inventory.material.manage", "inventory.stock.view", "inventory.stock.post",
        "inventory.rate.view", "inventory.rate.manage", "inventory.offcut.manage",
    )
    active_divisions = list(Division.objects.filter(is_active=True).order_by("name"))
    divisions = [
        {"id": str(item.pk), "name": item.name, "code": item.code}
        for item in active_divisions
        if any(has_permission(profile, code, division_id=item.pk)
               for code in division_option_permissions)
    ]

    staff_option_permissions = (
        "crm.enquiry.create", "crm.followup.create", "design.manage",
        "task.manage", "production.jobcard.create", "production.stage.assign",
        "production.stage.manage",
    )
    staff_allowed_division_ids = {
        item.pk for item in active_divisions
        if any(has_permission(profile, code, division_id=item.pk)
               for code in staff_option_permissions)
    }
    staff_rows = StaffProfile.objects.filter(
        employment_status=StaffProfile.EmploymentStatus.ACTIVE,
        divisions__pk__in=staff_allowed_division_ids,
    ).distinct().order_by("display_name")
    staff = [
        {"id": str(item.pk), "name": item.display_name,
         "division_ids": [str(value) for value in item.divisions.values_list("id", flat=True)]}
        for item in staff_rows
    ]

    customers = Customer.objects.filter(is_active=True)
    if customer_divisions is not None:
        customers = customers.filter(
            Q(enquiries__division_id__in=customer_divisions)
            | Q(orders__division_id__in=customer_divisions)
        ).distinct()
    customers = [
        {"id": str(item.pk), "name": item.display_name, "customer_code": item.customer_code}
        for item in customers.order_by("display_name")[:500]
    ]

    enquiries = Enquiry.objects.select_related("customer", "division").filter(
        division__is_active=True
    )
    allowed_enquiry_division_ids = set()
    for scoped_ids in (followup_divisions, communication_divisions):
        if scoped_ids is None:
            allowed_enquiry_division_ids = None
            break
        allowed_enquiry_division_ids.update(scoped_ids)
    if allowed_enquiry_division_ids is not None:
        enquiries = enquiries.filter(
            division_id__in=allowed_enquiry_division_ids
        )
    enquiries = [
        {
            "id": str(item.pk),
            "label": f"{item.enquiry_number} — {item.customer.display_name}",
            "division_id": str(item.division_id),
            "customer_id": str(item.customer_id),
        }
        for item in enquiries.order_by("-enquiry_date", "-created_at")[:500]
        if has_permission(profile, "crm.followup.create", division_id=item.division_id)
        or has_permission(profile, "crm.communication.create", division_id=item.division_id)
    ]
    production_departments = Department.objects.select_related("division").filter(
        is_active=True, division__is_active=True
    )
    production_departments = [
        {"id": str(item.pk), "name": item.name, "division_id": str(item.division_id)}
        for item in production_departments.order_by("division__name", "name")
        if has_permission(profile, "production.jobcard.create", division_id=item.division_id)
    ]

    return JsonResponse({
        "divisions": divisions,
        "departments": production_departments,
        "customers": customers,
        "staff": staff,
        "enquiries": enquiries,
        "sources": [
            {"value": value, "label": label}
            for value, label in Enquiry.Source.choices
        ],
    })


class CustomerViewSet(viewsets.ModelViewSet):
    serializer_class = CustomerSerializer
    permission_classes = [HasConfiguredRolePermission]
    permission_codes = {
        "list": "crm.customer.view", "retrieve": "crm.customer.view",
        "create": "crm.customer.create", "update": "crm.customer.update",
        "partial_update": "crm.customer.update", "destroy": "crm.customer.delete",
    }

    @transaction.atomic
    def perform_create(self, serializer):
        customer = serializer.save()
        AuditEvent.objects.create(
            actor=active_staff_profile(self.request.user), entity_type="Customer",
            entity_id=customer.pk, action="created",
            after_data={"customer_code": customer.customer_code, "display_name": customer.display_name},
        )

    @transaction.atomic
    def perform_update(self, serializer):
        instance = self.get_object()
        tracked_fields = [
            "display_name", "mobile", "whatsapp_mobile", "email",
            "address", "location", "customer_type", "notes", "is_active",
        ]
        before = {field: getattr(instance, field) for field in tracked_fields}
        customer = serializer.save()
        after = {field: getattr(customer, field) for field in tracked_fields}
        AuditEvent.objects.create(
            actor=active_staff_profile(self.request.user), entity_type="Customer",
            entity_id=customer.pk, action="updated", before_data=before,
            after_data=after,
        )

    @transaction.atomic
    def perform_destroy(self, instance):
        if not instance.is_active:
            raise serializers.ValidationError({"detail": "Customer is already inactive."})
        before = {"is_active": instance.is_active}
        instance.is_active = False
        instance.save(update_fields=["is_active", "updated_at"])
        AuditEvent.objects.create(
            actor=active_staff_profile(self.request.user),
            entity_type="Customer", entity_id=instance.pk,
            action="deactivated", before_data=before,
            after_data={"is_active": False, "customer_code": instance.customer_code},
        )

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return Customer.objects.none()
        division_ids = permission_scope_division_ids(
            profile, self.permission_codes.get(self.action)
        )
        queryset = Customer.objects.all()
        if division_ids is not None:
            if not division_ids:
                return Customer.objects.none()
            queryset = queryset.filter(
                Q(enquiries__division_id__in=division_ids) | Q(orders__division_id__in=division_ids)
            ).distinct()
        is_active = self.request.query_params.get("is_active")
        if is_active is not None:
            normalized = is_active.strip().lower()
            if normalized in ("true", "1", "yes"):
                queryset = queryset.filter(is_active=True)
            elif normalized in ("false", "0", "no"):
                queryset = queryset.filter(is_active=False)
            else:
                raise serializers.ValidationError({"is_active": "Use true or false."})
        search = self.request.query_params.get("search", "").strip()
        if search:
            mobile_digits = "".join(character for character in search if character.isdigit())
            search_filter = (
                Q(customer_code__icontains=search)
                | Q(display_name__icontains=search)
                | Q(mobile__icontains=search)
                | Q(whatsapp_mobile__icontains=search)
                | Q(email__icontains=search)
                | Q(location__icontains=search)
            )
            if mobile_digits:
                search_filter |= Q(mobile_normalized__icontains=mobile_digits)
            queryset = queryset.filter(search_filter)
        customer_type = self.request.query_params.get("customer_type")
        if customer_type:
            queryset = queryset.filter(customer_type__iexact=customer_type.strip())
        return queryset


class CustomerCommunicationViewSet(viewsets.ModelViewSet):
    serializer_class = CustomerCommunicationSerializer
    permission_classes = [HasConfiguredRolePermission]
    http_method_names = ["get", "post", "head", "options"]
    permission_codes = {
        "list": "crm.communication.view",
        "retrieve": "crm.communication.view",
        "create": "crm.communication.create",
    }

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return CustomerCommunication.objects.none()
        queryset = CustomerCommunication.objects.select_related(
            "customer", "enquiry", "division", "recorded_by"
        )
        division_ids = permission_scope_division_ids(
            profile, self.permission_codes.get(self.action)
        )
        if division_ids is not None:
            queryset = queryset.filter(division_id__in=division_ids)
        params = self.request.query_params
        customer_id = params.get("customer")
        if customer_id:
            queryset = queryset.filter(customer_id=customer_id)
        for key, field in (("division", "division_id"), ("channel", "channel"), ("direction", "direction")):
            value = params.get(key)
            if value:
                queryset = queryset.filter(**{field: value})
        date_from = params.get("date_from")
        date_to = params.get("date_to")
        if date_from:
            queryset = queryset.filter(occurred_at__date__gte=date_from)
        if date_to:
            queryset = queryset.filter(occurred_at__date__lte=date_to)
        return queryset.order_by("-occurred_at", "-id")

    @transaction.atomic
    def perform_create(self, serializer):
        profile = active_staff_profile(self.request.user)
        division = serializer.validated_data["division"]
        if not has_permission(profile, "crm.communication.create", division_id=division.pk):
            raise PermissionDenied("Your role cannot record customer communications in this division.")
        communication = serializer.save(recorded_by=profile)
        AuditEvent.objects.create(
            actor=profile, entity_type="CustomerCommunication",
            entity_id=communication.pk, action="created",
            after_data={
                "customer_id": str(communication.customer_id),
                "division_id": str(division.pk),
                "channel": communication.channel,
                "occurred_at": communication.occurred_at.isoformat(),
            },
        )


class EnquiryViewSet(viewsets.ModelViewSet):
    serializer_class = EnquirySerializer
    permission_classes = [HasConfiguredRolePermission]
    permission_codes = {
        "list": "crm.enquiry.view", "retrieve": "crm.enquiry.view",
        "create": "crm.enquiry.create", "update": "crm.enquiry.update",
        "partial_update": "crm.enquiry.update", "destroy": "crm.enquiry.delete",
        "transition": "crm.enquiry.transition",
    }

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return Enquiry.objects.none()
        qs = Enquiry.objects.select_related("customer", "division", "assigned_to", "created_by")
        division_ids = permission_scope_division_ids(
            profile, self.permission_codes.get(self.action)
        )
        if division_ids is not None:
            qs = qs.filter(division_id__in=division_ids)
        params = self.request.query_params
        for key, field in (("status", "status"), ("source", "source"), ("assigned_to", "assigned_to_id"), ("customer", "customer_id"), ("division", "division_id")):
            value = params.get(key)
            if value:
                qs = qs.filter(**{field: value})
        date_from = params.get("date_from")
        date_to = params.get("date_to")
        if date_from:
            qs = qs.filter(enquiry_date__gte=date_from)
        if date_to:
            qs = qs.filter(enquiry_date__lte=date_to)
        search = params.get("search", "").strip()
        if search:
            qs = qs.filter(
                Q(enquiry_number__icontains=search)
                | Q(customer__display_name__icontains=search)
                | Q(customer__mobile__icontains=search)
                | Q(requested_product_service__icontains=search)
                | Q(notes__icontains=search)
            )
        return qs

    @transaction.atomic
    def perform_create(self, serializer):
        profile = active_staff_profile(self.request.user)
        division_id = serializer.validated_data["division"].pk
        if not has_permission(profile, "crm.enquiry.create", division_id=division_id):
            raise PermissionDenied("Your role cannot create enquiries in this division.")
        enquiry = serializer.save(created_by=profile)
        AuditEvent.objects.create(
            actor=profile, entity_type="Enquiry", entity_id=enquiry.pk,
            action="created",
            after_data={
                "enquiry_number": enquiry.enquiry_number,
                "customer_id": str(enquiry.customer_id),
                "division_id": str(enquiry.division_id),
                "assigned_to_id": str(enquiry.assigned_to_id) if enquiry.assigned_to_id else None,
                "requested_product_service": enquiry.requested_product_service,
            },
        )

    @transaction.atomic
    def perform_update(self, serializer):
        instance = self.get_object()
        before = {
            "assigned_to_id": str(instance.assigned_to_id) if instance.assigned_to_id else None,
            "follow_up_at": instance.follow_up_at.isoformat() if instance.follow_up_at else None,
            "source": instance.source,
            "requested_product_service": instance.requested_product_service,
            "notes": instance.notes,
        }
        enquiry = serializer.save()
        AuditEvent.objects.create(
            actor=active_staff_profile(self.request.user), entity_type="Enquiry",
            entity_id=enquiry.pk, action="updated", before_data=before,
            after_data={
                "assigned_to_id": str(enquiry.assigned_to_id) if enquiry.assigned_to_id else None,
                "follow_up_at": enquiry.follow_up_at.isoformat() if enquiry.follow_up_at else None,
                "source": enquiry.source,
                "requested_product_service": enquiry.requested_product_service,
                "notes": enquiry.notes,
            },
        )

    @transaction.atomic
    def perform_destroy(self, instance):
        from django.db.models import ProtectedError

        profile = active_staff_profile(self.request.user)
        enquiry_id = instance.pk
        snapshot = {
            "enquiry_number": instance.enquiry_number,
            "customer_id": str(instance.customer_id),
            "division_id": str(instance.division_id),
            "status": instance.status,
        }
        try:
            instance.delete()
        except ProtectedError:
            raise serializers.ValidationError({
                "detail": "This enquiry is linked to follow-ups or quotations and cannot be deleted. Close it as Lost instead."
            })
        AuditEvent.objects.create(
            actor=profile, entity_type="Enquiry", entity_id=enquiry_id,
            action="deleted", before_data=snapshot,
        )

    @action(detail=True, methods=["post"], url_path="transition")
    def transition(self, request, pk=None):
        enquiry = self.get_object()
        target = request.data.get("status")
        try:
            updated = transition_enquiry(
                enquiry_id=enquiry.pk,
                target_status=target,
                actor=request.user.staff_profile,
                reason=request.data.get("reason", ""),
            )
        except ValidationError as exc:
            raise serializers.ValidationError(getattr(exc, "message_dict", exc.messages))
        return Response(self.get_serializer(updated).data, status=status.HTTP_200_OK)


class FollowUpViewSet(viewsets.ModelViewSet):
    serializer_class = FollowUpSerializer
    permission_classes = [HasConfiguredRolePermission]
    permission_codes = {
        "list": "crm.followup.view", "retrieve": "crm.followup.view",
        "create": "crm.followup.create", "update": "crm.followup.update",
        "partial_update": "crm.followup.update", "destroy": "crm.followup.delete",
        "complete": "crm.followup.complete",
    }

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return FollowUp.objects.none()
        qs = FollowUp.objects.select_related("enquiry", "assigned_to")
        division_ids = permission_scope_division_ids(
            profile, self.permission_codes.get(self.action)
        )
        if division_ids is not None:
            qs = qs.filter(enquiry__division_id__in=division_ids)
        params = self.request.query_params
        for key, field in (("status", "status"), ("assigned_to", "assigned_to_id"), ("enquiry", "enquiry_id")):
            value = params.get(key)
            if value:
                qs = qs.filter(**{field: value})
        due_from = params.get("due_from")
        due_to = params.get("due_to")
        if due_from:
            qs = qs.filter(due_at__date__gte=due_from)
        if due_to:
            qs = qs.filter(due_at__date__lte=due_to)
        overdue = params.get("overdue")
        if overdue and overdue.lower() in ("true", "1", "yes"):
            qs = qs.filter(status=FollowUp.Status.OPEN, due_at__lt=timezone.now())
        due_today = params.get("due_today")
        if due_today and due_today.lower() in ("true", "1", "yes"):
            qs = qs.filter(status=FollowUp.Status.OPEN, due_at__date=timezone.localdate())
        return qs

    @transaction.atomic
    def perform_create(self, serializer):
        profile = active_staff_profile(self.request.user)
        enquiry = serializer.validated_data["enquiry"]
        if not has_permission(profile, "crm.followup.create", division_id=enquiry.division_id):
            raise PermissionDenied("Your role cannot create follow-ups in this division.")
        follow_up = serializer.save()
        AuditEvent.objects.create(
            actor=profile, entity_type="FollowUp", entity_id=follow_up.pk,
            action="created",
            after_data={
                "enquiry_id": str(follow_up.enquiry_id),
                "assigned_to_id": str(follow_up.assigned_to_id) if follow_up.assigned_to_id else None,
                "due_at": follow_up.due_at.isoformat(),
                "note": follow_up.note,
            },
        )

    @transaction.atomic
    def perform_update(self, serializer):
        instance = self.get_object()
        before = {
            "assigned_to_id": str(instance.assigned_to_id) if instance.assigned_to_id else None,
            "due_at": instance.due_at.isoformat(),
            "note": instance.note,
        }
        follow_up = serializer.save()
        AuditEvent.objects.create(
            actor=active_staff_profile(self.request.user), entity_type="FollowUp",
            entity_id=follow_up.pk, action="updated", before_data=before,
            after_data={
                "assigned_to_id": str(follow_up.assigned_to_id) if follow_up.assigned_to_id else None,
                "due_at": follow_up.due_at.isoformat(),
                "note": follow_up.note,
            },
        )

    @transaction.atomic
    def perform_destroy(self, instance):
        if instance.status != FollowUp.Status.OPEN:
            raise serializers.ValidationError({
                "detail": "Only open follow-ups can be cancelled."
            })
        profile = active_staff_profile(self.request.user)
        before = {
            "status": instance.status,
            "due_at": instance.due_at.isoformat(),
            "note": instance.note,
        }
        instance.status = FollowUp.Status.CANCELLED
        instance.save(update_fields=["status", "updated_at"])
        AuditEvent.objects.create(
            actor=profile, entity_type="FollowUp", entity_id=instance.pk,
            action="cancelled", before_data=before,
            after_data={"status": instance.status},
        )

    @action(detail=True, methods=["post"], url_path="complete")
    def complete(self, request, pk=None):
        follow_up = self.get_object()
        try:
            updated = complete_follow_up(
                follow_up_id=follow_up.pk,
                actor=request.user.staff_profile,
                note=request.data.get("note"),
            )
        except ValidationError as exc:
            raise serializers.ValidationError(getattr(exc, "message_dict", exc.messages))
        return Response(self.get_serializer(updated).data, status=status.HTTP_200_OK)




class DesignRecordViewSet(viewsets.ModelViewSet):
    serializer_class = DesignRecordSerializer
    permission_classes = [IsActiveStaff]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return DesignRecord.objects.none()
        queryset = DesignRecord.objects.select_related(
            "sales_order", "sales_order__division", "assigned_to"
        ).prefetch_related("revisions", "revisions__approvals")
        if is_founder(profile):
            return queryset
        manager_divisions = permission_scope_division_ids(profile, "design.manage")
        if manager_divisions is None:
            return queryset
        scoped = Q(assigned_to=profile)
        if manager_divisions:
            scoped |= Q(sales_order__division_id__in=manager_divisions)
        return queryset.filter(scoped).distinct()

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = active_staff_profile(request.user)
        order = serializer.validated_data["sales_order"]
        if not (is_founder(profile) or has_permission(profile, "design.manage", division_id=order.division_id)):
            raise PermissionDenied("Only a Manager or Founder may create a design record.")
        try:
            record = serializer.save()
        except ValidationError as exc:
            raise serializers.ValidationError(getattr(exc, "message_dict", exc.messages))
        AuditEvent.objects.create(
            actor=profile, entity_type="DesignRecord", entity_id=record.pk,
            action="created",
            after_data={"sales_order_id": str(order.pk), "title": record.title},
        )
        return Response(self.get_serializer(record).data, status=status.HTTP_201_CREATED)

    @transaction.atomic
    def partial_update(self, request, *args, **kwargs):
        record = self.get_object()
        profile = active_staff_profile(request.user)
        if not (is_founder(profile) or has_permission(profile, "design.manage", division_id=record.sales_order.division_id)):
            raise PermissionDenied("Only a Manager or Founder may edit design instructions or assignment.")
        before = {"title": record.title, "instructions": record.instructions,
                  "assigned_to_id": str(record.assigned_to_id) if record.assigned_to_id else None}
        serializer = self.get_serializer(record, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        try:
            record = serializer.save()
        except ValidationError as exc:
            raise serializers.ValidationError(getattr(exc, "message_dict", exc.messages))
        AuditEvent.objects.create(
            actor=profile, entity_type="DesignRecord", entity_id=record.pk,
            action="updated", before_data=before,
            after_data={"title": record.title, "instructions": record.instructions,
                        "assigned_to_id": str(record.assigned_to_id) if record.assigned_to_id else None},
        )
        return Response(self.get_serializer(record).data)

    def update(self, request, *args, **kwargs):
        return self.partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        raise serializers.ValidationError({"detail": "Design records cannot be deleted; preserve revision and approval history."})

    @action(detail=True, methods=["post"], url_path="status")
    @transaction.atomic
    def update_status(self, request, pk=None):
        record = self.get_object()
        profile = active_staff_profile(request.user)
        manager = is_founder(profile) or has_permission(
            profile, "design.manage", division_id=record.sales_order.division_id
        )
        designer = record.assigned_to_id == profile.pk
        if not (manager or designer):
            raise PermissionDenied("Only the assigned designer or an authorized Manager may update design status.")
        allowed = {
            "pending", "assigned", "in_progress", "submitted", "under_review",
            "customer_approval_pending", "revision_required", "approved", "completed",
        }
        target = request.data.get("status")
        if target not in allowed:
            raise serializers.ValidationError({"status": "Unknown design status."})
        if not manager and target not in {"in_progress", "submitted"}:
            raise PermissionDenied("Designers may report In Progress or Submitted; approval statuses are controlled by the Manager workflow.")
        if target == "approved":
            raise serializers.ValidationError({"status": "Use the customer and Manager approval workflow to approve and lock a design revision."})
        before = {"status": record.status}
        record.status = target
        record.save(update_fields=["status", "updated_at"])
        AuditEvent.objects.create(
            actor=profile, entity_type="DesignRecord", entity_id=record.pk,
            action="status_changed", before_data=before,
            after_data={"status": record.status},
        )
        return Response(self.get_serializer(record).data)


class DesignRevisionViewSet(viewsets.ModelViewSet):
    serializer_class = DesignRevisionSerializer
    permission_classes = [IsActiveStaff]
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return DesignRevision.objects.none()
        queryset = DesignRevision.objects.select_related(
            "design_record", "design_record__sales_order", "created_by"
        ).prefetch_related("approvals", "files")
        if not is_founder(profile):
            manager_division_ids = permission_scope_division_ids(profile, "design.manage")
            if manager_division_ids is None:
                return queryset
            scoped = Q(design_record__assigned_to=profile)
            if manager_division_ids:
                scoped |= Q(design_record__sales_order__division_id__in=manager_division_ids)
            queryset = queryset.filter(scoped).distinct()
        return queryset

    def get_serializer_class(self):
        if self.action == "create":
            return DesignRevisionCreateSerializer
        return DesignRevisionSerializer

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = active_staff_profile(request.user)
        try:
            with transaction.atomic():
                record = DesignRecord.objects.select_for_update().get(
                    pk=serializer.validated_data["design_record"].pk
                )
                if record.assigned_to_id != profile.pk and not (
                    is_founder(profile) or has_permission(
                        profile, "design.manage",
                        division_id=record.sales_order.division_id,
                    )
                ):
                    raise PermissionDenied(
                        "Only the assigned designer or an authorized design manager may create a revision."
                    )
                stored_files = serializer.validated_data.pop("_stored_files", [])
                revision_number = (record.revisions.aggregate(value=Max("revision_number"))["value"] or 0) + 1
                revision = DesignRevision.objects.create(
                    design_record=record,
                    revision_number=revision_number,
                    status="pending",
                    dimensions=serializer.validated_data.get("dimensions"),
                    change_summary=serializer.validated_data.get("change_summary", ""),
                    created_by=profile,
                )
                if stored_files:
                    revision.files.add(*stored_files)
                AuditEvent.objects.create(
                    actor=profile, entity_type="DesignRevision", entity_id=revision.pk,
                    action="created",
                    after_data={"design_record_id": str(record.pk),
                                "revision_number": revision_number,
                                "file_count": len(stored_files)},
                )
        except DesignRecord.DoesNotExist:
            raise serializers.ValidationError({"design_record": "Design record not found."})
        except ValidationError as exc:
            raise serializers.ValidationError(getattr(exc, "message_dict", exc.messages))
        return Response(DesignRevisionSerializer(revision).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        raise serializers.ValidationError({"detail": "Design revisions are immutable submissions; create a new revision for changes."})

    @transaction.atomic
    def partial_update(self, request, *args, **kwargs):
        return self.update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        raise serializers.ValidationError({"detail": "Design revisions and their history cannot be deleted."})

    @action(detail=True, methods=["post"], url_path="submit")
    @transaction.atomic
    def submit(self, request, pk=None):
        # Serialize submission with file uploads and approval decisions. The
        # upload and approval workflows lock this same revision row.
        revision = get_object_or_404(
            DesignRevision.objects.select_for_update().select_related(
                "design_record", "design_record__sales_order"
            ),
            pk=self.kwargs.get(self.lookup_url_kwarg or self.lookup_field),
        )
        profile = active_staff_profile(request.user)
        record = revision.design_record
        if record.assigned_to_id != profile.pk and not (
            is_founder(profile) or has_permission(
                profile, "design.manage", division_id=record.sales_order.division_id
            )
        ):
            raise PermissionDenied("Only the assigned designer or authorized Manager may submit this revision.")
        if revision.locked_at is not None or revision.status not in {"pending", "revision_required", "in_progress"}:
            raise serializers.ValidationError({"status": "This revision cannot be submitted in its current state."})
        before = {"status": revision.status, "submitted_at": revision.submitted_at.isoformat() if revision.submitted_at else None}
        revision.status = "submitted"
        revision.submitted_at = timezone.now()
        revision.save(update_fields=["status", "submitted_at", "updated_at"])
        record.status = "submitted"
        record.save(update_fields=["status", "updated_at"])
        AuditEvent.objects.create(
            actor=profile, entity_type="DesignRevision", entity_id=revision.pk,
            action="submitted", before_data=before,
            after_data={"status": revision.status, "submitted_at": revision.submitted_at.isoformat()},
        )
        return Response(DesignRevisionSerializer(revision).data)

    @action(detail=True, methods=["post"], url_path="approval")
    @transaction.atomic
    def approval(self, request, pk=None):
        revision = self.get_object()
        if revision.status != "submitted":
            raise serializers.ValidationError({
                "status": "A design revision must be submitted before approval can be recorded."
            })
        input_serializer = DesignApprovalSubmissionSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        try:
            approval = record_design_approval(
                revision_id=revision.pk,
                actor=request.user.staff_profile,
                **input_serializer.validated_data,
            )
        except ValidationError as exc:
            detail = getattr(exc, "message_dict", None) or exc.messages
            raise serializers.ValidationError(detail)
        revision.refresh_from_db()
        record = revision.design_record
        next_record_status = (
            "approved" if revision.locked_at is not None
            else "revision_required" if revision.status == "revision_required"
            else "customer_approval_pending"
        )
        if record.status != next_record_status:
            before = {"status": record.status}
            record.status = next_record_status
            record.save(update_fields=["status", "updated_at"])
            AuditEvent.objects.create(
                actor=request.user.staff_profile, entity_type="DesignRecord",
                entity_id=record.pk, action="status_changed",
                before_data=before, after_data={"status": record.status},
            )
        return Response(
            DesignApprovalReadSerializer(approval).data,
            status=status.HTTP_201_CREATED,
        )



class FounderAuditEventViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsActiveStaff]

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if not is_founder(profile):
            from .models import AuditEvent
            return AuditEvent.objects.none()
        from .models import AuditEvent
        queryset = AuditEvent.objects.select_related("actor").all()
        params = self.request.query_params
        for key, field in (
            ("entity_type", "entity_type"),
            ("action", "action"),
            ("actor", "actor_id"),
        ):
            value = params.get(key)
            if value:
                queryset = queryset.filter(**{field: value})
        entity_id = params.get("entity_id")
        if entity_id:
            queryset = queryset.filter(entity_id=entity_id)
        date_from = params.get("date_from")
        date_to = params.get("date_to")
        if date_from:
            queryset = queryset.filter(occurred_at__date__gte=date_from)
        if date_to:
            queryset = queryset.filter(occurred_at__date__lte=date_to)
        return queryset.order_by("-occurred_at", "-id")

    def list(self, request, *args, **kwargs):
        profile = active_staff_profile(request.user)
        if not is_founder(profile):
            raise PermissionDenied("Audit history is available only to Founder.")
        from .models import AuditEvent
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        rows = page if page is not None else queryset[:100]
        data = [{
            "id": str(item.pk),
            "actor": str(item.actor_id) if item.actor_id else None,
            "actor_name": item.actor.display_name if item.actor_id else "System",
            "entity_type": item.entity_type,
            "entity_id": str(item.entity_id),
            "action": item.action,
            "occurred_at": item.occurred_at.isoformat(),
            "before_data": item.before_data,
            "after_data": item.after_data,
            "reason": item.reason,
            "request_id": item.request_id,
        } for item in rows]
        if page is not None:
            return self.get_paginated_response(data)
        return Response(data)
