from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError as APIValidationError
from rest_framework.response import Response

from .models import AuditEvent, Department, DepartmentRevenueAllocation, JobCard, OrderAssignment, OrderItem, OrderStatusEvent, PaymentRecord, ProductionStage, Quotation, SalesOrder, StaffProfile
from .permissions import (
    IsActiveStaff, active_staff_profile, has_permission, is_founder,
    permission_scope_division_ids,
)
from .sales_order_serializers import SalesOrderCreateSerializer, SalesOrderSerializer


class SalesOrderViewSet(viewsets.ModelViewSet):
    permission_classes = [IsActiveStaff]
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return SalesOrder.objects.none()
        queryset = SalesOrder.objects.select_related(
            "customer", "division", "quotation", "created_by"
        ).prefetch_related("items", "assignments__staff", "assignments__assigned_by", "payment_records__recorded_by", "status_events", "design_records__revisions__approvals")
        division_ids = permission_scope_division_ids(profile, "sales_order.view")
        if division_ids is not None:
            queryset = queryset.filter(division_id__in=division_ids)
        return queryset

    def get_serializer_class(self):
        return SalesOrderCreateSerializer if self.action == "create" else SalesOrderSerializer

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = active_staff_profile(request.user)
        quotation = serializer.validated_data["quotation"]
        division_id = quotation.division_id
        if not has_permission(profile, "sales_order.manage", division_id=division_id):
            raise PermissionDenied("Your role cannot create sales orders in this division.")

        total = quotation.total_amount
        advance_percentage = quotation.division.advance_percentage
        if advance_percentage is None:
            raise APIValidationError({
                "advance_percentage": "Configure the division advance percentage in Founder Configuration before creating a sales order."
            })
        required_advance = (total * advance_percentage / Decimal("100")).quantize(Decimal("0.01"))
        initial_status = (
            SalesOrder.Status.ADVANCE_PENDING
            if required_advance > 0 else SalesOrder.Status.DESIGN
        )
        order = SalesOrder.objects.create(
            order_number=serializer.validated_data["order_number"],
            customer=quotation.customer,
            division=quotation.division,
            quotation=quotation,
            status=initial_status,
            order_date=serializer.validated_data.get("order_date") or timezone.localdate(),
            delivery_due_date=serializer.validated_data.get("delivery_due_date"),
            installation_required=serializer.validated_data.get("installation_required", False),
            installation_address=serializer.validated_data.get("installation_address", ""),
            subtotal=quotation.subtotal,
            discount_amount=quotation.discount_amount,
            tax_amount=quotation.tax_amount,
            grand_total=total,
            advance_required=required_advance,
            advance_received=Decimal("0.00"),
            balance_due=total,
            created_by=profile,
        )
        for item in quotation.items.all().order_by("line_number"):
            OrderItem.objects.create(
                sales_order=order,
                line_number=item.line_number,
                description=item.description,
                quantity=item.quantity,
                unit=item.unit,
                dimensions=item.dimensions,
                unit_price=item.unit_price,
                line_total=item.line_total,
                requirements="",
            )
        OrderStatusEvent.objects.create(
            sales_order=order, from_status="", to_status=order.status,
            changed_by=profile, reason="Created from accepted quotation.",
        )
        AuditEvent.objects.create(
            actor=profile, entity_type="SalesOrder", entity_id=order.pk,
            action="created",
            after_data={
                "order_number": order.order_number,
                "quotation_id": str(quotation.pk),
                "grand_total": str(total),
                "advance_required": str(required_advance),
            },
        )
        return Response(SalesOrderSerializer(order).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        raise APIValidationError({"detail": "Sales orders are changed only through controlled lifecycle actions."})

    def partial_update(self, request, *args, **kwargs):
        return self.update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        raise APIValidationError({"detail": "Sales orders cannot be deleted; preserve the commercial and audit history."})

    @action(detail=True, methods=["post"], url_path="assign-staff")
    @transaction.atomic
    def assign_staff(self, request, pk=None):
        order = self.get_object()
        order = SalesOrder.objects.select_for_update().get(pk=order.pk)
        profile = active_staff_profile(request.user)
        if not has_permission(profile, "sales_order.manage", division_id=order.division_id):
            raise PermissionDenied("Your role cannot assign staff to orders in this division.")
        staff_id = request.data.get("staff")
        assignment_type = str(request.data.get("assignment_type", "")).strip()
        if not staff_id:
            raise APIValidationError({"staff": "Select a staff member."})
        if not assignment_type or len(assignment_type) > 40:
            raise APIValidationError({"assignment_type": "Enter an assignment type (maximum 40 characters)."})
        staff = StaffProfile.objects.filter(
            pk=staff_id, employment_status=StaffProfile.EmploymentStatus.ACTIVE,
            divisions__id=order.division_id,
        ).distinct().first()
        if staff is None:
            raise APIValidationError({"staff": "Select active staff belonging to this order's division."})
        if OrderAssignment.objects.filter(
            sales_order=order, staff=staff, assignment_type=assignment_type,
            unassigned_at__isnull=True,
        ).exists():
            raise APIValidationError({"staff": "This staff member already has an active assignment of this type."})
        assignment = OrderAssignment.objects.create(
            sales_order=order, staff=staff, assignment_type=assignment_type,
            assigned_by=profile,
        )
        AuditEvent.objects.create(
            actor=profile, entity_type="SalesOrder", entity_id=order.pk,
            action="order_staff_assigned",
            after_data={"assignment_id": str(assignment.pk), "staff_id": str(staff.pk),
                        "staff_name": staff.display_name, "assignment_type": assignment_type},
        )
        order = self.get_queryset().get(pk=order.pk)
        return Response(SalesOrderSerializer(order).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path=r"assignments/(?P<assignment_id>[^/.]+)/unassign")
    @transaction.atomic
    def unassign_staff(self, request, pk=None, assignment_id=None):
        order = self.get_object()
        profile = active_staff_profile(request.user)
        if not has_permission(profile, "sales_order.manage", division_id=order.division_id):
            raise PermissionDenied("Your role cannot change staff assignments in this division.")
        assignment = OrderAssignment.objects.select_for_update().filter(
            pk=assignment_id, sales_order=order, unassigned_at__isnull=True,
        ).select_related("staff").first()
        if assignment is None:
            raise APIValidationError({"assignment": "Active assignment not found."})
        assignment.unassigned_at = timezone.now()
        assignment.save(update_fields=["unassigned_at"])
        AuditEvent.objects.create(
            actor=profile, entity_type="SalesOrder", entity_id=order.pk,
            action="order_staff_unassigned",
            before_data={"assignment_id": str(assignment.pk), "staff_id": str(assignment.staff_id),
                         "staff_name": assignment.staff.display_name, "assignment_type": assignment.assignment_type},
        )
        order = self.get_queryset().get(pk=order.pk)
        return Response(SalesOrderSerializer(order).data)

    @action(detail=True, methods=["post"], url_path="record-advance")
    @transaction.atomic
    def record_advance(self, request, pk=None):
        order = self.get_object()
        order = SalesOrder.objects.select_for_update().get(pk=order.pk)
        profile = active_staff_profile(request.user)
        if not has_permission(profile, "sales_order.manage", division_id=order.division_id):
            raise PermissionDenied("Your role cannot record advances for this division.")
        try:
            amount = Decimal(str(request.data.get("amount", "")))
        except Exception:
            raise APIValidationError({"amount": "Enter a valid advance amount."})
        if amount <= 0:
            raise APIValidationError({"amount": "Advance amount must be greater than zero."})
        if order.status != SalesOrder.Status.ADVANCE_PENDING:
            raise APIValidationError({"status": "Advance can only be recorded while the order is awaiting advance."})
        if order.advance_received + amount > order.grand_total:
            raise APIValidationError({"amount": "Total advance cannot exceed the order value."})
        payment_method = str(request.data.get("payment_method", "")).strip()
        if payment_method not in {PaymentRecord.PaymentMethod.CASH, PaymentRecord.PaymentMethod.BANK, PaymentRecord.PaymentMethod.UPI, PaymentRecord.PaymentMethod.OTHER}:
            raise APIValidationError({"payment_method": "Select Cash, Bank, UPI or Other."})
        payment_notes = str(request.data.get("notes","")).strip()
        before = {"advance_received": str(order.advance_received), "balance_due": str(order.balance_due)}
        order.advance_received += amount
        PaymentRecord.objects.create(sales_order=order, payment_type=PaymentRecord.PaymentType.ADVANCE,
            amount=amount, payment_method=payment_method, recorded_by=profile, notes=payment_notes)
        order.balance_due = max(Decimal("0.00"), order.grand_total - order.advance_received)
        if order.advance_required is not None and order.advance_received >= order.advance_required:
            order.status = SalesOrder.Status.DESIGN
        order.save(update_fields=["advance_received", "balance_due", "status", "updated_at"])
        AuditEvent.objects.create(
            actor=profile, entity_type="SalesOrder", entity_id=order.pk,
            action="advance_recorded", before_data=before,
            after_data={"amount": str(amount), "payment_method": payment_method, "notes": payment_notes,
                        "advance_received": str(order.advance_received), "balance_due": str(order.balance_due), "status": order.status},
        )
        if order.status == SalesOrder.Status.DESIGN:
            OrderStatusEvent.objects.create(
                sales_order=order, from_status=SalesOrder.Status.ADVANCE_PENDING,
                to_status=SalesOrder.Status.DESIGN, changed_by=profile,
                reason="Required advance received.",
            )
        return Response(SalesOrderSerializer(order).data)

    @action(detail=True, methods=["post"], url_path="record-payment")
    @transaction.atomic
    def record_payment(self, request, pk=None):
        order = self.get_object()
        order = SalesOrder.objects.select_for_update().get(pk=order.pk)
        profile = active_staff_profile(request.user)
        if not has_permission(profile, "sales_order.manage", division_id=order.division_id):
            raise PermissionDenied("Your role cannot record payments for this division.")
        if order.status in {SalesOrder.Status.CLOSED, SalesOrder.Status.CANCELLED}:
            raise APIValidationError({"status": "Payments cannot be recorded against a closed or cancelled order."})
        try:
            amount = Decimal(str(request.data.get("amount", "")))
        except Exception:
            raise APIValidationError({"amount": "Enter a valid payment amount."})
        if amount <= 0:
            raise APIValidationError({"amount": "Payment amount must be greater than zero."})
        if amount > order.balance_due:
            raise APIValidationError({"amount": "Payment cannot exceed the outstanding balance."})
        payment_method = str(request.data.get("payment_method", "")).strip()
        if payment_method not in {PaymentRecord.PaymentMethod.CASH, PaymentRecord.PaymentMethod.BANK, PaymentRecord.PaymentMethod.UPI, PaymentRecord.PaymentMethod.OTHER}:
            raise APIValidationError({"payment_method": "Select Cash, Bank, UPI or Other."})
        payment_notes = str(request.data.get("notes","")).strip()
        before = {"balance_due": str(order.balance_due)}
        order.balance_due -= amount
        PaymentRecord.objects.create(sales_order=order, payment_type=PaymentRecord.PaymentType.PAYMENT,
            amount=amount, payment_method=payment_method, recorded_by=profile, notes=payment_notes)
        order.save(update_fields=["balance_due", "updated_at"])
        AuditEvent.objects.create(
            actor=profile, entity_type="SalesOrder", entity_id=order.pk,
            action="payment_recorded", before_data=before,
            after_data={"amount": str(amount), "payment_method": payment_method, "notes": payment_notes, "balance_due": str(order.balance_due)},
        )
        return Response(SalesOrderSerializer(order).data)

    @action(detail=True, methods=["post"], url_path="approve-credit")
    @transaction.atomic
    def approve_credit(self, request, pk=None):
        order = self.get_object()
        profile = active_staff_profile(request.user)
        if not is_founder(profile):
            raise PermissionDenied("Only the Founder may approve a credit exception.")
        if order.status in {SalesOrder.Status.CLOSED, SalesOrder.Status.CANCELLED}:
            raise APIValidationError({"status": "Credit exceptions cannot be approved for closed or cancelled orders."})
        if order.balance_due <= 0:
            raise APIValidationError({"balance_due": "A credit exception is unnecessary when no balance is due."})
        if order.approved_credit:
            raise APIValidationError({"approved_credit": "Credit exception is already approved."})
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise APIValidationError({"reason": "A reason is required for a credit exception."})
        order.approved_credit = True
        order.save(update_fields=["approved_credit", "updated_at"])
        AuditEvent.objects.create(
            actor=profile, entity_type="SalesOrder", entity_id=order.pk,
            action="credit_exception_approved",
            after_data={"approved_credit": True}, reason=reason,
        )
        return Response(SalesOrderSerializer(order).data)

    @action(detail=True, methods=["post"], url_path="transition")
    @transaction.atomic
    def transition(self, request, pk=None):
        order = self.get_object()
        order = SalesOrder.objects.select_for_update().get(pk=order.pk)
        profile = active_staff_profile(request.user)
        if not has_permission(profile, "sales_order.transition", division_id=order.division_id):
            raise PermissionDenied("Your role cannot transition sales orders in this division.")
        target = request.data.get("status")
        normal = {
            SalesOrder.Status.DESIGN: {SalesOrder.Status.CUSTOMER_APPROVAL},
            SalesOrder.Status.CUSTOMER_APPROVAL: {SalesOrder.Status.MATERIAL_ALLOCATION},
            SalesOrder.Status.MATERIAL_ALLOCATION: {SalesOrder.Status.PRODUCTION},
            SalesOrder.Status.PRODUCTION: {SalesOrder.Status.FINISHING},
            SalesOrder.Status.FINISHING: {SalesOrder.Status.QC},
            SalesOrder.Status.QC: {SalesOrder.Status.PACKING},
            SalesOrder.Status.PACKING: {SalesOrder.Status.DELIVERY},
            SalesOrder.Status.DELIVERY: {SalesOrder.Status.FINAL_PAYMENT},
            SalesOrder.Status.FINAL_PAYMENT: {SalesOrder.Status.CLOSED},
        }
        if order.status == SalesOrder.Status.ON_HOLD:
            # Resume only to the exact state the order was in before it was put on hold.
            previous_event = order.status_events.order_by("-changed_at", "-pk").first()
            resume_status = previous_event.from_status if previous_event else ""
            allowed = (
                target == resume_status
                and target not in {
                    "", SalesOrder.Status.ON_HOLD,
                    SalesOrder.Status.CANCELLED, SalesOrder.Status.CLOSED,
                }
            )
        elif target in {SalesOrder.Status.ON_HOLD, SalesOrder.Status.CANCELLED}:
            allowed = order.status not in {SalesOrder.Status.CLOSED, SalesOrder.Status.CANCELLED}
        else:
            allowed = target in normal.get(order.status, set())
        if not allowed:
            raise APIValidationError({"status": "This sales order lifecycle transition is not allowed."})

        if target == SalesOrder.Status.CUSTOMER_APPROVAL:
            latest = order.design_records.order_by("-created_at").first()
            if latest is None or not latest.revisions.filter(
                approvals__reviewer_type="customer",
                approvals__decision="approved",
            ).exists():
                raise APIValidationError({"status": "Recorded customer approval is required before this transition."})
        if target == SalesOrder.Status.PRODUCTION:
            latest = order.design_records.order_by("-created_at").first()
            if latest is None or not latest.revisions.filter(
                status="approved", locked_at__isnull=False
            ).exists():
                raise APIValidationError({"status": "Production requires a customer- and Manager-approved locked design revision."})
            if not JobCard.objects.filter(sales_order=order).exists():
                raise APIValidationError({"status": "A Job Card linked to the approved design is required before production."})
        if target == SalesOrder.Status.FINISHING:
            required_codes = (
                "acrylic-laser-cutting", "wood-cnc-cutting", "assembly-sticking",
                "polishing-painting", "electrical-led",
            )
            for job in JobCard.objects.filter(sales_order=order):
                completed_codes = set(job.stages.filter(
                    status=ProductionStage.Status.COMPLETED
                ).values_list("stage_code", flat=True))
                missing = [code for code in required_codes if code not in completed_codes]
                if missing:
                    raise APIValidationError({
                        "status": "All cutting, assembly, polishing and electrical production stages must be completed before finishing.",
                        "job_card_id": str(job.pk),
                        "incomplete_stages": missing,
                    })
        if target == SalesOrder.Status.QC:
            if not JobCard.objects.filter(
                sales_order=order,
                stages__stage_code="final-assembly-qc",
                stages__status=ProductionStage.Status.COMPLETED,
            ).exists():
                raise APIValidationError({"status": "The Job Card final assembly / QC stage must be completed before QC clearance."})
        if target == SalesOrder.Status.DELIVERY:
            if order.status != SalesOrder.Status.PACKING:
                raise APIValidationError({"status": "QC clearance and packing must be completed before delivery."})
            if not JobCard.objects.filter(
                sales_order=order,
                stages__stage_code="packing-installation",
                stages__status=ProductionStage.Status.COMPLETED,
            ).exists():
                raise APIValidationError({"status": "Job Card packing / installation stage must be completed before delivery."})
            if order.balance_due > 0 and not order.approved_credit:
                raise APIValidationError({"status": "Final payment is required before delivery unless the Founder approved a credit exception."})
        if target == SalesOrder.Status.CLOSED and order.balance_due > 0:
            raise APIValidationError({"status": "An order cannot close while a balance remains due."})

        before = order.status
        order.status = target
        update_fields = ["status", "updated_at"]
        if target == SalesOrder.Status.CLOSED:
            order.closed_at = timezone.now()
            update_fields.append("closed_at")
        order.save(update_fields=update_fields)
        reason = str(request.data.get("reason", "")).strip()
        OrderStatusEvent.objects.create(
            sales_order=order, from_status=before, to_status=target,
            changed_by=profile, reason=reason,
        )
        AuditEvent.objects.create(
            actor=profile, entity_type="SalesOrder", entity_id=order.pk,
            action="status_changed", before_data={"status": before},
            after_data={"status": target}, reason=reason,
        )
        return Response(SalesOrderSerializer(order).data)


    @action(detail=True, methods=["get", "post"], url_path="department-revenue-allocation")
    @transaction.atomic
    def department_revenue_allocation(self, request, pk=None):
        order = self.get_object()
        profile = active_staff_profile(request.user)
        order = SalesOrder.objects.select_for_update().get(pk=order.pk)
        latest_revision = DepartmentRevenueAllocation.objects.filter(
            sales_order=order
        ).order_by("-revision").values_list("revision", flat=True).first()

        if request.method == "GET":
            if latest_revision is None:
                return Response({
                    "status": "pending_allocation", "revision": None,
                    "allocated_total": "0.00", "order_total": str(order.grand_total), "lines": [],
                })
            lines = DepartmentRevenueAllocation.objects.filter(
                sales_order=order, revision=latest_revision
            ).select_related("department", "allocated_by").order_by("department__name")
            total = sum((line.amount for line in lines), Decimal("0.00"))
            return Response({
                "status": "allocated", "revision": latest_revision,
                "allocated_total": str(total), "order_total": str(order.grand_total),
                "lines": [{
                    "id": str(line.pk), "department": str(line.department_id),
                    "department_name": line.department.name, "amount": str(line.amount),
                    "allocated_by": line.allocated_by.display_name,
                    "allocated_at": line.allocated_at.isoformat(),
                } for line in lines],
            })

        if not is_founder(profile):
            raise PermissionDenied("Only the Founder may allocate or revise sales-order revenue.")
        raw_lines = request.data.get("allocations")
        if not isinstance(raw_lines, list) or not raw_lines:
            raise APIValidationError({"allocations": "Provide at least one department allocation."})

        parsed = []
        seen = set()
        total = Decimal("0.00")
        for index, item in enumerate(raw_lines):
            if not isinstance(item, dict):
                raise APIValidationError({"allocations": f"Allocation row {index + 1} must be an object."})
            department_id = item.get("department")
            try:
                amount = Decimal(str(item.get("amount", "")))
            except Exception:
                raise APIValidationError({"allocations": f"Allocation row {index + 1} has an invalid amount."})
            if not amount.is_finite() or amount <= 0 or amount.quantize(Decimal("0.01")) != amount:
                raise APIValidationError({"allocations": f"Allocation row {index + 1} must have a positive amount with at most two decimal places."})
            if not department_id or str(department_id) in seen:
                raise APIValidationError({"allocations": "Each department must appear exactly once."})
            seen.add(str(department_id))
            parsed.append((department_id, amount))
            total += amount

        if total != order.grand_total:
            raise APIValidationError({
                "allocations": f"Allocation total must equal the sales order total ({order.grand_total}).",
                "allocated_total": str(total), "order_total": str(order.grand_total),
            })
        departments = {
            str(item.pk): item for item in Department.objects.filter(
                pk__in=[department_id for department_id, _ in parsed],
                division_id=order.division_id, is_active=True,
            )
        }
        if len(departments) != len(parsed):
            raise APIValidationError({
                "allocations": "Every selected department must be active and belong to this sales order's division."
            })

        revision = (latest_revision or 0) + 1
        previous_total = None
        if latest_revision:
            previous_total = str(sum(
                DepartmentRevenueAllocation.objects.filter(
                    sales_order=order, revision=latest_revision
                ).values_list("amount", flat=True), Decimal("0.00")
            ))
        created = []
        for department_id, amount in parsed:
            created.append(DepartmentRevenueAllocation.objects.create(
                sales_order=order, department=departments[str(department_id)],
                revision=revision, amount=amount, allocated_by=profile,
            ))
        AuditEvent.objects.create(
            actor=profile, entity_type="SalesOrder", entity_id=order.pk,
            action="department_revenue_allocated",
            before_data={"revision": latest_revision, "allocated_total": previous_total},
            after_data={
                "revision": revision, "allocated_total": str(total),
                "allocations": [
                    {"department_id": str(line.department_id), "department_name": line.department.name,
                     "amount": str(line.amount)} for line in created
                ],
            },
            reason=str(request.data.get("reason", "")).strip(),
        )
        return Response({
            "status": "allocated", "revision": revision,
            "allocated_total": str(total), "order_total": str(order.grand_total),
            "lines": [{
                "id": str(line.pk), "department": str(line.department_id),
                "department_name": line.department.name, "amount": str(line.amount),
                "allocated_by": line.allocated_by.display_name,
                "allocated_at": line.allocated_at.isoformat(),
            } for line in created],
        }, status=status.HTTP_201_CREATED)
