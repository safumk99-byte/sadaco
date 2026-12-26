from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .services import record_design_approval
from .site_visit_models import SiteVisit
from .site_visit_services import complete_site_visit, decide_site_visit, submit_site_visit_for_approval

from .models import (
    AuditEvent, Customer, Department, DepartmentRevenueAllocation, DesignRecord, DesignRevision, Division, JobCard, OrderAssignment, OrderStatusEvent, Permission, ProductionStage, Quotation,
    QuotationItem, Role, RolePermission, SalesOrder, StaffDivision,
    StaffProfile, StaffRole, PaymentRecord,
)


class SalesOrderAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.division = Division.objects.create(code="order-api", name="Order API Division", advance_percentage=Decimal("50.00"))
        User = get_user_model()
        self.manager_user = User.objects.create_user(username="order-manager", password="test-password-123")
        self.founder_user = User.objects.create_user(username="order-founder", password="test-password-123")
        self.manager = StaffProfile.objects.create(user=self.manager_user, display_name="Order Manager")
        self.founder = StaffProfile.objects.create(user=self.founder_user, display_name="Order Founder")
        StaffDivision.objects.create(staff=self.manager, division=self.division)
        role = Role.objects.create(code="order-api-manager", name="Order API Manager")
        StaffRole.objects.create(staff=self.manager, role=role, division=self.division)
        for code in ("sales_order.view", "sales_order.manage", "sales_order.transition", "crm.customer.view", "quotation.view", "quotation.manage", "interior.sitevisit.view", "interior.sitevisit.record", "interior.sitevisit.approve"):
            permission, _ = Permission.objects.get_or_create(
                code=code, defaults={"description": f"Sales order test permission {code}"}
            )
            RolePermission.objects.get_or_create(role=role, permission=permission)
        founder_role = Role.objects.create(code="founder", name="Founder")
        StaffRole.objects.create(staff=self.founder, role=founder_role)
        self.customer = Customer.objects.create(
            customer_code="ORDER-CUSTOMER-1", display_name="Order Customer"
        )
        self.quotation = Quotation.objects.create(
            quotation_number="QT-ORDER-001", customer=self.customer,
            division=self.division, status=Quotation.Status.ACCEPTED,
            subtotal=Decimal("1000.00"), discount_amount=Decimal("0.00"),
            tax_amount=Decimal("0.00"), total_amount=Decimal("1000.00"),
            prepared_by=self.manager,
        )
        QuotationItem.objects.create(
            quotation=self.quotation, line_number=1, description="Custom sign",
            quantity=Decimal("1.000"), unit="piece",
            unit_price=Decimal("1000.00"), line_total=Decimal("1000.00"),
        )
        self.client.force_authenticate(self.manager_user)

    def test_accepted_quotation_creates_order_with_fifty_percent_advance_and_copied_items(self):
        response = self.client.post(
            "/api/sales-orders/",
            {"order_number": "SO-API-001", "quotation": str(self.quotation.pk)},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["status"], SalesOrder.Status.ADVANCE_PENDING)
        self.assertEqual(response.data["advance_required"], "500.00")
        self.assertEqual(response.data["balance_due"], "1000.00")
        self.assertEqual(len(response.data["items"]), 1)
        order = SalesOrder.objects.get(pk=response.data["id"])
        self.assertTrue(OrderStatusEvent.objects.filter(
            sales_order=order, to_status=SalesOrder.Status.ADVANCE_PENDING
        ).exists())
        self.assertTrue(AuditEvent.objects.filter(
            entity_type="SalesOrder", entity_id=order.pk, action="created"
        ).exists())

    def test_approved_site_visit_to_accepted_quotation_and_sales_order_api_lifecycle(self):
        visit_response = self.client.post(
            "/api/interior/site-visits/",
            {
                "division": str(self.division.pk),
                "customer": str(self.customer.pk),
                "visit_reference": "SV-END-TO-END-001",
                "scheduled_at": (timezone.now() + timezone.timedelta(days=1)).isoformat(),
                "site_address": "Customer installation site",
            },
            format="json",
        )
        self.assertEqual(visit_response.status_code, 201, visit_response.data)
        visit_id = visit_response.data["id"]
        visit = complete_site_visit(
            visit_id=visit_id, actor=self.manager, visited_at=timezone.now(),
            measurements={"wall_width_mm": 2400, "wall_height_mm": 1800},
            visit_report="Measured and verified at customer site.",
            wall_space_condition="Sound wall surface.",
        )
        self.assertEqual(visit.status, SiteVisit.Status.COMPLETED)
        visit = submit_site_visit_for_approval(visit_id=visit.pk, actor=self.manager)
        visit = decide_site_visit(
            visit_id=visit.pk, actor=self.manager, approve=True,
            note="Measurements reviewed and approved.",
        )
        self.assertEqual(visit.status, SiteVisit.Status.APPROVED)

        quotation_response = self.client.post(
            "/api/quotations/",
            {
                "quotation_number": "QT-END-TO-END-001",
                "customer": str(self.customer.pk),
                "division": str(self.division.pk),
                "site_visit": str(visit.pk),
                "discount_amount": "0.00",
                "tax_rate": "0.0000",
                "currency": "INR",
                "items": [{
                    "line_number": 1,
                    "description": "Custom fabricated sign",
                    "dimensions": {"width_mm": 2400, "height_mm": 1800},
                    "quantity": "1.000",
                    "unit": "piece",
                    "material_cost": "400.00",
                    "labour_cost": "150.00",
                    "machine_cost": "100.00",
                    "finishing_cost": "50.00",
                    "packing_cost": "25.00",
                    "delivery_installation_cost": "75.00",
                    "unit_price": "1000.00",
                }],
            },
            format="json",
        )
        self.assertEqual(quotation_response.status_code, 201, quotation_response.data)
        quotation_id = quotation_response.data["id"]
        self.assertEqual(str(quotation_response.data["site_visit"]), str(visit.pk))
        self.assertEqual(quotation_response.data["subtotal"], "1000.00")

        for target in (Quotation.Status.PENDING, Quotation.Status.SENT, Quotation.Status.ACCEPTED):
            transition = self.client.post(
                f"/api/quotations/{quotation_id}/transition/",
                {"status": target, "reason": "Customer-approved commercial proposal."},
                format="json",
            )
            self.assertEqual(transition.status_code, 200, transition.data)
        self.assertEqual(transition.data["status"], Quotation.Status.ACCEPTED)

        order_response = self.client.post(
            "/api/sales-orders/",
            {
                "order_number": "SO-END-TO-END-001",
                "quotation": str(quotation_id),
                "installation_required": True,
                "installation_address": visit.site_address,
            },
            format="json",
        )
        self.assertEqual(order_response.status_code, 201, order_response.data)
        order = SalesOrder.objects.get(pk=order_response.data["id"])
        self.assertEqual(str(order.quotation_id), str(quotation_id))
        self.assertEqual(order.quotation.site_visit_id, visit.pk)
        self.assertEqual(
            order.quotation.site_visit.measurements,
            {"wall_width_mm": 2400, "wall_height_mm": 1800},
        )
        self.assertEqual(order.items.count(), 1)
        self.assertEqual(order.items.first().description, "Custom fabricated sign")
        self.assertEqual(order.grand_total, Decimal("1000.00"))
        self.assertEqual(order.advance_required, Decimal("500.00"))
        self.assertTrue(AuditEvent.objects.filter(
            entity_type="SiteVisit", entity_id=visit.pk, action="approved"
        ).exists())
        self.assertTrue(AuditEvent.objects.filter(
            entity_type="Quotation", entity_id=quotation_id, action="created"
        ).exists())
        self.assertTrue(AuditEvent.objects.filter(
            entity_type="SalesOrder", entity_id=order.pk, action="created"
        ).exists())

    def test_approved_site_visit_provenance_is_preserved_through_sales_order(self):
        visit = SiteVisit.objects.create(
            division=self.division,
            customer=self.customer,
            visit_reference="SV-ORDER-PROVENANCE",
            scheduled_at=timezone.now(),
            visited_at=timezone.now(),
            site_address="Customer installation site",
            measurements={"wall_width_mm": 2400, "wall_height_mm": 1800},
            visit_report="Site dimensions verified.",
            status=SiteVisit.Status.APPROVED,
            created_by=self.manager,
            decided_by=self.manager,
            decided_at=timezone.now(),
            approved_by=self.manager,
            approved_at=timezone.now(),
            approval_note="Measurements approved.",
        )
        self.quotation.site_visit = visit
        self.quotation.save()

        response = self.client.post(
            "/api/sales-orders/",
            {"order_number": "SO-SITE-VISIT-PROVENANCE", "quotation": str(self.quotation.pk)},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        order = SalesOrder.objects.get(pk=response.data["id"])
        self.assertEqual(order.quotation_id, self.quotation.pk)
        self.assertEqual(order.quotation.site_visit_id, visit.pk)
        self.assertEqual(order.quotation.site_visit.measurements["wall_width_mm"], 2400)

    def test_order_creation_requires_configured_advance_percentage(self):
        self.division.advance_percentage = None
        self.division.save()
        response = self.client.post(
            "/api/sales-orders/",
            {"order_number": "SO-NO-ADVANCE-POLICY", "quotation": str(self.quotation.pk)},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("advance_percentage", response.data)

    def test_order_uses_configured_percentage_instead_of_fixed_rate(self):
        self.division.advance_percentage = Decimal("35.00")
        self.division.save()
        response = self.client.post(
            "/api/sales-orders/",
            {"order_number": "SO-CONFIGURED-ADVANCE", "quotation": str(self.quotation.pk)},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["advance_required"], "350.00")

    def test_sales_order_can_resume_only_to_the_state_before_hold(self):
        create = self.client.post(
            "/api/sales-orders/",
            {"order_number": "SO-RESUME-001", "quotation": str(self.quotation.pk)},
            format="json",
        )
        self.assertEqual(create.status_code, 201, create.data)
        order_id = create.data["id"]
        self.client.post(
            f"/api/sales-orders/{order_id}/record-advance/",
            {"amount": "500.00", "payment_method": "cash"}, format="json",
        )

        hold = self.client.post(
            f"/api/sales-orders/{order_id}/transition/",
            {"status": SalesOrder.Status.ON_HOLD, "reason": "Awaiting customer input"},
            format="json",
        )
        self.assertEqual(hold.status_code, 200, hold.data)
        self.assertEqual(hold.data["status"], SalesOrder.Status.ON_HOLD)

        invalid_resume = self.client.post(
            f"/api/sales-orders/{order_id}/transition/",
            {"status": SalesOrder.Status.PRODUCTION},
            format="json",
        )
        self.assertEqual(invalid_resume.status_code, 400)

        resume = self.client.post(
            f"/api/sales-orders/{order_id}/transition/",
            {"status": SalesOrder.Status.DESIGN, "reason": "Customer input received"},
            format="json",
        )
        self.assertEqual(resume.status_code, 200, resume.data)
        self.assertEqual(resume.data["status"], SalesOrder.Status.DESIGN)
        self.assertTrue(OrderStatusEvent.objects.filter(
            sales_order_id=order_id,
            from_status=SalesOrder.Status.ON_HOLD,
            to_status=SalesOrder.Status.DESIGN,
        ).exists())
        self.assertTrue(AuditEvent.objects.filter(
            entity_type="SalesOrder", entity_id=order_id,
            action="status_changed",
            before_data__status=SalesOrder.Status.ON_HOLD,
            after_data__status=SalesOrder.Status.DESIGN,
        ).exists())

    def test_unaccepted_quotation_cannot_be_converted(self):
        self.quotation.status = Quotation.Status.SENT
        self.quotation.save()
        response = self.client.post(
            "/api/sales-orders/",
            {"order_number": "SO-API-002", "quotation": str(self.quotation.pk)},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_advance_recording_moves_order_to_design_only_after_required_amount(self):
        create = self.client.post(
            "/api/sales-orders/",
            {"order_number": "SO-API-003", "quotation": str(self.quotation.pk)},
            format="json",
        )
        self.assertEqual(create.status_code, 201, create.data)
        order_id = create.data["id"]
        partial = self.client.post(
            f"/api/sales-orders/{order_id}/record-advance/",
            {"amount": "200.00", "payment_method": "cash"}, format="json",
        )
        self.assertEqual(partial.status_code, 200, partial.data)
        self.assertEqual(partial.data["status"], SalesOrder.Status.ADVANCE_PENDING)
        self.assertEqual(partial.data["balance_due"], "800.00")
        complete = self.client.post(
            f"/api/sales-orders/{order_id}/record-advance/",
            {"amount": "300.00", "payment_method": "cash"}, format="json",
        )
        self.assertEqual(complete.status_code, 200, complete.data)
        self.assertEqual(complete.data["status"], SalesOrder.Status.DESIGN)
        self.assertEqual(complete.data["advance_received"], "500.00")

    def test_final_balance_payment_can_be_recorded_after_advance_stage(self):
        create = self.client.post(
            "/api/sales-orders/",
            {"order_number": "SO-API-PAY-001", "quotation": str(self.quotation.pk)},
            format="json",
        )
        self.assertEqual(create.status_code, 201, create.data)
        order_id = create.data["id"]
        advance = self.client.post(
            f"/api/sales-orders/{order_id}/record-advance/",
            {"amount": "500.00", "payment_method": "cash"}, format="json",
        )
        self.assertEqual(advance.status_code, 200, advance.data)
        self.assertEqual(advance.data["status"], SalesOrder.Status.DESIGN)
        payment = self.client.post(
            f"/api/sales-orders/{order_id}/record-payment/",
            {"amount": "500.00", "payment_method": "cash"}, format="json",
        )
        self.assertEqual(payment.status_code, 200, payment.data)
        self.assertEqual(payment.data["balance_due"], "0.00")
        self.assertTrue(AuditEvent.objects.filter(
            entity_type="SalesOrder", entity_id=order_id, action="payment_recorded"
        ).exists())
        records = PaymentRecord.objects.filter(sales_order_id=order_id).order_by("recorded_at")
        self.assertEqual(list(records.values_list("payment_type", flat=True)), [
            PaymentRecord.PaymentType.ADVANCE, PaymentRecord.PaymentType.PAYMENT,
        ])
        customer_history = self.client.get(f"/api/customers/{self.customer.pk}/")
        self.assertEqual(customer_history.status_code, 200, customer_history.data)
        self.assertEqual(len(customer_history.data["order_history"]), 1)
        self.assertEqual(len(customer_history.data["order_history"][0]["payment_history"]), 2)

    def test_customer_approval_and_locked_design_are_required_for_production(self):
        create = self.client.post(
            "/api/sales-orders/",
            {"order_number": "SO-API-DESIGN-001", "quotation": str(self.quotation.pk)},
            format="json",
        )
        self.assertEqual(create.status_code, 201, create.data)
        order = SalesOrder.objects.get(pk=create.data["id"])
        self.client.post(
            f"/api/sales-orders/{order.pk}/record-advance/",
            {"amount": "500.00", "payment_method": "cash"}, format="json",
        )
        design = DesignRecord.objects.create(
            sales_order=order, title="Design approval test"
        )
        revision = DesignRevision.objects.create(
            design_record=design, revision_number=1, status="submitted",
            created_by=self.manager,
        )
        self.client.force_authenticate(self.founder_user)
        customer_approval = record_design_approval(
            revision_id=revision.pk, reviewer_type="customer",
            decision="approved", actor=self.founder,
        )
        customer_transition = self.client.post(
            f"/api/sales-orders/{order.pk}/transition/",
            {"status": SalesOrder.Status.CUSTOMER_APPROVAL}, format="json",
        )
        self.assertEqual(customer_transition.status_code, 200, customer_transition.data)
        allocation = self.client.post(
            f"/api/sales-orders/{order.pk}/transition/",
            {"status": SalesOrder.Status.MATERIAL_ALLOCATION}, format="json",
        )
        self.assertEqual(allocation.status_code, 200, allocation.data)
        blocked = self.client.post(
            f"/api/sales-orders/{order.pk}/transition/",
            {"status": SalesOrder.Status.PRODUCTION}, format="json",
        )
        self.assertEqual(blocked.status_code, 400)
        record_design_approval(
            revision_id=revision.pk, reviewer_type="manager",
            decision="approved", actor=self.founder,
        )
        revision.refresh_from_db()
        self.assertIsNotNone(revision.locked_at)
        department = Department.objects.create(division=self.division, name="Design Test Production")
        JobCard.objects.create(
            job_number="SO-API-DESIGN-JOB-001", sales_order=order,
            approved_design_revision=revision, division=self.division,
            department=department,
        )
        allowed = self.client.post(
            f"/api/sales-orders/{order.pk}/transition/",
            {"status": SalesOrder.Status.PRODUCTION}, format="json",
        )
        self.assertEqual(allowed.status_code, 200, allowed.data)
        revision.refresh_from_db()
        self.assertIsNotNone(revision.locked_at)


    def test_production_qc_and_delivery_require_completed_job_card_stages(self):
        create = self.client.post(
            "/api/sales-orders/",
            {"order_number": "SO-API-STAGES-001", "quotation": str(self.quotation.pk)},
            format="json",
        )
        self.assertEqual(create.status_code, 201, create.data)
        order = SalesOrder.objects.get(pk=create.data["id"])
        self.client.post(
            f"/api/sales-orders/{order.pk}/record-advance/",
            {"amount": "500.00", "payment_method": "cash"}, format="json",
        )
        design = DesignRecord.objects.create(sales_order=order, title="Stage gate design")
        revision = DesignRevision.objects.create(
            design_record=design, revision_number=1, status="submitted",
            created_by=self.manager,
        )
        record_design_approval(
            revision_id=revision.pk, reviewer_type="customer",
            decision="approved", actor=self.founder,
        )
        record_design_approval(
            revision_id=revision.pk, reviewer_type="manager",
            decision="approved", actor=self.founder,
        )
        self.client.force_authenticate(self.founder_user)
        for target in (SalesOrder.Status.CUSTOMER_APPROVAL, SalesOrder.Status.MATERIAL_ALLOCATION):
            response = self.client.post(
                f"/api/sales-orders/{order.pk}/transition/",
                {"status": target}, format="json",
            )
            self.assertEqual(response.status_code, 200, response.data)

        no_job = self.client.post(
            f"/api/sales-orders/{order.pk}/transition/",
            {"status": SalesOrder.Status.PRODUCTION}, format="json",
        )
        self.assertEqual(no_job.status_code, 400, no_job.data)

        department = Department.objects.create(division=self.division, name="Order Production")
        revision.refresh_from_db()
        self.assertIsNotNone(revision.locked_at)
        job = JobCard.objects.create(
            job_number="SO-API-STAGES-JOB-001", sales_order=order,
            approved_design_revision=revision, division=self.division,
            department=department,
        )
        codes = (
            "design", "acrylic-laser-cutting", "wood-cnc-cutting",
            "assembly-sticking", "polishing-painting", "electrical-led",
            "final-assembly-qc", "packing-installation",
        )
        stages = {}
        for sequence, code in enumerate(codes, start=1):
            stages[code] = ProductionStage.objects.create(
                job_card=job, stage_code=code, stage_name=code,
                sequence_number=sequence,
            )
        production = self.client.post(
            f"/api/sales-orders/{order.pk}/transition/",
            {"status": SalesOrder.Status.PRODUCTION}, format="json",
        )
        self.assertEqual(production.status_code, 200, production.data)

        blocked_finishing = self.client.post(
            f"/api/sales-orders/{order.pk}/transition/",
            {"status": SalesOrder.Status.FINISHING}, format="json",
        )
        self.assertEqual(blocked_finishing.status_code, 400, blocked_finishing.data)
        for code in codes[1:6]:
            stage = stages[code]
            stage.status = ProductionStage.Status.COMPLETED
            stage.save()
        finishing = self.client.post(
            f"/api/sales-orders/{order.pk}/transition/",
            {"status": SalesOrder.Status.FINISHING}, format="json",
        )
        self.assertEqual(finishing.status_code, 200, finishing.data)

        blocked_qc = self.client.post(
            f"/api/sales-orders/{order.pk}/transition/",
            {"status": SalesOrder.Status.QC}, format="json",
        )
        self.assertEqual(blocked_qc.status_code, 400, blocked_qc.data)
        stages["final-assembly-qc"].status = ProductionStage.Status.COMPLETED
        stages["final-assembly-qc"].save()
        qc = self.client.post(
            f"/api/sales-orders/{order.pk}/transition/",
            {"status": SalesOrder.Status.QC}, format="json",
        )
        self.assertEqual(qc.status_code, 200, qc.data)
        packing = self.client.post(
            f"/api/sales-orders/{order.pk}/transition/",
            {"status": SalesOrder.Status.PACKING}, format="json",
        )
        self.assertEqual(packing.status_code, 200, packing.data)

        payment = self.client.post(
            f"/api/sales-orders/{order.pk}/record-payment/",
            {"amount": "500.00", "payment_method": "cash"}, format="json",
        )
        self.assertEqual(payment.status_code, 200, payment.data)
        blocked_delivery = self.client.post(
            f"/api/sales-orders/{order.pk}/transition/",
            {"status": SalesOrder.Status.DELIVERY}, format="json",
        )
        self.assertEqual(blocked_delivery.status_code, 400, blocked_delivery.data)
        stages["packing-installation"].status = ProductionStage.Status.COMPLETED
        stages["packing-installation"].save()
        delivery = self.client.post(
            f"/api/sales-orders/{order.pk}/transition/",
            {"status": SalesOrder.Status.DELIVERY}, format="json",
        )
        self.assertEqual(delivery.status_code, 200, delivery.data)

    def test_delivery_is_blocked_before_qc_and_full_payment_or_credit(self):
        create = self.client.post(
            "/api/sales-orders/",
            {"order_number": "SO-API-004", "quotation": str(self.quotation.pk)},
            format="json",
        )
        self.assertEqual(create.status_code, 201, create.data)
        order_id = create.data["id"]
        delivery = self.client.post(
            f"/api/sales-orders/{order_id}/transition/",
            {"status": SalesOrder.Status.DELIVERY}, format="json",
        )
        self.assertEqual(delivery.status_code, 400)

    def test_only_founder_can_approve_credit_exception(self):
        create = self.client.post(
            "/api/sales-orders/",
            {"order_number": "SO-API-005", "quotation": str(self.quotation.pk)},
            format="json",
        )
        self.assertEqual(create.status_code, 201, create.data)
        order_id = create.data["id"]
        denied = self.client.post(
            f"/api/sales-orders/{order_id}/approve-credit/",
            {"reason": "Test credit"}, format="json",
        )
        self.assertEqual(denied.status_code, 403)
        self.client.force_authenticate(self.founder_user)
        approved = self.client.post(
            f"/api/sales-orders/{order_id}/approve-credit/",
            {"reason": "Founder approved documented exception"}, format="json",
        )
        self.assertEqual(approved.status_code, 200, approved.data)
        self.assertTrue(approved.data["approved_credit"])

    def test_order_staff_assignment_history_and_division_scope(self):
        create = self.client.post(
            "/api/sales-orders/",
            {"order_number": "SO-ASSIGN-001", "quotation": str(self.quotation.pk)},
            format="json",
        )
        self.assertEqual(create.status_code, 201, create.data)
        order_id = create.data["id"]
        assigned_user = get_user_model().objects.create_user(username="assigned-staff", password="test-password-123")
        assigned_staff = StaffProfile.objects.create(user=assigned_user, display_name="Assigned Staff")
        StaffDivision.objects.create(staff=assigned_staff, division=self.division)
        response = self.client.post(
            f"/api/sales-orders/{order_id}/assign-staff/",
            {"staff": str(assigned_staff.pk), "assignment_type": "designer"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["assignments"][0]["staff_name"], "Assigned Staff")
        duplicate = self.client.post(
            f"/api/sales-orders/{order_id}/assign-staff/",
            {"staff": str(assigned_staff.pk), "assignment_type": "designer"},
            format="json",
        )
        self.assertEqual(duplicate.status_code, 400)
        assignment = OrderAssignment.objects.get(sales_order_id=order_id)
        unassigned = self.client.post(
            f"/api/sales-orders/{order_id}/assignments/{assignment.pk}/unassign/",
            {}, format="json",
        )
        self.assertEqual(unassigned.status_code, 200, unassigned.data)
        assignment.refresh_from_db()
        self.assertIsNotNone(assignment.unassigned_at)
        self.assertEqual(
            AuditEvent.objects.filter(entity_type="SalesOrder", entity_id=order_id,
                                      action__in=["order_staff_assigned", "order_staff_unassigned"]).count(),
            2,
        )


    def test_department_revenue_allocation_is_founder_only_and_requires_exact_order_total(self):
        order_response = self.client.post(
            "/api/sales-orders/",
            {"order_number": "SO-DEPT-ALLOC-001", "quotation": str(self.quotation.pk)},
            format="json",
        )
        self.assertEqual(order_response.status_code, 201, order_response.data)
        order_id = order_response.data["id"]
        first = Department.objects.create(division=self.division, name="Creatives")
        second = Department.objects.create(division=self.division, name="CNC")

        denied = self.client.post(
            f"/api/sales-orders/{order_id}/department-revenue-allocation/",
            {"allocations": [
                {"department": str(first.pk), "amount": "600.00"},
                {"department": str(second.pk), "amount": "400.00"},
            ]}, format="json",
        )
        self.assertEqual(denied.status_code, 403)

        self.client.force_authenticate(self.founder_user)
        invalid = self.client.post(
            f"/api/sales-orders/{order_id}/department-revenue-allocation/",
            {"allocations": [
                {"department": str(first.pk), "amount": "600.00"},
                {"department": str(second.pk), "amount": "399.99"},
            ]}, format="json",
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(DepartmentRevenueAllocation.objects.filter(sales_order_id=order_id).count(), 0)

        created = self.client.post(
            f"/api/sales-orders/{order_id}/department-revenue-allocation/",
            {"allocations": [
                {"department": str(first.pk), "amount": "600.00"},
                {"department": str(second.pk), "amount": "400.00"},
            ], "reason": "Founder approved department revenue split."},
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["allocated_total"], "1000.00")
        self.assertEqual(created.data["revision"], 1)
        self.assertEqual(len(created.data["lines"]), 2)

        revised = self.client.post(
            f"/api/sales-orders/{order_id}/department-revenue-allocation/",
            {"allocations": [
                {"department": str(first.pk), "amount": "700.00"},
                {"department": str(second.pk), "amount": "300.00"},
            ], "reason": "Corrected allocation after Founder review."},
            format="json",
        )
        self.assertEqual(revised.status_code, 201, revised.data)
        self.assertEqual(revised.data["revision"], 2)
        self.assertEqual(DepartmentRevenueAllocation.objects.filter(sales_order_id=order_id).count(), 4)
        self.assertEqual(
            AuditEvent.objects.filter(
                entity_type="SalesOrder", entity_id=order_id,
                action="department_revenue_allocated",
            ).count(),
            2,
        )
        current = self.client.get(
            f"/api/sales-orders/{order_id}/department-revenue-allocation/"
        )
        self.assertEqual(current.status_code, 200)
        self.assertEqual(current.data["revision"], 2)
        self.assertEqual(
            {line["department_name"]: line["amount"] for line in current.data["lines"]},
            {"Creatives": "700.00", "CNC": "300.00"},
        )

    def test_department_revenue_allocation_rejects_foreign_division_and_duplicate_departments(self):
        order_response = self.client.post(
            "/api/sales-orders/",
            {"order_number": "SO-DEPT-ALLOC-002", "quotation": str(self.quotation.pk)},
            format="json",
        )
        self.assertEqual(order_response.status_code, 201, order_response.data)
        order_id = order_response.data["id"]
        foreign_division = Division.objects.create(code="other-division", name="Other Division")
        foreign_department = Department.objects.create(division=foreign_division, name="Other Department")
        local_department = Department.objects.create(division=self.division, name="Local Department")
        self.client.force_authenticate(self.founder_user)

        foreign = self.client.post(
            f"/api/sales-orders/{order_id}/department-revenue-allocation/",
            {"allocations": [{"department": str(foreign_department.pk), "amount": "1000.00"}]},
            format="json",
        )
        self.assertEqual(foreign.status_code, 400)
        duplicate = self.client.post(
            f"/api/sales-orders/{order_id}/department-revenue-allocation/",
            {"allocations": [
                {"department": str(local_department.pk), "amount": "500.00"},
                {"department": str(local_department.pk), "amount": "500.00"},
            ]}, format="json",
        )
        self.assertEqual(duplicate.status_code, 400)
        self.assertEqual(DepartmentRevenueAllocation.objects.filter(sales_order_id=order_id).count(), 0)
