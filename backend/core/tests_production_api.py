from decimal import Decimal
import csv
from io import StringIO

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.db import IntegrityError, transaction
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.files.storage import default_storage
import tempfile
from django.utils import timezone
from rest_framework.test import APIClient

from .models import (
    AuditEvent, Customer, Department, DesignRecord, DesignRevision, Division, JobCard,
    Permission, ProductionStage, ProductionUpdate, Role, RolePermission,
    SalesOrder, StaffDivision, StaffProfile, StaffRole, StaffTask, TaskUpdate, StoredFile, JobCardMaterialLine, WorkTimeEntry, JobLabourRate, JobCostAdjustment, JobCostEstimate, JobCostClosure,
)
from .permissions import has_permission, permission_scope_dimensions
from .services import record_design_approval
from .job_costing_services import calculate_job_cost
from .machine_models import MachineRate, MachineOperation
from .inventory_models import InventoryMaterial, MaterialRate, OffcutRecord, StockMovement
from .inventory_services import post_stock_movement, record_offcut_return, reverse_stock_movement, stock_balance


class ProductionAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.division = Division.objects.create(
            code="production-api", name="Production API Division"
        )
        self.other_division = Division.objects.create(
            code="production-api-other", name="Production API Other Division"
        )
        self.department = Department.objects.create(
            division=self.division, name="Production"
        )
        self.other_department = Department.objects.create(
            division=self.other_division, name="Other Production"
        )
        User = get_user_model()
        manager_user = User.objects.create_user(
            username="production-api-manager", password="test-password-123"
        )
        staff_user = User.objects.create_user(
            username="production-api-staff", password="test-password-123"
        )
        outsider_user = User.objects.create_user(
            username="production-api-outsider", password="test-password-123"
        )
        self.manager = StaffProfile.objects.create(
            user=manager_user, display_name="Production API Manager"
        )
        self.staff = StaffProfile.objects.create(
            user=staff_user, display_name="Production API Staff"
        )
        self.outsider = StaffProfile.objects.create(
            user=outsider_user, display_name="Production API Outsider"
        )
        StaffDivision.objects.create(staff=self.manager, division=self.division)
        StaffDivision.objects.create(staff=self.staff, division=self.division)
        StaffDivision.objects.create(staff=self.outsider, division=self.other_division)

        manager_role = Role.objects.create(
            code="manager", name="Production API Manager"
        )
        StaffRole.objects.create(
            staff=self.manager, role=manager_role, division=self.division
        )
        for code in (
            "production.jobcard.create", "production.jobcard.view",
            "production.stage.view", "production.stage.assign",
            "production.stage.manage", "task.manage", "design.manage", "finance.cashbook.view", "finance.expense.record",
            "inventory.offcut.manage", "inventory.stock.post", "inventory.material.view",
        ):
            permission, _ = Permission.objects.get_or_create(
                code=code, defaults={"description": f"Production API test grant: {code}"}
            )
            RolePermission.objects.create(role=manager_role, permission=permission)

        customer = Customer.objects.create(
            customer_code="PRODUCTION-API-CUSTOMER",
            display_name="Production API Customer",
        )
        order = SalesOrder.objects.create(
            order_number="PRODUCTION-API-ORDER",
            customer=customer,
            division=self.division,
            created_by=self.manager,
            subtotal=Decimal("100"),
            grand_total=Decimal("100"),
            balance_due=Decimal("100"),
        )
        design = DesignRecord.objects.create(
            sales_order=order, title="Production API Design"
        )
        self.revision = DesignRevision.objects.create(
            design_record=design, revision_number=1,
            status="submitted", created_by=self.manager,
        )
        record_design_approval(
            revision_id=self.revision.pk,
            reviewer_type="customer",
            decision="approved",
            actor=self.manager,
        )
        record_design_approval(
            revision_id=self.revision.pk,
            reviewer_type="manager",
            decision="approved",
            actor=self.manager,
        )
        self.order = order
        self.client.force_authenticate(manager_user)

    def create_job_card(self, job_number="PRODUCTION-API-JOB-001"):
        return self.client.post(
            "/api/job-cards/",
            {
                "job_number": job_number,
                "sales_order": str(self.order.pk),
                "approved_design_revision": str(self.revision.pk),
                "division": str(self.division.pk),
                "department": str(self.department.pk),
                "requirements": "Production API test requirements",
            },
            format="json",
        )

    def test_department_scoped_manager_cannot_list_sibling_department_jobs_or_stages(self):
        sibling_department = Department.objects.create(
            division=self.division, name="Production API Sibling"
        )
        own_response = self.create_job_card("PRODUCTION-API-JOB-OWN")
        sibling_response = self.client.post(
            "/api/job-cards/",
            {
                "job_number": "PRODUCTION-API-JOB-SIBLING",
                "sales_order": str(self.order.pk),
                "approved_design_revision": str(self.revision.pk),
                "division": str(self.division.pk),
                "department": str(sibling_department.pk),
                "requirements": "Sibling department job",
            },
            format="json",
        )
        self.assertEqual(own_response.status_code, 201, own_response.data)
        self.assertEqual(sibling_response.status_code, 201, sibling_response.data)

        StaffRole.objects.filter(staff=self.manager, role__code="manager").delete()
        scoped_role = Role.objects.create(
            code="production-api-department-manager",
            name="Production API Department Manager",
        )
        for code in (
            "production.jobcard.view", "production.stage.view",
            "production.stage.assign", "production.stage.manage",
        ):
            permission = Permission.objects.get(code=code)
            RolePermission.objects.create(role=scoped_role, permission=permission)
        StaffRole.objects.create(
            staff=self.manager, role=scoped_role,
            division=self.division, department=self.department,
        )

        jobs = self.client.get("/api/job-cards/")
        self.assertEqual(jobs.status_code, 200, jobs.data)
        job_items = jobs.data.get("results", []) if isinstance(jobs.data, dict) else jobs.data
        job_ids = {str(item["id"]) for item in job_items}
        self.assertIn(str(own_response.data["id"]), job_ids)
        self.assertNotIn(str(sibling_response.data["id"]), job_ids)

        stages = self.client.get("/api/production-stages/")
        self.assertEqual(stages.status_code, 200, stages.data)
        stage_items = stages.data.get("results", []) if isinstance(stages.data, dict) else stages.data
        stage_job_ids = {str(item["job_card"]) for item in stage_items}
        self.assertIn(str(own_response.data["id"]), stage_job_ids)
        self.assertNotIn(str(sibling_response.data["id"]), stage_job_ids)

    def test_job_card_creation_requires_locked_approved_design_and_creates_standard_stages(self):
        response = self.create_job_card()

        self.assertEqual(response.status_code, 201, response.data)
        job_card = JobCard.objects.get(pk=response.data["id"])
        self.assertEqual(job_card.approved_design_revision_id, self.revision.pk)
        self.assertEqual(job_card.stages.count(), 8)
        self.assertEqual(
            list(job_card.stages.order_by("sequence_number").values_list("stage_code", flat=True)),
            [
                "design", "acrylic-laser-cutting", "wood-cnc-cutting",
                "assembly-sticking", "polishing-painting", "electrical-led",
                "final-assembly-qc", "packing-installation",
            ],
        )
        event = AuditEvent.objects.get(entity_type="JobCard", entity_id=job_card.pk)
        self.assertEqual(event.action, "created")

    def test_job_card_requires_department(self):
        response = self.client.post(
            "/api/job-cards/",
            {
                "job_number": "PRODUCTION-API-JOB-NO-DEPT",
                "sales_order": str(self.order.pk),
                "approved_design_revision": str(self.revision.pk),
                "division": str(self.division.pk),
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("department", response.data)

    def test_job_card_rejects_department_from_another_division(self):
        response = self.client.post(
            "/api/job-cards/",
            {
                "job_number": "PRODUCTION-API-JOB-WRONG-DEPT",
                "sales_order": str(self.order.pk),
                "approved_design_revision": str(self.revision.pk),
                "division": str(self.division.pk),
                "department": str(self.other_department.pk),
            },
            format="json",
        )
        # The manager has no grant in the target division, so authorization
        # rejects the request before cross-division department validation.
        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            JobCard.objects.filter(job_number="PRODUCTION-API-JOB-WRONG-DEPT").exists()
        )

    def test_job_card_creation_rejects_unapproved_revision(self):
        unapproved = DesignRevision.objects.create(
            design_record=self.revision.design_record,
            revision_number=2,
            status="submitted",
            created_by=self.manager,
        )
        response = self.client.post(
            "/api/job-cards/",
            {
                "job_number": "PRODUCTION-API-JOB-BAD",
                "sales_order": str(self.order.pk),
                "approved_design_revision": str(unapproved.pk),
                "division": str(self.division.pk),
                "department": str(self.department.pk),
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(JobCard.objects.filter(job_number="PRODUCTION-API-JOB-BAD").exists())

    def test_manager_can_assign_stage_and_assignee_can_report_progress(self):
        create_response = self.create_job_card()
        self.assertEqual(create_response.status_code, 201, create_response.data)
        stage = ProductionStage.objects.get(
            job_card_id=create_response.data["id"], sequence_number=2
        )

        assign_response = self.client.post(
            f"/api/production-stages/{stage.pk}/assign/",
            {
                "assigned_to": str(self.staff.pk),
                "expected_completion": (timezone.now() + timezone.timedelta(days=1)).isoformat(),
                "remarks": "Assigned for execution",
            },
            format="json",
        )
        self.assertEqual(assign_response.status_code, 200, assign_response.data)
        stage.refresh_from_db()
        self.assertEqual(stage.assigned_to_id, self.staff.pk)
        self.assertEqual(stage.status, ProductionStage.Status.ASSIGNED)

        self.client.force_authenticate(self.staff.user)
        progress_response = self.client.post(
            f"/api/production-stages/{stage.pk}/progress/",
            {"status": ProductionStage.Status.IN_PROGRESS, "note": "Work started"},
            format="json",
        )
        self.assertEqual(progress_response.status_code, 200, progress_response.data)
        stage.refresh_from_db()
        self.assertEqual(stage.status, ProductionStage.Status.IN_PROGRESS)
        self.assertIsNotNone(stage.actual_start)
        update = ProductionUpdate.objects.get(production_stage=stage)
        self.assertEqual(update.staff, self.staff)
        self.assertEqual(update.note, "Work started")
        self.assertTrue(
            AuditEvent.objects.filter(
                entity_type="ProductionStage",
                entity_id=stage.pk,
                action="progress_updated",
            ).exists()
        )

    def test_unassigned_staff_cannot_update_stage(self):
        create_response = self.create_job_card()
        stage = ProductionStage.objects.get(
            job_card_id=create_response.data["id"], sequence_number=1
        )
        self.client.force_authenticate(self.outsider.user)
        response = self.client.post(
            f"/api/production-stages/{stage.pk}/progress/",
            {"status": ProductionStage.Status.COMPLETED},
            format="json",
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(ProductionUpdate.objects.filter(production_stage=stage).exists())

    def test_assignee_cannot_assign_stage_or_set_manager_only_status(self):
        create_response = self.create_job_card()
        stage = ProductionStage.objects.get(
            job_card_id=create_response.data["id"], sequence_number=1
        )
        self.client.post(
            f"/api/production-stages/{stage.pk}/assign/",
            {"assigned_to": str(self.staff.pk)},
            format="json",
        )
        self.client.force_authenticate(self.staff.user)
        response = self.client.post(
            f"/api/production-stages/{stage.pk}/progress/",
            {"status": ProductionStage.Status.ASSIGNED},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(ProductionUpdate.objects.filter(production_stage=stage).exists())

    def test_stage_assignment_rejects_staff_from_another_division(self):
        create_response = self.create_job_card()
        stage = ProductionStage.objects.get(
            job_card_id=create_response.data["id"], sequence_number=1
        )
        response = self.client.post(
            f"/api/production-stages/{stage.pk}/assign/",
            {"assigned_to": str(self.outsider.pk)},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        stage.refresh_from_db()
        self.assertIsNone(stage.assigned_to_id)

    def test_production_endpoints_require_authenticated_active_staff(self):
        self.client.force_authenticate(user=None)

        job_cards_response = self.client.get("/api/job-cards/")
        stages_response = self.client.get("/api/production-stages/")

        self.assertIn(job_cards_response.status_code, (401, 403))
        self.assertIn(stages_response.status_code, (401, 403))

    def test_assigned_staff_can_only_list_their_assigned_production_stages(self):
        create_response = self.create_job_card()
        self.assertEqual(create_response.status_code, 201, create_response.data)
        job_card_id = create_response.data["id"]
        assigned_stage = ProductionStage.objects.get(
            job_card_id=job_card_id, sequence_number=2
        )
        unassigned_stage = ProductionStage.objects.get(
            job_card_id=job_card_id, sequence_number=3
        )
        self.client.post(
            f"/api/production-stages/{assigned_stage.pk}/assign/",
            {"assigned_to": str(self.staff.pk)},
            format="json",
        )

        self.client.force_authenticate(self.staff.user)
        response = self.client.get("/api/production-stages/")

        self.assertEqual(response.status_code, 200, response.data)
        returned_ids = {item["id"] for item in response.data}
        self.assertIn(str(assigned_stage.pk), returned_ids)
        self.assertNotIn(str(unassigned_stage.pk), returned_ids)

    def test_completed_stage_cannot_receive_further_progress_updates(self):
        create_response = self.create_job_card()
        self.assertEqual(create_response.status_code, 201, create_response.data)
        stage = ProductionStage.objects.get(
            job_card_id=create_response.data["id"], sequence_number=2
        )
        assign_response = self.client.post(
            f"/api/production-stages/{stage.pk}/assign/",
            {"assigned_to": str(self.staff.pk)},
            format="json",
        )
        self.assertEqual(assign_response.status_code, 200, assign_response.data)

        self.client.force_authenticate(self.staff.user)
        complete_response = self.client.post(
            f"/api/production-stages/{stage.pk}/progress/",
            {"status": ProductionStage.Status.COMPLETED, "note": "Completed"},
            format="json",
        )
        self.assertEqual(complete_response.status_code, 200, complete_response.data)
        update_count = ProductionUpdate.objects.filter(production_stage=stage).count()

        repeated_response = self.client.post(
            f"/api/production-stages/{stage.pk}/progress/",
            {"status": ProductionStage.Status.REWORK, "note": "Late change"},
            format="json",
        )

        self.assertEqual(repeated_response.status_code, 400, repeated_response.data)
        self.assertEqual(
            ProductionUpdate.objects.filter(production_stage=stage).count(),
            update_count,
        )




    def test_manager_can_create_job_material_and_assignee_can_update_actual_usage(self):
        created = self.create_job_card("PRODUCTION-MATERIAL-API-001")
        self.assertEqual(created.status_code, 201, created.data)
        job_id = created.data["id"]
        inventory_material = InventoryMaterial.objects.create(
            division=self.division, material_code="PRODUCTION-LINE-ACRYLIC",
            name="Acrylic Sheet", category="Acrylic", brand="Astari",
            thickness_specification="3mm", variant_colour="Clear", unit="sheet",
        )
        post_stock_movement(
            material_id=inventory_material.pk,
            movement_type=StockMovement.MovementType.OPENING,
            quantity=Decimal("5"), unit_rate=Decimal("20"), actor=self.manager,
        )
        MaterialRate.objects.create(
            material=inventory_material, rate_type=MaterialRate.RateType.PURCHASE,
            rate=Decimal("20.0000"), effective_from=timezone.localdate(),
            created_by=self.manager,
        )
        source_issue = post_stock_movement(
            material_id=inventory_material.pk,
            movement_type=StockMovement.MovementType.JOB_ISSUE,
            quantity=Decimal("2"), actor=self.manager, job_card_id=job_id,
        )
        stage = ProductionStage.objects.get(job_card_id=job_id, sequence_number=1)
        assigned = self.client.post(
            f"/api/production-stages/{stage.pk}/assign/",
            {"assigned_to": str(self.staff.pk)},
            format="json",
        )
        self.assertEqual(assigned.status_code, 200, assigned.data)
        material_response = self.client.post(
            f"/api/job-cards/{job_id}/materials/",
            {"line_number": 1, "material_name": "Acrylic", "brand": "Astari", "specification": "3mm",
             "inventory_material": str(inventory_material.pk), "source_issue": str(source_issue.pk),
             "unit": "sheet", "planned_quantity": "2.000", "estimated_area_sq_ft": "64.0000",
             "layout_notes": "Two-sheet nesting plan"},
            format="json",
        )
        self.assertEqual(material_response.status_code, 201, material_response.data)
        material_id = material_response.data["id"]
        self.assertEqual(material_response.data["inventory_material"], inventory_material.pk)
        self.assertEqual(material_response.data["source_issue"], source_issue.pk)

        other_job = self.create_job_card("PRODUCTION-MATERIAL-OTHER-JOB")
        self.assertEqual(other_job.status_code, 201, other_job.data)
        other_issue = post_stock_movement(
            material_id=inventory_material.pk,
            movement_type=StockMovement.MovementType.JOB_ISSUE,
            quantity=Decimal("1"), actor=self.manager, job_card_id=other_job.data["id"],
        )
        mismatched = self.client.post(
            f"/api/job-cards/{job_id}/materials/",
            {"line_number": 2, "material_name": "Acrylic", "unit": "sheet",
             "planned_quantity": "1.000", "inventory_material": str(inventory_material.pk),
             "source_issue": str(other_issue.pk)},
            format="json",
        )
        self.assertEqual(mismatched.status_code, 400, mismatched.data)

        self.client.force_authenticate(self.staff.user)
        update = self.client.patch(
            f"/api/job-cards/{job_id}/materials/{material_id}/",
            {"actual_quantity": "1.500", "actual_area_sq_ft": "42.5000", "sheets_used": "1.500",
             "layout_notes": "Nested 3 panels; retained reusable offcut", "notes": "Used on assigned job"},
            format="json",
        )
        self.assertEqual(update.status_code, 200, update.data)
        self.assertEqual(update.data["actual_quantity"], "1.500")
        self.assertEqual(update.data["planned_quantity"], "2.000")
        self.assertEqual(update.data["brand"], "Astari")
        self.assertEqual(Decimal(update.data["estimated_area_sq_ft"]), Decimal("64.0000"))
        self.assertEqual(Decimal(update.data["actual_area_sq_ft"]), Decimal("42.5000"))
        self.assertEqual(Decimal(update.data["sheets_used"]), Decimal("1.500"))
        self.assertIn("reusable offcut", update.data["layout_notes"])
        self.assertEqual(update.data["issued_quantity"], "2.000")
        self.assertEqual(update.data["unallocated_issue_quantity"], "0.500")
        self.assertEqual(update.data["issue_reconciliation_status"], "remaining")
        self.client.force_authenticate(self.manager.user)
        blocked_close = self.client.post(
            f"/api/job-cards/{job_id}/costing/", {"record_type": "close"}, format="json"
        )
        self.assertEqual(blocked_close.status_code, 400, blocked_close.data)
        self.assertIn("material_reconciliation", blocked_close.data)

        post_stock_movement(
            material_id=inventory_material.pk,
            movement_type=StockMovement.MovementType.WASTAGE,
            quantity=Decimal("0.250"), actor=self.manager, job_card_id=job_id,
            source_issue_id=source_issue.pk,
        )
        record_offcut_return(
            material_id=inventory_material.pk, offcut_code="PROD-LINE-OFFCUT-01",
            width_mm=Decimal("300"), height_mm=Decimal("200"),
            usable_area_sq_mm=Decimal("60000"), quantity=Decimal("0.250"),
            actor=self.manager, source_job_card_id=job_id,
            source_issue_id=source_issue.pk,
        )
        reconciled = self.client.get(f"/api/job-cards/{job_id}/materials/")
        self.assertEqual(reconciled.status_code, 200, reconciled.data)
        row = reconciled.data[0]
        self.assertEqual(Decimal(row["recorded_wastage_quantity"]), Decimal("0.250"))
        self.assertEqual(Decimal(row["reusable_offcut_quantity"]), Decimal("0.250"))
        self.assertEqual(Decimal(row["unallocated_issue_quantity"]), Decimal("0.000"))
        self.assertEqual(row["issue_reconciliation_status"], "balanced")
        self.assertEqual(row["issue_unit_rate"], "20.0000")
        self.assertEqual(row["actual_consumption_cost"], "30.0000")
        self.assertEqual(row["recorded_wastage_cost"], "5.0000")
        self.assertEqual(row["reusable_offcut_credit"], "5.0000")
        self.assertEqual(row["unallocated_issue_value"], "0.0000")
        over_allocated = self.client.patch(
            f"/api/job-cards/{job_id}/materials/{material_id}/",
            {"actual_quantity": "1.600"}, format="json",
        )
        self.assertEqual(over_allocated.status_code, 400, over_allocated.data)
        self.client.force_authenticate(self.manager.user)
        closed = self.client.post(
            f"/api/job-cards/{job_id}/costing/", {"record_type": "close", "notes": "Material reconciliation verified"}, format="json"
        )
        self.assertEqual(closed.status_code, 200, closed.data)
        self.assertEqual(closed.data["cost_status"], "complete")
        self.assertEqual(Decimal(closed.data["material"]["cost"]), Decimal("30.0000"))
        self.assertEqual(Decimal(closed.data["wastage"]["cost"]), Decimal("5.0000"))
        self.assertEqual(Decimal(closed.data["actual_cost"]), Decimal("35.0000"))
        self.assertEqual(closed.data["material_reconciliation"][0]["status"], "balanced")

    def test_job_costing_cannot_be_closed_more_than_once(self):
        created = self.create_job_card("PRODUCTION-COST-DUPLICATE-CLOSE-001")
        self.assertEqual(created.status_code, 201, created.data)
        job = JobCard.objects.get(pk=created.data["id"])
        JobCostClosure.objects.create(
            job_card=job, closed_by=self.manager, notes="Existing immutable closure"
        )

        response = self.client.post(
            f"/api/job-cards/{job.pk}/costing/",
            {"record_type": "close", "notes": "Duplicate close attempt"},
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("already been closed", str(response.data["detail"]))
        self.assertEqual(JobCostClosure.objects.filter(job_card=job).count(), 1)

    def test_closed_job_costing_rejects_new_actual_and_estimate_entries(self):
        created = self.create_job_card("PRODUCTION-COST-CLOSED-WRITE-001")
        self.assertEqual(created.status_code, 201, created.data)
        job = JobCard.objects.get(pk=created.data["id"])
        JobCostClosure.objects.create(
            job_card=job, closed_by=self.manager, notes="Closed before write attempts"
        )

        for payload in (
            {"record_type": "actual", "cost_type": "packing", "description": "Late packing cost", "amount": "125.00"},
            {"record_type": "estimate", "cost_type": "material", "description": "Late material estimate", "amount": "150.00"},
        ):
            response = self.client.post(
                f"/api/job-cards/{job.pk}/costing/", payload, format="json"
            )
            self.assertEqual(response.status_code, 400, response.data)
            self.assertIn("already been closed", str(response.data["detail"]))

        self.assertFalse(JobCostAdjustment.objects.filter(job_card=job).exists())
        self.assertFalse(JobCostEstimate.objects.filter(job_card=job).exists())
        self.assertEqual(JobCostClosure.objects.filter(job_card=job).count(), 1)

    def test_job_costing_close_rejects_missing_material_rate(self):
        created = self.create_job_card("COST-MISSING-MAT-RATE-01")
        self.assertEqual(created.status_code, 201, created.data)
        job = JobCard.objects.get(pk=created.data["id"])
        material = InventoryMaterial.objects.create(
            division=self.division, material_code="COST-NO-RATE-MATERIAL",
            name="Unrated Sheet", category="Board", brand="Generic",
            thickness_specification="18mm", variant_colour="White", unit="sheet",
        )
        post_stock_movement(
            material_id=material.pk,
            movement_type=StockMovement.MovementType.OPENING,
            quantity=Decimal("1"), actor=self.manager,
            reason="Opening quantity for missing-rate costing regression test",
        )
        issue = post_stock_movement(
            material_id=material.pk,
            movement_type=StockMovement.MovementType.JOB_ISSUE,
            quantity=Decimal("1"), actor=self.manager, job_card_id=job.pk,
        )

        response = self.client.post(
            f"/api/job-cards/{job.pk}/costing/",
            {"record_type": "close", "notes": "Attempt without material rate"},
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(int(response.data["missing_material_rate_count"]), 1)
        self.assertFalse(JobCostClosure.objects.filter(job_card=job).exists())

    def test_job_costing_close_rejects_missing_labour_rate(self):
        from datetime import timedelta
        created = self.create_job_card("COST-MISSING-LAB-RATE-01")
        self.assertEqual(created.status_code, 201, created.data)
        job = JobCard.objects.get(pk=created.data["id"])
        started = timezone.now() - timedelta(hours=1)
        entry = WorkTimeEntry.objects.create(
            staff=self.staff, job_card=job, started_at=started,
            work_description="Completed work without configured labour rate",
        )
        entry.ended_at = started + timedelta(hours=1)
        entry.save()
        entry.refresh_from_db()
        self.assertIsNone(entry.labour_cost_snapshot)

        response = self.client.post(
            f"/api/job-cards/{job.pk}/costing/",
            {"record_type": "close", "notes": "Attempt without labour rate"},
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(int(response.data["missing_labour_rate_count"]), 1)
        self.assertFalse(JobCostClosure.objects.filter(job_card=job).exists())

    def test_job_costing_close_rejects_open_work_timers(self):
        created = self.create_job_card("PRODUCTION-COST-OPEN-TIMER-001")
        self.assertEqual(created.status_code, 201, created.data)
        job = JobCard.objects.get(pk=created.data["id"])
        WorkTimeEntry.objects.create(
            staff=self.staff,
            job_card=job,
            started_at=timezone.now(),
            work_description="Unfinished production work",
        )

        response = self.client.post(
            f"/api/job-cards/{job.pk}/costing/",
            {"record_type": "close", "notes": "Attempt with open timer"},
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(int(response.data["open_timers"]), 1)
        self.assertFalse(JobCostClosure.objects.filter(job_card=job).exists())

    def test_job_costing_reports_category_and_total_over_estimate_variance(self):
        created = self.create_job_card("PRODUCTION-COST-VARIANCE-001")
        self.assertEqual(created.status_code, 201, created.data)
        job = JobCard.objects.get(pk=created.data["id"])
        JobCostEstimate.objects.create(
            job_card=job, cost_type=JobCostEstimate.CostType.MATERIAL,
            description="Planned material", amount=Decimal("10.0000"),
            revision=1, created_by=self.manager,
        )
        JobCostEstimate.objects.create(
            job_card=job, cost_type=JobCostEstimate.CostType.FINISHING,
            description="Planned finishing", amount=Decimal("5.0000"),
            revision=1, created_by=self.manager,
        )
        JobCostAdjustment.objects.create(
            job_card=job, cost_type=JobCostAdjustment.CostType.FINISHING,
            description="Actual finishing", amount=Decimal("8.0000"),            created_by=self.manager,
        )
        JobCostClosure.objects.create(job_card=job, closed_by=self.manager)
        summary = calculate_job_cost(job)
        self.assertEqual(summary["estimated_cost"], Decimal("15.0000"))
        self.assertEqual(summary["actual_cost"], Decimal("8.0000"))
        self.assertEqual(summary["cost_variance"], Decimal("-7.0000"))
        self.assertFalse(summary["over_estimate"])
        self.assertEqual(summary["cost_variance_by_type"]["finishing"], Decimal("3.0000"))
        self.assertEqual(summary["cost_variance_by_type"]["material"], Decimal("-10.0000"))

    def test_job_costing_flags_actual_cost_above_latest_estimate(self):
        created = self.create_job_card("PRODUCTION-COST-OVER-ESTIMATE-001")
        self.assertEqual(created.status_code, 201, created.data)
        job = JobCard.objects.get(pk=created.data["id"])
        JobCostEstimate.objects.create(
            job_card=job, cost_type=JobCostEstimate.CostType.FINISHING,
            description="Planned finishing", amount=Decimal("5.0000"),
            revision=1, created_by=self.manager,
        )
        JobCostAdjustment.objects.create(
            job_card=job, cost_type=JobCostAdjustment.CostType.FINISHING,
            description="Actual finishing", amount=Decimal("8.0000"),
            created_by=self.manager,
        )
        JobCostClosure.objects.create(job_card=job, closed_by=self.manager)
        summary = calculate_job_cost(job)
        self.assertEqual(summary["cost_variance"], Decimal("3.0000"))
        self.assertTrue(summary["over_estimate"])
        self.assertEqual(summary["cost_variance_by_type"]["finishing"], Decimal("3.0000"))

    def test_job_cost_estimate_accepts_distinct_laser_and_cnc_categories(self):
        created = self.create_job_card("PRODUCTION-COST-MACHINE-CATEGORIES-001")
        self.assertEqual(created.status_code, 201, created.data)
        job = JobCard.objects.get(pk=created.data["id"])
        for category, amount in (
            (JobCostEstimate.CostType.LASER_CUTTING, "20.0000"),
            (JobCostEstimate.CostType.LASER_ENGRAVING, "25.0000"),
            (JobCostEstimate.CostType.CNC, "50.0000"),
        ):
            response = self.client.post(
                f"/api/job-cards/{job.pk}/costing/",
                {"record_type": "estimate", "cost_type": category,
                 "description": f"Planned {category}", "amount": amount, "revision": 1},
                format="json",
            )
            self.assertEqual(response.status_code, 200, response.data)
        summary = calculate_job_cost(job)
        self.assertEqual(summary["estimated_cost_by_type"]["laser_cutting"], Decimal("20.0000"))
        self.assertEqual(summary["estimated_cost_by_type"]["laser_engraving"], Decimal("25.0000"))
        self.assertEqual(summary["estimated_cost_by_type"]["cnc"], Decimal("50.0000"))

    def test_assigned_employee_can_start_and_stop_own_work_timer(self):
        created = self.create_job_card("PRODUCTION-WORKTIME-API-001")
        self.assertEqual(created.status_code, 201, created.data)
        job_id = created.data["id"]
        stage = ProductionStage.objects.get(job_card_id=job_id, sequence_number=1)
        assigned = self.client.post(
            f"/api/production-stages/{stage.pk}/assign/",
            {"assigned_to": str(self.staff.pk)},
            format="json",
        )
        self.assertEqual(assigned.status_code, 200, assigned.data)

        self.client.force_authenticate(self.staff.user)
        started = self.client.post(
            "/api/work-time/start/",
            {"job_card": job_id, "production_stage": str(stage.pk),
             "work_description": "Assembly preparation"},
            format="json",
        )
        self.assertEqual(started.status_code, 201, started.data)
        entry_id = started.data["id"]
        self.assertEqual(str(started.data["staff"]), str(self.staff.pk))
        stopped = self.client.post(f"/api/work-time/{entry_id}/stop/", {}, format="json")
        self.assertEqual(stopped.status_code, 200, stopped.data)
        self.assertIsNotNone(stopped.data["ended_at"])
        self.assertIsNotNone(stopped.data["duration_seconds"])


    def test_employee_cannot_start_timer_for_another_staff_members_stage(self):
        created = self.create_job_card("PRODUCTION-WORKTIME-SCOPE-001")
        self.assertEqual(created.status_code, 201, created.data)
        job_id = created.data["id"]
        stages = list(ProductionStage.objects.filter(job_card_id=job_id).order_by("sequence_number")[:2])
        assigned = self.client.post(
            f"/api/production-stages/{stages[0].pk}/assign/",
            {"assigned_to": str(self.staff.pk)}, format="json",
        )
        self.assertEqual(assigned.status_code, 200, assigned.data)
        self.client.post(
            f"/api/production-stages/{stages[1].pk}/assign/",
            {"assigned_to": str(self.outsider.pk)}, format="json",
        )
        self.client.force_authenticate(self.staff.user)
        response = self.client.post(
            "/api/work-time/start/",
            {"job_card": job_id, "production_stage": str(stages[1].pk)},
            format="json",
        )
        self.assertEqual(response.status_code, 403, response.data)
        self.assertFalse(WorkTimeEntry.objects.filter(staff=self.staff, job_card_id=job_id).exists())


    def test_manager_assigns_task_and_employee_reports_completion(self):
        task_response = self.client.post(
            "/api/staff-tasks/",
            {
                "task_number": "TASK-API-001",
                "division": str(self.division.pk),
                "sales_order": str(self.order.pk),
                "assigned_to": str(self.staff.pk),
                "title": "Prepare production materials",
                "description": "Prepare the approved job materials.",
                "priority": "normal",
            },
            format="json",
        )
        self.assertEqual(task_response.status_code, 201, task_response.data)
        task_id = task_response.data["id"]
        self.assertEqual(str(task_response.data["assigned_by"]), str(self.manager.pk))
        self.assertEqual(StaffTask.objects.get(pk=task_id).assigned_to_id, self.staff.pk)

        self.client.force_authenticate(self.staff.user)
        own_tasks = self.client.get("/api/staff-tasks/")
        self.assertEqual(own_tasks.status_code, 200, own_tasks.data)
        self.assertEqual([row["id"] for row in own_tasks.data], [task_id])
        update = self.client.post(
            f"/api/staff-tasks/{task_id}/updates/",
            {"update_type": TaskUpdate.UpdateType.COMPLETION, "note": "Prepared and checked."},
            format="json",
        )
        self.assertEqual(update.status_code, 201, update.data)
        task = StaffTask.objects.get(pk=task_id)
        self.assertEqual(task.status, StaffTask.Status.COMPLETED)
        self.assertIsNotNone(task.completed_at)
        self.assertTrue(AuditEvent.objects.filter(
            entity_type="StaffTask", entity_id=task.pk, action="update_reported"
        ).exists())

    @override_settings(MEDIA_ROOT=tempfile.gettempdir())
    def test_assigned_employee_uploads_private_task_evidence(self):
        task_response = self.client.post(
            "/api/staff-tasks/",
            {
                "task_number": "TASK-UPLOAD-001", "division": str(self.division.pk),
                "assigned_to": str(self.staff.pk), "title": "Upload evidence",
                "priority": "normal",
            },
            format="json",
        )
        self.assertEqual(task_response.status_code, 201, task_response.data)
        task_id = task_response.data["id"]
        self.client.force_authenticate(self.staff.user)
        upload = self.client.post(
            "/api/files/upload/",
            {
                "file": SimpleUploadedFile("proof.pdf", b"%PDF-1.4 sample evidence", content_type="application/pdf"),
                "context_type": "task", "context_id": task_id,
            },
            format="multipart",
        )
        self.assertEqual(upload.status_code, 201, upload.data)
        file_id = upload.data["id"]
        upload_audit = AuditEvent.objects.get(
            entity_type="StoredFile", entity_id=file_id, action="uploaded"
        )
        self.assertEqual(upload_audit.after_data["context_type"], "task")
        self.assertEqual(upload_audit.after_data["context_id"], task_id)
        update = self.client.post(
            f"/api/staff-tasks/{task_id}/updates/",
            {"update_type": TaskUpdate.UpdateType.COMPLETION,
             "note": "Evidence attached.", "evidence_file": file_id},
            format="json",
        )
        self.assertEqual(update.status_code, 201, update.data)
        downloaded = self.client.get(f"/api/files/{file_id}/")
        self.assertEqual(downloaded.status_code, 200)
        self.assertIn("attachment", downloaded["Content-Disposition"])
        stored = StoredFile.objects.get(pk=file_id)
        default_storage.delete(stored.storage_key)

    @override_settings(MEDIA_ROOT=tempfile.gettempdir())
    def test_private_division_logo_download_is_shared_only_with_same_division_quotation_staff(self):
        permission, _ = Permission.objects.get_or_create(
            code="quotation.view",
            defaults={"description": "View quotations in the assigned division"},
        )
        manager_role = StaffRole.objects.get(staff=self.manager).role
        RolePermission.objects.get_or_create(role=manager_role, permission=permission)

        key = default_storage.save(
            "private_uploads/test-division-logo.png",
            SimpleUploadedFile("division-logo.png", b"\x89PNG\r\n\x1a\nlogo", content_type="image/png"),
        )
        stored = StoredFile.objects.create(
            storage_key=key,
            original_name="division-logo.png",
            mime_type="image/png",
            byte_size=12,
            checksum_sha256="b" * 64,
            uploaded_by=self.staff,
            is_private=True,
        )
        self.division.logo_file = stored
        self.division.save(update_fields=["logo_file", "updated_at"])
        try:
            self.client.force_authenticate(self.manager.user)
            allowed = self.client.get(f"/api/files/{stored.pk}/")
            self.assertEqual(allowed.status_code, 200)

            self.client.force_authenticate(self.outsider.user)
            denied = self.client.get(f"/api/files/{stored.pk}/")
            self.assertEqual(denied.status_code, 403)
        finally:
            default_storage.delete(key)

    @override_settings(MEDIA_ROOT=tempfile.gettempdir())
    def test_private_upload_rejects_empty_and_mismatched_file_content(self):
        task_response = self.client.post(
            "/api/staff-tasks/",
            {
                "task_number": "TASK-UPLOAD-VALIDATE-001",
                "division": str(self.division.pk),
                "assigned_to": str(self.staff.pk),
                "title": "Validate uploaded content",
                "priority": "normal",
            },
            format="json",
        )
        self.assertEqual(task_response.status_code, 201, task_response.data)
        self.client.force_authenticate(self.staff.user)
        task_id = task_response.data["id"]

        empty = self.client.post(
            "/api/files/upload/",
            {"file": SimpleUploadedFile("empty.pdf", b"", content_type="application/pdf"),
             "context_type": "task", "context_id": task_id},
            format="multipart",
        )
        self.assertEqual(empty.status_code, 400)

        mismatched = self.client.post(
            "/api/files/upload/",
            {"file": SimpleUploadedFile("fake.png", b"%PDF-1.7 not a PNG", content_type="image/png"),
             "context_type": "task", "context_id": task_id},
            format="multipart",
        )
        self.assertEqual(mismatched.status_code, 400)
        self.assertFalse(StoredFile.objects.filter(original_name__in=["empty.pdf", "fake.png"]).exists())

    def test_employee_cannot_create_task_or_report_on_another_employee_task(self):
        response = self.client.post(
            "/api/staff-tasks/",
            {
                "task_number": "TASK-API-002",
                "division": str(self.division.pk),
                "assigned_to": str(self.staff.pk),
                "title": "Restricted task",
                "priority": "normal",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        task_id = response.data["id"]
        self.client.force_authenticate(self.outsider.user)
        denied = self.client.post(
            f"/api/staff-tasks/{task_id}/updates/",
            {"update_type": TaskUpdate.UpdateType.ISSUE, "note": "Not assigned"},
            format="json",
        )
        self.assertEqual(denied.status_code, 404, denied.data)


    def test_manager_creates_design_and_assigned_designer_submits_revision(self):
        designer_role = Role.objects.create(code="designer", name="Production API Designer")
        StaffRole.objects.create(staff=self.staff, role=designer_role, division=self.division)
        create_record = self.client.post(
            "/api/design-records/",
            {
                "sales_order": str(self.order.pk),
                "title": "Reception signage",
                "instructions": "Use approved dimensions and supplied reference.",
                "assigned_to": str(self.staff.pk),
            },
            format="json",
        )
        self.assertEqual(create_record.status_code, 201, create_record.data)
        record_id = create_record.data["id"]
        self.assertEqual(str(create_record.data["assigned_to"]), str(self.staff.pk))

        stored = StoredFile.objects.create(
            storage_key="design-api/reference.pdf",
            original_name="reference.pdf",
            mime_type="application/pdf",
            byte_size=100,
            checksum_sha256="a" * 64,
            uploaded_by=self.staff,
        )
        self.client.force_authenticate(self.staff.user)
        create_revision = self.client.post(
            "/api/design-revisions/",
            {
                "design_record": record_id,
                "dimensions": {"width": 1200, "height": 800},
                "change_summary": "Initial design draft",
                "files": [str(stored.pk)],
            },
            format="json",
        )
        self.assertEqual(create_revision.status_code, 201, create_revision.data)
        revision_id = create_revision.data["id"]
        revision = DesignRevision.objects.get(pk=revision_id)
        self.assertEqual(revision.revision_number, 1)
        self.assertEqual(revision.files.count(), 1)
        submitted = self.client.post(
            f"/api/design-revisions/{revision_id}/submit/", {}, format="json"
        )
        self.assertEqual(submitted.status_code, 200, submitted.data)
        revision.refresh_from_db()
        self.assertEqual(revision.status, "submitted")
        self.assertIsNotNone(revision.submitted_at)
        self.assertEqual(DesignRecord.objects.get(pk=record_id).status, "submitted")

    def test_employee_cannot_create_design_record_without_management_permission(self):
        self.client.force_authenticate(self.staff.user)
        response = self.client.post(
            "/api/design-records/",
            {"sales_order": str(self.order.pk), "title": "Unauthorized design"},
            format="json",
        )
        self.assertEqual(response.status_code, 403, response.data)




    def test_work_time_api_rejects_second_open_timer_for_same_employee(self):
        created = self.create_job_card("PRODUCTION-WORKTIME-ONE-OPEN-001")
        self.assertEqual(created.status_code, 201, created.data)
        job_id = created.data["id"]
        stage = ProductionStage.objects.get(job_card_id=job_id, sequence_number=1)
        assigned = self.client.post(
            f"/api/production-stages/{stage.pk}/assign/",
            {"assigned_to": str(self.staff.pk)},
            format="json",
        )
        self.assertEqual(assigned.status_code, 200, assigned.data)

        self.client.force_authenticate(self.staff.user)
        payload = {
            "job_card": job_id,
            "production_stage": str(stage.pk),
            "work_description": "Assembly work",
        }
        first = self.client.post("/api/work-time/start/", payload, format="json")
        self.assertEqual(first.status_code, 201, first.data)

        second = self.client.post(
            "/api/work-time/start/",
            {**payload, "work_description": "Second simultaneous timer"},
            format="json",
        )
        self.assertEqual(second.status_code, 400, second.data)
        self.assertEqual(
            WorkTimeEntry.objects.filter(staff=self.staff, ended_at__isnull=True).count(),
            1,
        )


class ProductionDataModelTests(TestCase):
    def setUp(self):
        ProductionAPITests.setUp(self)
        response = ProductionAPITests.create_job_card(self, "PRODUCTION-DATA-JOB-001")
        self.assertEqual(response.status_code, 201, response.data)
        self.job_card = JobCard.objects.get(pk=response.data["id"])
        self.stage = self.job_card.stages.order_by("sequence_number").first()

    def test_job_card_material_line_stores_planned_and_actual_quantities(self):
        line = JobCardMaterialLine.objects.create(
            job_card=self.job_card, line_number=1, material_name="Acrylic",
            specification="3 mm", colour_or_variant="Clear", unit="sheet",
            planned_quantity=Decimal("2.000"), actual_quantity=Decimal("1.500"),
        )
        self.assertEqual(line.actual_quantity, Decimal("1.500"))
        self.assertEqual(self.job_card.material_lines.count(), 1)

    def test_job_card_material_line_rejects_zero_planned_quantity(self):
        from django.core.exceptions import ValidationError
        line = JobCardMaterialLine(
            job_card=self.job_card, line_number=1, material_name="Acrylic",
            unit="sheet", planned_quantity=Decimal("0"),
        )
        with self.assertRaises(ValidationError):
            line.full_clean()

    def test_work_time_entry_calculates_elapsed_seconds(self):
        start = timezone.now() - timezone.timedelta(hours=2)
        entry = WorkTimeEntry.objects.create(
            staff=self.staff, job_card=self.job_card, production_stage=self.stage,
            started_at=start, ended_at=start + timezone.timedelta(hours=2),
        )
        self.assertEqual(entry.duration_seconds, 7200)

    def test_work_time_entry_rejects_overlapping_employee_time(self):
        from django.core.exceptions import ValidationError
        start = timezone.now() - timezone.timedelta(hours=3)
        WorkTimeEntry.objects.create(
            staff=self.staff, job_card=self.job_card, started_at=start,
            ended_at=start + timezone.timedelta(hours=2),
        )
        overlapping = WorkTimeEntry(
            staff=self.staff, job_card=self.job_card,
            started_at=start + timezone.timedelta(hours=1),
            ended_at=start + timezone.timedelta(hours=3),
        )
        with self.assertRaises(ValidationError):
            overlapping.full_clean()

    def test_database_constraint_allows_only_one_open_timer_per_employee(self):
        start = timezone.now()
        WorkTimeEntry.objects.create(
            staff=self.staff, job_card=self.job_card, production_stage=self.stage,
            started_at=start,
        )
        # bulk_create bypasses model validation and proves the database constraint
        # remains the final guard if concurrent requests race past application checks.
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                WorkTimeEntry.objects.bulk_create([
                    WorkTimeEntry(
                        staff=self.staff, job_card=self.job_card,
                        production_stage=self.stage,
                        started_at=start + timezone.timedelta(seconds=1),
                    )
                ])

    def test_employee_cannot_log_time_against_another_division_job(self):
        from django.core.exceptions import ValidationError

        entry = WorkTimeEntry(
            staff=self.outsider,
            job_card=self.job_card,
            started_at=timezone.now() - timezone.timedelta(hours=1),
        )
        with self.assertRaises(ValidationError):
            entry.full_clean()


    def test_stopped_work_timer_snapshots_configured_division_labour_rate(self):
        from datetime import timedelta
        from decimal import Decimal
        from django.utils import timezone

        job = self.job_card
        started = timezone.now() - timedelta(hours=2)
        JobLabourRate.objects.create(
            division=self.division, hourly_rate=Decimal("150.0000"),
            effective_from=timezone.localdate(started), created_by=self.manager,
        )
        entry = WorkTimeEntry.objects.create(
            staff=self.staff, job_card=job, started_at=started,
            work_description="Assembly work",
        )
        entry.ended_at = started + timedelta(hours=2)
        entry.save()
        entry.refresh_from_db()
        self.assertEqual(entry.hourly_rate_snapshot, Decimal("150.0000"))
        self.assertEqual(entry.labour_cost_snapshot, Decimal("300.0000"))

    def test_job_costing_rejects_non_finite_amounts_and_estimate_dimensions(self):
        job_url = f"/api/job-cards/{self.job_card.pk}/costing/"
        for invalid in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(field="amount", value=invalid):
                response = self.client.post(
                    job_url,
                    {"record_type": "actual", "cost_type": "finishing",
                     "description": "Invalid amount", "amount": invalid},
                    format="json",
                )
                self.assertEqual(response.status_code, 400, response.data)

            with self.subTest(field="planned_rate", value=invalid):
                response = self.client.post(
                    job_url,
                    {"record_type": "estimate", "cost_type": "material",
                     "description": "Invalid planned rate", "amount": "1",
                     "planned_rate": invalid},
                    format="json",
                )
                self.assertEqual(response.status_code, 400, response.data)

    def test_labour_rate_api_rejects_non_finite_hourly_rates(self):
        founder_role = Role.objects.create(code="founder", name="Founder")
        StaffRole.objects.create(staff=self.manager, role=founder_role, division=None)
        endpoint = "/api/finance/job-labour-rates/"
        for invalid in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(hourly_rate=invalid):
                response = self.client.post(
                    endpoint,
                    {"division": str(self.division.pk), "hourly_rate": invalid,
                     "effective_from": "2026-12-01"},
                    format="json",
                )
                self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(JobLabourRate.objects.filter(division=self.division).count(), 0)


    def test_job_costing_endpoint_records_audited_additional_cost(self):
        job_id = str(self.job_card.pk)
        result = self.client.post(
            f"/api/job-cards/{job_id}/costing/",
            {"cost_type": "finishing", "description": "Polishing materials",
             "amount": "250.00", "source_reference": "FIN-001"},
            format="json",
        )
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["additional"]["cost"], "250.0000")
        self.assertEqual(result.data["cost_status"], "incomplete")
        self.assertIsNone(result.data["actual_cost"])
        closed = self.client.post(
            f"/api/job-cards/{job_id}/costing/", {"record_type": "close", "notes": "Reviewed"}, format="json"
        )
        self.assertEqual(closed.status_code, 200, closed.data)
        self.assertEqual(closed.data["cost_status"], "complete")
        self.assertEqual(closed.data["actual_cost"], "250.0000")

        export = self.client.get(
            "/api/reports/exports/job-costing/", {"export_format": "csv"}
        )
        self.assertEqual(export.status_code, 200, export.content[:1000])
        rows = list(csv.DictReader(StringIO(export.content.decode("utf-8"))))
        exported_job = next(row for row in rows if row["job_number"] == self.job_card.job_number)
        self.assertEqual(exported_job["adjustments"], "250.0000")
        self.assertEqual(exported_job["actual_cost"], "250.0000")
        self.assertEqual(exported_job["complete"], "yes")

        xlsx_export = self.client.get(
            "/api/reports/exports/job-costing/", {"export_format": "xlsx"}
        )
        self.assertEqual(xlsx_export.status_code, 200, xlsx_export.content[:1000])
        from io import BytesIO
        from openpyxl import load_workbook
        workbook = load_workbook(BytesIO(xlsx_export.content), read_only=True, data_only=True)
        sheet = workbook["job-costing"]
        exported_rows = list(sheet.iter_rows(values_only=True))
        headers = exported_rows[0]
        data = next(dict(zip(headers, values)) for values in exported_rows[1:] if values[1] == self.job_card.job_number)
        self.assertEqual(data["adjustments"], "250.0000")
        self.assertEqual(data["actual_cost"], "250.0000")
        self.assertEqual(data["complete"], "yes")
        workbook.close()

        self.assertTrue(AuditEvent.objects.filter(
            entity_type="JobCostAdjustment", entity_id=result.data["additional"]["entries"][0]["id"],
            action="recorded",
        ).exists())


    def test_finance_report_uses_complete_job_costs_for_gross_profit(self):
        JobCostAdjustment.objects.create(
            job_card=self.job_card, cost_type="finishing",
            description="Finishing cost", amount=Decimal("25.0000"),            created_by=self.manager,
        )
        JobCostClosure.objects.create(job_card=self.job_card, closed_by=self.manager, notes="Reviewed")
        response = self.client.get("/api/finance/reports/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(Decimal(response.data["job_cost_total"]), Decimal("25.0000"))
        self.assertEqual(Decimal(response.data["gross_profit"]), Decimal("75.0000"))
        self.assertEqual(response.data["profit_status"], "gross_profit_ready_net_profit_pending")
        self.assertIsNone(response.data["net_profit"])


    def test_job_costing_estimate_revision_and_actual_variance(self):
        response = self.client.post(
            f"/api/job-cards/{self.job_card.pk}/costing/",
            {"record_type": "estimate", "cost_type": "material",
             "description": "Planned material", "amount": "1000.00", "revision": 1},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["estimated_cost"], "1000.0000")
        self.assertEqual(response.data["cost_variance_status"], "actual_cost_incomplete")
        actual = self.client.post(
            f"/api/job-cards/{self.job_card.pk}/costing/",
            {"record_type": "actual", "cost_type": "finishing",
             "description": "Actual finishing", "amount": "1200.00"},
            format="json",
        )
        self.assertEqual(actual.status_code, 200, actual.data)
        self.assertIsNone(actual.data["actual_cost"])
        self.assertEqual(actual.data["cost_variance_status"], "actual_cost_incomplete")
        closed = self.client.post(
            f"/api/job-cards/{self.job_card.pk}/costing/", {"record_type": "close"}, format="json"
        )
        self.assertEqual(closed.status_code, 200, closed.data)
        self.assertEqual(closed.data["actual_cost"], "1200.0000")
        self.assertEqual(closed.data["cost_variance"], "200.0000")
        self.assertEqual(closed.data["cost_variance_status"], "available")
        self.assertTrue(AuditEvent.objects.filter(
            entity_type="JobCostEstimate", action="estimate_recorded",
        ).exists())

    def test_section_40_material_dimensions_are_read_from_costing_template_estimates(self):
        JobCostEstimate.objects.create(
            job_card=self.job_card, cost_type="material",
            description="Template planned acrylic", amount=Decimal("640.0000"),
            planned_quantity=Decimal("2.0000"), planned_unit="sheet",
            planned_area_sq_ft=Decimal("16.0000"),
            planned_rate=Decimal("320.0000"), created_by=self.manager,
        )
        response = self.client.get(f"/api/job-cards/{self.job_card.pk}/costing/")
        self.assertEqual(response.status_code, 200, response.data)
        material = response.data["dimension_comparison"]["material"]
        self.assertEqual(Decimal(material["planned_quantity"]), Decimal("2.0000"))
        self.assertEqual(material["planned_unit"], "sheet")
        self.assertEqual(Decimal(material["planned_area_sq_ft"]), Decimal("16.0000"))
        self.assertEqual(Decimal(material["planned_rate"]), Decimal("320.0000"))
        self.assertIsNone(material["actual_quantity"])
        self.assertIsNone(material["actual_area_sq_ft"])

    def test_section_40_dimension_comparison_reports_material_and_labour_plan_vs_actual(self):
        from datetime import timedelta

        JobCardMaterialLine.objects.create(
            job_card=self.job_card, line_number=1, material_name="Acrylic",
            unit="sheet", planned_quantity=Decimal("2.000"),
            actual_quantity=Decimal("1.500"),
            estimated_area_sq_ft=Decimal("16.0000"),
            actual_area_sq_ft=Decimal("12.0000"),
        )
        JobCostEstimate.objects.create(
            job_card=self.job_card, cost_type="material",
            description="Planned acrylic", amount=Decimal("1000.0000"),
            planned_quantity=Decimal("2.0000"), planned_unit="sheet",
            planned_area_sq_ft=Decimal("16.0000"),
            planned_rate=Decimal("500.0000"), created_by=self.manager,
        )
        JobCostEstimate.objects.create(
            job_card=self.job_card, cost_type="labour",
            description="Planned assembly", amount=Decimal("500.0000"),
            planned_hours=Decimal("4.0000"),
            planned_rate=Decimal("125.0000"),
            planned_staff=self.staff, created_by=self.manager,
        )
        started = timezone.now() - timedelta(hours=1)
        JobLabourRate.objects.create(
            division=self.division, staff=self.staff,
            hourly_rate=Decimal("100.0000"),
            effective_from=timezone.localdate(started), created_by=self.manager,
        )
        timer = WorkTimeEntry.objects.create(
            staff=self.staff, job_card=self.job_card,
            started_at=started, work_description="Assembly",
        )
        timer.ended_at = started + timedelta(hours=1)
        timer.save()

        response = self.client.get(f"/api/job-cards/{self.job_card.pk}/costing/")
        self.assertEqual(response.status_code, 200, response.data)
        dimensions = response.data["dimension_comparison"]
        self.assertEqual(Decimal(dimensions["material"]["planned_quantity"]), Decimal("2.0000"))
        self.assertEqual(dimensions["material"]["planned_unit"], "sheet")
        self.assertEqual(Decimal(dimensions["material"]["planned_rate"]), Decimal("500.0000"))
        self.assertEqual(Decimal(dimensions["material"]["actual_quantity"]), Decimal("1.5000"))
        self.assertEqual(Decimal(dimensions["material"]["planned_area_sq_ft"]), Decimal("16.0000"))
        self.assertEqual(Decimal(dimensions["material"]["actual_area_sq_ft"]), Decimal("12.0000"))
        self.assertEqual(Decimal(dimensions["labour"]["planned_hours"]), Decimal("4.0000"))
        self.assertEqual(Decimal(dimensions["labour"]["actual_hours"]), Decimal("1.0000"))
        self.assertEqual(Decimal(dimensions["labour"]["planned_rate"]), Decimal("125.0000"))
        self.assertEqual(Decimal(dimensions["labour"]["actual_rate"]), Decimal("100.0000"))
        self.assertEqual(dimensions["labour"]["planned_staff"], ["Production API Staff"])

    def test_section_40_laser_cnc_and_wastage_dimensions_use_recorded_actuals(self):
        laser_rate = MachineRate.objects.create(
            division=self.division, machine_type="laser_cutting",
            rate_code="S40-LASER", unit="minute",
            rate=Decimal("20.0000"), effective_from=timezone.localdate(),
            created_by=self.manager,
        )
        cnc_rate = MachineRate.objects.create(
            division=self.division, machine_type="cnc",
            rate_code="S40-CNC", unit="sq_ft",
            rate=Decimal("50.0000"), effective_from=timezone.localdate(),
            created_by=self.manager,
        )
        MachineOperation.objects.create(
            division=self.division, job_card=self.job_card, rate=laser_rate,
            operation_type="laser_cutting", duration_minutes=Decimal("5.000"),
            performed_by=self.staff,
        )
        MachineOperation.objects.create(
            division=self.division, job_card=self.job_card, rate=cnc_rate,
            operation_type="cnc", area_sq_ft=Decimal("4.0000"),
            performed_by=self.staff,
        )
        for category, amount, fields in (
            ("laser_cutting", "200.00", {"planned_minutes": Decimal("10"), "planned_rate": Decimal("20")}),
            ("cnc", "250.00", {"planned_area_sq_ft": Decimal("5"), "planned_rate": Decimal("50")}),
            ("wastage", "100.00", {"planned_quantity": Decimal("1"), "planned_layout_notes": "Nesting allowance"}),
        ):
            JobCostEstimate.objects.create(
                job_card=self.job_card, cost_type=category,
                description=f"Planned {category}", amount=Decimal(amount),
                created_by=self.manager, **fields,
            )

        response = self.client.get(f"/api/job-cards/{self.job_card.pk}/costing/")
        self.assertEqual(response.status_code, 200, response.data)
        dimensions = response.data["dimension_comparison"]
        self.assertEqual(Decimal(dimensions["laser_cutting"]["planned_minutes"]), Decimal("10"))
        self.assertEqual(Decimal(dimensions["laser_cutting"]["actual_minutes"]), Decimal("5.000"))
        self.assertEqual(Decimal(dimensions["laser_cutting"]["actual_rate"]), Decimal("20.0000"))
        self.assertEqual(Decimal(dimensions["cnc"]["planned_area_sq_ft"]), Decimal("5"))
        self.assertEqual(Decimal(dimensions["cnc"]["actual_area_sq_ft"]), Decimal("4.0000"))
        self.assertEqual(Decimal(dimensions["cnc"]["actual_rate"]), Decimal("50.0000"))
        self.assertEqual(Decimal(dimensions["wastage"]["planned_quantity"]), Decimal("1"))
        self.assertEqual(dimensions["wastage"]["planned_layout_notes"], ["Nesting allowance"])
        self.assertEqual(Decimal(dimensions["wastage"]["actual_unusable_waste_quantity"]), Decimal("0"))

    def test_job_cost_closure_requires_every_material_line_to_have_a_stock_issue(self):
        JobCardMaterialLine.objects.create(
            job_card=self.job_card, line_number=1, material_name="Acrylic",
            unit="sheet", planned_quantity=Decimal("2.000"),
            actual_quantity=Decimal("1.500"),
        )
        costing = self.client.get(f"/api/job-cards/{self.job_card.pk}/costing/")
        self.assertEqual(costing.status_code, 200, costing.data)
        self.assertEqual(costing.data["cost_status"], "incomplete")
        self.assertEqual(
            costing.data["material_reconciliation"][0]["status"],
            "awaiting_issue",
        )
        self.assertTrue(any(
            "material lines" in reason.lower()
            for reason in costing.data["incomplete_reasons"]
        ))

        closed = self.client.post(
            f"/api/job-cards/{self.job_card.pk}/costing/",
            {"record_type": "close", "notes": "Attempt without stock issue"},
            format="json",
        )
        self.assertEqual(closed.status_code, 400, closed.data)
        self.assertIn("material_reconciliation", closed.data)
        self.assertFalse(JobCostClosure.objects.filter(job_card=self.job_card).exists())

    def test_section_40_material_actuals_are_not_reported_from_partial_lines(self):
        JobCardMaterialLine.objects.create(
            job_card=self.job_card, line_number=1, material_name="Acrylic",
            unit="sheet", planned_quantity=Decimal("2.000"),
            actual_quantity=Decimal("1.000"),
            estimated_area_sq_ft=Decimal("16.0000"),
            actual_area_sq_ft=Decimal("8.0000"),
        )
        JobCardMaterialLine.objects.create(
            job_card=self.job_card, line_number=2, material_name="Mirror",
            unit="sheet", planned_quantity=Decimal("1.000"),
            actual_quantity=None,
            estimated_area_sq_ft=Decimal("8.0000"),
            actual_area_sq_ft=None,
        )
        response = self.client.get(f"/api/job-cards/{self.job_card.pk}/costing/")
        self.assertEqual(response.status_code, 200, response.data)
        material = response.data["dimension_comparison"]["material"]
        self.assertIsNone(material["actual_quantity"])
        self.assertIsNone(material["actual_area_sq_ft"])
        self.assertIsNone(material["actual_rate"])

    def test_job_cost_estimate_history_is_immutable(self):
        estimate = JobCostEstimate.objects.create(
            job_card=self.job_card, cost_type="material",
            description="Initial estimate", amount=Decimal("500.00"),
            revision=1, created_by=self.manager,
        )
        with self.assertRaises(ValidationError):
            JobCostEstimate.objects.filter(pk=estimate.pk).update(amount=Decimal("600.00"))
        with self.assertRaises(ValidationError):
            estimate.delete()


    def test_job_costing_supports_consumables_and_explicit_overhead_without_fixed_percentage(self):
        job_url = f"/api/job-cards/{self.job_card.pk}/costing/"
        for cost_type, amount in (("consumables", "300.00"), ("overhead", "200.00")):
            estimate = self.client.post(
                job_url,
                {"record_type": "estimate", "cost_type": cost_type,
                 "description": f"Estimated {cost_type}", "amount": amount, "revision": 1},
                format="json",
            )
            self.assertEqual(estimate.status_code, 200, estimate.data)

        for cost_type, amount in (("consumables", "350.00"), ("overhead", "225.00")):
            actual = self.client.post(
                job_url,
                {"record_type": "actual", "cost_type": cost_type,
                 "description": f"Actual {cost_type}", "amount": amount},
                format="json",
            )
            self.assertEqual(actual.status_code, 200, actual.data)

        closed = self.client.post(
            job_url, {"record_type": "close", "notes": "Reviewed explicit costs"}, format="json"
        )
        self.assertEqual(closed.status_code, 200, closed.data)
        self.assertEqual(Decimal(closed.data["estimated_cost"]), Decimal("500.0000"))
        self.assertEqual(Decimal(closed.data["actual_cost"]), Decimal("575.0000"))
        self.assertEqual(Decimal(closed.data["cost_variance"]), Decimal("75.0000"))
        self.assertEqual(
            Decimal(closed.data["actual_cost_by_type"]["consumables"]),
            Decimal("350.0000"),
        )
        self.assertEqual(
            Decimal(closed.data["actual_cost_by_type"]["overhead"]),
            Decimal("225.0000"),
        )
        self.assertEqual(closed.data["cost_variance_status"], "available")

    def test_job_cost_closure_is_immutable_and_audited(self):
        closed = self.client.post(
            f"/api/job-cards/{self.job_card.pk}/costing/",
            {"record_type": "close", "notes": "Reviewed all costs"},
            format="json",
        )
        self.assertEqual(closed.status_code, 200, closed.data)
        self.assertTrue(closed.data["closure"]["closed"])
        closure = JobCostClosure.objects.get(job_card=self.job_card)
        with self.assertRaises(ValidationError):
            closure.delete()
        self.assertTrue(AuditEvent.objects.filter(
            entity_type="JobCostClosure", entity_id=closure.pk, action="job_cost_closed",
        ).exists())

    def test_stock_reversal_entry_cannot_be_reversed_again(self):
        material = InventoryMaterial.objects.create(
            division=self.division, material_code="REVERSAL-CHAIN-TEST",
            name="Reversal chain test material", category="Acrylic", unit="sheet",
        )
        opening = post_stock_movement(
            material_id=material.pk, movement_type=StockMovement.MovementType.OPENING,
            quantity=Decimal("5"), unit_rate=Decimal("100"), actor=self.manager,
        )
        reversal = reverse_stock_movement(
            movement_id=opening.pk, actor=self.manager, reason="Correct opening stock entry",
        )
        self.assertEqual(reversal.movement_type, StockMovement.MovementType.REVERSAL)
        with self.assertRaises(ValidationError):
            reverse_stock_movement(
                movement_id=reversal.pk, actor=self.manager,
                reason="Attempt to reverse a reversal",
            )
        with self.assertRaises(ValidationError):
            StockMovement.objects.create(
                division=self.division, material=material,
                movement_type=StockMovement.MovementType.REVERSAL,
                direction=StockMovement.Direction.IN,
                quantity=reversal.quantity, unit_rate=reversal.unit_rate,
                reversal_of=reversal, created_by=self.manager,
                reason="Attempt direct nested reversal",
            )
        self.assertFalse(StockMovement.objects.filter(reversal_of=reversal).exists())
        self.assertEqual(stock_balance(material), Decimal("0"))

    def test_job_issue_with_dependent_material_line_cannot_be_reversed(self):
        material = InventoryMaterial.objects.create(
            division=self.division, material_code="ISSUE-LINK-TEST",
            name="Issue link acrylic", category="Acrylic", unit="sheet",
        )
        post_stock_movement(
            material_id=material.pk, movement_type=StockMovement.MovementType.OPENING,
            quantity=Decimal("5"), unit_rate=Decimal("100"), actor=self.manager,
        )
        issue = post_stock_movement(
            material_id=material.pk, movement_type=StockMovement.MovementType.JOB_ISSUE,
            quantity=Decimal("2"), job_card_id=self.job_card.pk, actor=self.manager,
        )
        JobCardMaterialLine.objects.create(
            job_card=self.job_card, line_number=1, material_name="Issue link acrylic",
            unit="sheet", planned_quantity=Decimal("2"), actual_quantity=Decimal("2"),
            inventory_material=material, source_issue=issue,
        )
        with self.assertRaises(ValidationError):
            reverse_stock_movement(
                movement_id=issue.pk, actor=self.manager,
                reason="Attempt to reverse linked issue",
            )
        self.assertFalse(StockMovement.objects.filter(reversal_of=issue).exists())

    def test_reversed_job_issue_cannot_receive_wastage_or_offcut_allocations(self):
        material = InventoryMaterial.objects.create(
            division=self.division, material_code="REVERSED-ISSUE-TEST",
            name="Reversed issue acrylic", category="Acrylic", unit="sheet",
        )
        post_stock_movement(
            material_id=material.pk, movement_type=StockMovement.MovementType.OPENING,
            quantity=Decimal("5"), unit_rate=Decimal("100"), actor=self.manager,
        )
        issue = post_stock_movement(
            material_id=material.pk, movement_type=StockMovement.MovementType.JOB_ISSUE,
            quantity=Decimal("2"), job_card_id=self.job_card.pk, actor=self.manager,
        )
        reverse_stock_movement(
            movement_id=issue.pk, actor=self.manager, reason="Incorrect issue entry",
        )
        with self.assertRaises(ValidationError):
            post_stock_movement(
                material_id=material.pk, movement_type=StockMovement.MovementType.WASTAGE,
                quantity=Decimal("0.5"), job_card_id=self.job_card.pk,
                source_issue_id=issue.pk, actor=self.manager,
            )
        with self.assertRaises(ValidationError):
            record_offcut_return(
                material_id=material.pk, offcut_code="REVERSED-ISSUE-OFFCUT",
                width_mm=Decimal("100"), height_mm=Decimal("100"),
                usable_area_sq_mm=Decimal("9000"), quantity=Decimal("0.5"),
                actor=self.manager, source_job_card_id=self.job_card.pk,
                source_issue_id=issue.pk,
            )
        self.assertFalse(StockMovement.objects.filter(
            source_issue=issue,
            movement_type__in=(StockMovement.MovementType.WASTAGE, StockMovement.MovementType.OFFCUT_RETURN),
        ).exists())

    def test_wastage_is_linked_to_issue_and_split_without_second_stock_or_cost_charge(self):
        material = InventoryMaterial.objects.create(
            division=self.division, material_code="WASTE-ACR-TEST",
            name="Wastage acrylic", category="Acrylic", unit="sheet",
        )
        MaterialRate.objects.create(
            material=material, rate_type="purchase", rate=Decimal("100.0000"),
            effective_from=timezone.localdate(), created_by=self.manager,
        )
        post_stock_movement(
            material_id=material.pk, movement_type=StockMovement.MovementType.OPENING,
            quantity=Decimal("10"), unit_rate=Decimal("100"), actor=self.manager,
        )
        issue = post_stock_movement(
            material_id=material.pk, movement_type=StockMovement.MovementType.JOB_ISSUE,
            quantity=Decimal("10"), job_card_id=self.job_card.pk, actor=self.manager,
        )
        before_wastage = stock_balance(material)
        wastage = post_stock_movement(
            material_id=material.pk, movement_type=StockMovement.MovementType.WASTAGE,
            quantity=Decimal("2"), job_card_id=self.job_card.pk,
            source_issue_id=issue.pk, actor=self.manager,
        )
        self.assertEqual(wastage.unit_rate, issue.unit_rate)
        self.assertEqual(stock_balance(material), before_wastage)
        self.assertEqual(stock_balance(material), Decimal("0"))
        inventory_response = self.client.get("/api/inventory/materials/")
        self.assertEqual(inventory_response.status_code, 200, inventory_response.data)
        inventory_rows = inventory_response.data["results"] if isinstance(inventory_response.data, dict) else inventory_response.data
        inventory_row = next(row for row in inventory_rows if row["id"] == str(material.pk))
        self.assertEqual(Decimal(inventory_row["current_stock"]), Decimal("0"))
        self.assertFalse(inventory_row["low_stock"])
        result = calculate_job_cost(self.job_card)
        self.assertEqual(result["material_cost"], Decimal("800.0000"))
        self.assertEqual(result["wastage_cost"], Decimal("200.0000"))
        self.assertEqual(result["known_cost_subtotal"], Decimal("1000.0000"))
        costing_response = self.client.get(f"/api/job-cards/{self.job_card.pk}/costing/")
        self.assertEqual(costing_response.status_code, 200, costing_response.data)
        self.assertEqual(Decimal(costing_response.data["material"]["cost"]), Decimal("800.0000"))
        self.assertEqual(Decimal(costing_response.data["wastage"]["cost"]), Decimal("200.0000"))
        self.assertEqual(costing_response.data["wastage"]["movement_count"], 1)
        with self.assertRaises(ValidationError):
            record_offcut_return(
                material_id=material.pk, offcut_code="WASTE-OFFCUT-OVER-ISSUE",
                width_mm=Decimal("100"), height_mm=Decimal("100"),
                usable_area_sq_mm=Decimal("9000"), quantity=Decimal("9"),
                actor=self.manager, source_job_card_id=self.job_card.pk,
                source_issue_id=issue.pk,
            )

    def test_offcut_return_uses_selected_issue_historical_rate_not_latest_rate(self):
        material = InventoryMaterial.objects.create(
            division=self.division, material_code="OFFCUT-RATE-TEST",
            name="Offcut rate acrylic", category="Acrylic", unit="sheet",
        )
        MaterialRate.objects.create(
            material=material, rate_type="purchase", rate=Decimal("125.0000"),
            effective_from=timezone.localdate(), created_by=self.manager,
        )
        post_stock_movement(
            material_id=material.pk, movement_type=StockMovement.MovementType.OPENING,
            quantity=Decimal("5"), unit_rate=Decimal("125"), actor=self.manager,
        )
        issue = post_stock_movement(
            material_id=material.pk, movement_type=StockMovement.MovementType.JOB_ISSUE,
            quantity=Decimal("2"), job_card_id=self.job_card.pk, actor=self.manager,
        )
        MaterialRate.objects.create(
            material=material, rate_type="purchase", rate=Decimal("250.0000"),
            effective_from=timezone.localdate() + timezone.timedelta(days=1),
            created_by=self.manager,
        )
        offcut, receipt = record_offcut_return(
            material_id=material.pk, offcut_code="OFFCUT-HISTORIC-RATE",
            width_mm=Decimal("100"), height_mm=Decimal("100"),
            usable_area_sq_mm=Decimal("9000"), quantity=Decimal("0.5"),
            actor=self.manager, source_job_card_id=self.job_card.pk,
            source_issue_id=issue.pk,
        )
        self.assertEqual(receipt.source_issue_id, issue.pk)
        self.assertEqual(receipt.unit_rate, Decimal("125.0000"))
        self.assertEqual(offcut.unit_rate_snapshot, Decimal("125.0000"))

    def test_offcut_reuse_can_be_attributed_to_destination_job_for_costing(self):
        job_response = ProductionAPITests.create_job_card(self, job_number="PRODUCTION-OFFCUT-REUSE")
        self.assertEqual(job_response.status_code, 201, job_response.data)
        job = JobCard.objects.get(pk=job_response.data["id"])
        material = InventoryMaterial.objects.create(
            division=self.division,
            material_code="OFFCUT-ACR-3MM",
            name="Acrylic offcut test material",
            category="Acrylic",
            unit="sheet",
        )
        offcut, receipt = record_offcut_return(
            material_id=material.pk,
            offcut_code="OFFCUT-DESTINATION-001",
            width_mm=Decimal("300"),
            height_mm=Decimal("200"),
            usable_area_sq_mm=Decimal("50000"),
            quantity=Decimal("0.5"),
            actor=self.manager,
        )
        response = self.client.post(
            f"/api/inventory/offcuts/{offcut.pk}/consume/",
            {"job_card": str(job.pk), "reason": "Reuse for destination job"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        movement = StockMovement.objects.get(pk=response.data["id"])
        self.assertEqual(movement.movement_type, StockMovement.MovementType.OFFCUT_ISSUE)
        self.assertEqual(movement.job_card_id, job.pk)
        self.assertEqual(movement.sales_order_id, job.sales_order_id)
        offcut.refresh_from_db()
        self.assertEqual(offcut.status, OffcutRecord.Status.CONSUMED)


    def test_job_cost_closure_is_blocked_when_job_issue_has_no_material_line(self):
        material = InventoryMaterial.objects.create(
            division=self.division,
            material_code="UNLINKED-JOB-ISSUE",
            name="Unlinked job issue material",
            category="Acrylic",
            unit="sheet",
        )
        post_stock_movement(
            material_id=material.pk,
            movement_type=StockMovement.MovementType.OPENING,
            quantity=Decimal("5"),
            unit_rate=Decimal("100.0000"),
            actor=self.manager,
        )
        issue = post_stock_movement(
            material_id=material.pk,
            movement_type=StockMovement.MovementType.JOB_ISSUE,
            quantity=Decimal("2"),
            job_card_id=self.job_card.pk,
            actor=self.manager,
        )

        response = self.client.post(
            f"/api/job-cards/{self.job_card.pk}/costing/",
            {"record_type": "close", "notes": "Attempt close with unlinked issue"},
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("material_reconciliation", response.data)
        self.assertIn("fully reconciled before closing", response.data["detail"].lower())
        unlinked = [
            row for row in response.data["material_reconciliation"]
            if row["source_issue_id"] == str(issue.pk)
        ]
        self.assertEqual(len(unlinked), 1)
        self.assertEqual(unlinked[0]["status"], "unlinked_issue")
        self.assertEqual(Decimal(unlinked[0]["unallocated_quantity"]), Decimal("2.000"))

    def test_material_costing_end_to_end_reconciles_consumption_wastage_offcut_and_reuse(self):
        material = InventoryMaterial.objects.create(
            division=self.division,
            material_code="COSTING-E2E-ACRYLIC",
            name="Costing E2E acrylic",
            category="Acrylic",
            unit="sheet",
        )
        MaterialRate.objects.create(
            material=material,
            rate_type=MaterialRate.RateType.PURCHASE,
            rate=Decimal("100.0000"),
            effective_from=timezone.localdate(),
            created_by=self.manager,
        )
        post_stock_movement(
            material_id=material.pk,
            movement_type=StockMovement.MovementType.OPENING,
            quantity=Decimal("5"),
            unit_rate=Decimal("100.0000"),
            actor=self.manager,
        )
        issue = post_stock_movement(
            material_id=material.pk,
            movement_type=StockMovement.MovementType.JOB_ISSUE,
            quantity=Decimal("2"),
            job_card_id=self.job_card.pk,
            actor=self.manager,
        )
        line = JobCardMaterialLine.objects.create(
            job_card=self.job_card,
            line_number=1,
            material_name=material.name,
            inventory_material=material,
            source_issue=issue,
            unit=material.unit,
            planned_quantity=Decimal("2.000"),
            actual_quantity=Decimal("1.000"),
        )
        wastage = post_stock_movement(
            material_id=material.pk,
            movement_type=StockMovement.MovementType.WASTAGE,
            quantity=Decimal("0.500"),
            job_card_id=self.job_card.pk,
            source_issue_id=issue.pk,
            actor=self.manager,
        )
        offcut, receipt = record_offcut_return(
            material_id=material.pk,
            offcut_code="COSTING-E2E-OFFCUT",
            width_mm=Decimal("300"),
            height_mm=Decimal("200"),
            usable_area_sq_mm=Decimal("50000"),
            quantity=Decimal("0.500"),
            actor=self.manager,
            source_job_card_id=self.job_card.pk,
            source_issue_id=issue.pk,
            storage_location="Reusable rack",
        )

        source_cost = calculate_job_cost(self.job_card)
        self.assertEqual(source_cost["material_cost"], Decimal("100.0000"))
        self.assertEqual(source_cost["wastage_cost"], Decimal("50.0000"))
        self.assertEqual(source_cost["known_cost_subtotal"], Decimal("150.0000"))
        self.assertEqual(source_cost["material_reconciliation"][0]["status"], "balanced")
        self.assertEqual(source_cost["material_reconciliation"][0]["unallocated_quantity"], Decimal("0.000"))

        destination_response = ProductionAPITests.create_job_card(
            self, job_number="COSTING-E2E-DESTINATION"
        )
        self.assertEqual(destination_response.status_code, 201, destination_response.data)
        destination_job = JobCard.objects.get(pk=destination_response.data["id"])
        reuse = self.client.post(
            f"/api/inventory/offcuts/{offcut.pk}/consume/",
            {"job_card": str(destination_job.pk), "reason": "Reuse on destination job"},
            format="json",
        )
        self.assertEqual(reuse.status_code, 201, reuse.data)
        reuse_movement = StockMovement.objects.get(pk=reuse.data["id"])
        self.assertEqual(reuse_movement.movement_type, StockMovement.MovementType.OFFCUT_ISSUE)
        self.assertEqual(reuse_movement.job_card_id, destination_job.pk)
        self.assertEqual(reuse_movement.unit_rate, issue.unit_rate)
        self.assertEqual(calculate_job_cost(destination_job)["material_cost"], Decimal("50.0000"))

        duplicate_reuse = self.client.post(
            f"/api/inventory/offcuts/{offcut.pk}/consume/",
            {"job_card": str(destination_job.pk), "reason": "Duplicate reuse attempt"},
            format="json",
        )
        self.assertEqual(duplicate_reuse.status_code, 400, duplicate_reuse.data)
        self.assertEqual(
            StockMovement.objects.filter(
                offcut=offcut,
                movement_type=StockMovement.MovementType.OFFCUT_ISSUE,
            ).count(),
            1,
        )

        destination_closed = self.client.post(
            f"/api/job-cards/{destination_job.pk}/costing/",
            {"record_type": "close", "notes": "Offcut reuse cost verified"},
            format="json",
        )
        self.assertEqual(destination_closed.status_code, 200, destination_closed.data)
        self.assertEqual(destination_closed.data["cost_status"], "complete")
        self.assertEqual(Decimal(destination_closed.data["actual_cost"]), Decimal("50.0000"))

        reuse_reversal = reverse_stock_movement(
            movement_id=reuse_movement.pk,
            actor=self.manager,
            reason="Undo destination job offcut issue for costing verification",
        )
        offcut.refresh_from_db()
        self.assertEqual(offcut.status, OffcutRecord.Status.AVAILABLE)
        self.assertEqual(reuse_reversal.job_card_id, destination_job.pk)
        self.assertEqual(reuse_reversal.reversal_of_id, reuse_movement.pk)
        destination_cost_after_reversal = calculate_job_cost(destination_job)
        self.assertEqual(destination_cost_after_reversal["material_cost"], Decimal("0"))
        self.assertFalse(destination_cost_after_reversal["closure_current"])
        self.assertFalse(destination_cost_after_reversal["complete"])

        closed = self.client.post(
            f"/api/job-cards/{self.job_card.pk}/costing/",
            {"record_type": "close", "notes": "E2E material reconciliation verified"},
            format="json",
        )
        self.assertEqual(closed.status_code, 200, closed.data)
        self.assertEqual(Decimal(closed.data["material"]["cost"]), Decimal("100.0000"))
        self.assertEqual(Decimal(closed.data["wastage"]["cost"]), Decimal("50.0000"))
        self.assertEqual(Decimal(closed.data["actual_cost"]), Decimal("150.0000"))
        self.assertTrue(JobCostClosure.objects.filter(job_card=self.job_card).exists())
        self.assertTrue(calculate_job_cost(self.job_card)["complete"])


class PermissionScopeMatrixTests(TestCase):
    """Exercise division and department grants across Phase 2 permission domains."""

    def setUp(self):
        self.division_a = Division.objects.create(code="scope-a", name="Scope Division A")
        self.division_b = Division.objects.create(code="scope-b", name="Scope Division B")
        self.department_a1 = Department.objects.create(division=self.division_a, name="Scope A1")
        self.department_a2 = Department.objects.create(division=self.division_a, name="Scope A2")
        self.department_b1 = Department.objects.create(division=self.division_b, name="Scope B1")
        self.permission_codes = (
            "inventory.stock.post",
            "purchasing.request.create",
            "production.machine.record",
            "production.qc.inspect",
            "production.delivery.manage",
            "finance.cashbook.view",
        )

    def _staff_with_grant(self, username, role_code, *, division=None, department=None):
        user = get_user_model().objects.create_user(username=username, password="test-password-123")
        staff = StaffProfile.objects.create(user=user, display_name=username)
        role = Role.objects.create(code=role_code, name=role_code)
        for code in self.permission_codes:
            permission = Permission.objects.create(code=f"{role_code}-{code.replace('.', '-')}", description=code)
            RolePermission.objects.create(role=role, permission=permission)
        StaffRole.objects.create(staff=staff, role=role, division=division, department=department)
        return staff, role

    def test_department_grants_are_confined_to_the_exact_department_across_phase2_domains(self):
        staff, role = self._staff_with_grant(
            "scope-department-user", "scope-department-role",
            division=self.division_a, department=self.department_a1,
        )
        for code in self.permission_codes:
            with self.subTest(permission=code):
                self.assertTrue(has_permission(
                    staff, f"scope-department-role-{code.replace('.', '-')}",
                    division_id=self.division_a.pk, department_id=self.department_a1.pk,
                ))
                self.assertFalse(has_permission(
                    staff, f"scope-department-role-{code.replace('.', '-')}",
                    division_id=self.division_a.pk, department_id=self.department_a2.pk,
                ))
                self.assertFalse(has_permission(
                    staff, f"scope-department-role-{code.replace('.', '-')}",
                    division_id=self.division_b.pk, department_id=self.department_b1.pk,
                ))

    def test_division_grants_cover_its_departments_but_not_another_division(self):
        staff, role = self._staff_with_grant(
            "scope-division-user", "scope-division-role", division=self.division_a,
        )
        for code in self.permission_codes:
            permission_code = f"scope-division-role-{code.replace('.', '-')}"
            with self.subTest(permission=code):
                self.assertTrue(has_permission(
                    staff, permission_code,
                    division_id=self.division_a.pk, department_id=self.department_a1.pk,
                ))
                self.assertTrue(has_permission(
                    staff, permission_code,
                    division_id=self.division_a.pk, department_id=self.department_a2.pk,
                ))
                self.assertFalse(has_permission(
                    staff, permission_code,
                    division_id=self.division_b.pk, department_id=self.department_b1.pk,
                ))

    def test_global_founder_grant_covers_all_phase2_domains_across_divisions(self):
        staff, role = self._staff_with_grant("scope-global-founder", "founder")
        for code in self.permission_codes:
            permission_code = f"founder-{code.replace('.', '-')}"
            for division, department in (
                (self.division_a, self.department_a1),
                (self.division_a, self.department_a2),
                (self.division_b, self.department_b1),
            ):
                with self.subTest(permission=code, division=division.code, department=department.name):
                    self.assertTrue(has_permission(
                        staff, permission_code,
                        division_id=division.pk, department_id=department.pk,
                    ))

    def test_department_scope_is_not_promoted_to_division_scope(self):
        staff, role = self._staff_with_grant(
            "scope-dimensions-department", "scope-dimensions-dept-role",
            division=self.division_a, department=self.department_a1,
        )
        code = "scope-dimensions-dept-role-inventory-stock-post"
        scope = permission_scope_dimensions(staff, code)
        self.assertEqual(scope["division_ids"], [])
        self.assertEqual(scope["department_ids"], [self.department_a1.pk])

    def test_division_scope_and_founder_scope_dimensions(self):
        division_staff, _ = self._staff_with_grant(
            "scope-dimensions-division", "scope-dimensions-div-role",
            division=self.division_a,
        )
        division_scope = permission_scope_dimensions(
            division_staff, "scope-dimensions-div-role-inventory-stock-post"
        )
        self.assertEqual(division_scope["division_ids"], [self.division_a.pk])
        self.assertEqual(division_scope["department_ids"], [])

        founder_staff, _ = self._staff_with_grant(
            "scope-dimensions-global", "founder",
        )
        self.assertIsNone(permission_scope_dimensions(
            founder_staff, "founder-inventory-stock-post"
        ))

    def test_expired_and_inactive_staff_assignments_fail_closed(self):
        from datetime import timedelta
        from django.utils import timezone

        staff, role = self._staff_with_grant(
            "scope-expired-user", "scope-expired-role", division=self.division_a,
        )
        assignment = StaffRole.objects.get(staff=staff, role=role)
        assignment.valid_from = timezone.now() - timedelta(days=2)
        assignment.valid_until = timezone.now() + timedelta(days=1)
        assignment.save()
        assignment.valid_until = timezone.now() - timedelta(seconds=1)
        assignment.save()
        permission_code = "scope-expired-role-inventory-stock-post"
        self.assertFalse(has_permission(
            staff, permission_code, division_id=self.division_a.pk,
            department_id=self.department_a1.pk,
        ))
        staff.employment_status = StaffProfile.EmploymentStatus.INACTIVE
        staff.save()
        self.assertFalse(has_permission(
            staff, permission_code, division_id=self.division_a.pk,
            department_id=self.department_a1.pk,
        ))
