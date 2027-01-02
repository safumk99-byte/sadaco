from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.test import TestCase

from .machine_models import MachineOperation, MachineRate
from .machine_services import record_machine_operation, seed_supplied_machine_rates
from .models import JobCard, Permission, Role, RolePermission, StaffRole
from .job_costing_models import JobCostAdjustment, JobCostClosure, JobCostEstimate, JobLabourRate
from .models import WorkTimeEntry
from .job_costing_services import calculate_job_cost
from .tests_production_api import ProductionAPITests


class MachineOperationTests(TestCase):
    def setUp(self):
        ProductionAPITests.setUp(self)
        response = ProductionAPITests.create_job_card(self, "MACHINE-TEST-JOB")
        self.assertEqual(response.status_code, 201, response.data)
        self.job = JobCard.objects.get(pk=response.data["id"])
        role = Role.objects.get(code="manager")
        permission, _ = Permission.objects.get_or_create(
            code="production.machine.record",
            defaults={"description": "Record machine operations in this division."},
        )
        RolePermission.objects.get_or_create(role=role, permission=permission)
        founder_role = Role.objects.create(code="founder", name="Founder")
        StaffRole.objects.create(staff=self.manager, role=founder_role, division=None)

    def test_supplied_machine_rates_seed_exact_values_and_idempotently(self):
        first = seed_supplied_machine_rates(division_id=self.division.pk, actor=self.manager)
        self.assertEqual(first["created_rates"], 5)
        self.assertEqual(MachineRate.objects.filter(division=self.division).count(), 5)
        cutting = MachineRate.objects.get(division=self.division, rate_code="LASER-CUTTING-MIN")
        engraving = MachineRate.objects.get(division=self.division, rate_code="LASER-ENGRAVING-MIN")
        cnc = MachineRate.objects.get(division=self.division, rate_code="CNC-MULTY-WOOD-8MM")
        self.assertEqual(cutting.rate, Decimal("20"))
        self.assertEqual(engraving.rate, Decimal("25"))
        self.assertEqual(cnc.rate, Decimal("60"))
        self.assertEqual(cnc.unit, "sq_ft")
        second = seed_supplied_machine_rates(division_id=self.division.pk, actor=self.manager)
        self.assertEqual(second["created_rates"], 0)
        self.assertEqual(second["existing_rates"], 5)

    def test_department_scoped_machine_permission_rejects_sibling_department_job(self):
        from .models import Department
        sibling_department = Department.objects.create(
            division=self.job.division, name="Machine Sibling Department"
        )
        sibling_response = self.client.post(
            "/api/job-cards/",
            {
                "job_number": "MACHINE-SIBLING-DEPT-JOB",
                "sales_order": str(self.job.sales_order_id),
                "approved_design_revision": str(self.job.approved_design_revision_id),
                "division": str(self.job.division_id),
                "department": str(sibling_department.pk),
                "requirements": "Sibling department machine scope fixture",
            },
            format="json",
        )
        self.assertEqual(sibling_response.status_code, 201, sibling_response.data)
        sibling_job = JobCard.objects.get(pk=sibling_response.data["id"])
        # Rate seeding is Founder-only; configure rates before reducing this actor
        # to the department-scoped machine-recording role used by the denial assertion.
        seed_supplied_machine_rates(division_id=self.division.pk, actor=self.manager)
        StaffRole.objects.filter(staff=self.manager, role__code="founder").delete()
        StaffRole.objects.filter(staff=self.manager, role__code="manager").delete()
        scoped_role = Role.objects.create(
            code="machine-department-manager", name="Machine Department Manager"
        )
        permission = Permission.objects.get(code="production.machine.record")
        RolePermission.objects.create(role=scoped_role, permission=permission)
        StaffRole.objects.create(
            staff=self.manager, role=scoped_role,
            division=self.job.division, department=self.job.department,
        )
        # Machine rates are division-level configuration; a department-only
        # grant must not expose the division-wide rate catalogue.
        rates_response = self.client.get("/api/production/machine-rates/")
        self.assertEqual(rates_response.status_code, 200, rates_response.data)
        rate_items = rates_response.data.get("results", []) if isinstance(rates_response.data, dict) else rates_response.data
        self.assertEqual(rate_items, [])

        with self.assertRaises(ValidationError):
            record_machine_operation(
                job_card_id=sibling_job.pk,
                operation_type=MachineOperation.OperationType.LASER_CUTTING,
                duration_minutes=Decimal("5"), actor=self.manager,
                performed_by=self.manager,
            )
        self.assertFalse(MachineOperation.objects.filter(job_card=sibling_job).exists())

    def test_laser_cutting_engraving_and_cnc_costs_use_separate_supplied_rates(self):
        seed_supplied_machine_rates(division_id=self.division.pk, actor=self.manager)
        cutting = record_machine_operation(
            job_card_id=self.job.pk, operation_type=MachineOperation.OperationType.LASER_CUTTING,
            duration_minutes=Decimal("15"), actor=self.manager, performed_by=self.manager,
        )
        engraving = record_machine_operation(
            job_card_id=self.job.pk, operation_type=MachineOperation.OperationType.LASER_ENGRAVING,
            duration_minutes=Decimal("10"), actor=self.manager, performed_by=self.manager,
        )
        cnc = record_machine_operation(
            job_card_id=self.job.pk, operation_type=MachineOperation.OperationType.CNC,
            area_sq_ft=Decimal("5"), material_name="Multy Wood", thickness_specification="8 mm",
            actor=self.manager, performed_by=self.manager,
        )
        self.assertEqual(cutting.total_cost, Decimal("300.0000"))
        self.assertEqual(engraving.total_cost, Decimal("250.0000"))
        self.assertEqual(cnc.total_cost, Decimal("300.0000"))
        self.assertEqual(cutting.rate_unit_snapshot, "minute")
        self.assertEqual(cnc.rate_unit_snapshot, "sq_ft")
        self.assertEqual(cnc.rate_snapshot, Decimal("60"))
        self.assertEqual(cnc.total_cost, Decimal("300.0000"))

    def test_machine_operation_service_rejects_non_finite_measurements(self):
        for field, value in (("duration_minutes", "NaN"), ("duration_minutes", "Infinity"),
                             ("area_sq_ft", "NaN"), ("area_sq_ft", "-Infinity")):
            with self.subTest(field=field, value=value):
                kwargs = {"duration_minutes": None, "area_sq_ft": None}
                kwargs[field] = Decimal(value)
                operation_type = (
                    MachineOperation.OperationType.CNC if field == "area_sq_ft"
                    else MachineOperation.OperationType.LASER_CUTTING
                )
                with self.assertRaises(ValidationError):
                    record_machine_operation(
                        job_card_id=self.job.pk,
                        operation_type=operation_type,
                        actor=self.manager,
                        performed_by=self.manager,
                        **kwargs,
                    )
        self.assertEqual(MachineOperation.objects.filter(job_card=self.job).count(), 0)

    def test_machine_operation_requires_configured_effective_rate(self):
        with self.assertRaises(ValidationError):
            record_machine_operation(
                job_card_id=self.job.pk, operation_type=MachineOperation.OperationType.LASER_CUTTING,
                duration_minutes=Decimal("5"), actor=self.manager, performed_by=self.manager,
            )

    def test_machine_operation_records_are_immutable(self):
        seed_supplied_machine_rates(division_id=self.division.pk, actor=self.manager)
        operation = record_machine_operation(
            job_card_id=self.job.pk, operation_type=MachineOperation.OperationType.LASER_CUTTING,
            duration_minutes=Decimal("5"), actor=self.manager, performed_by=self.manager,
        )
        with self.assertRaises(ValidationError):
            MachineOperation.objects.filter(pk=operation.pk).update(total_cost=Decimal("1"))
        with self.assertRaises(ValidationError):
            operation.delete()
        with self.assertRaises(ValidationError):
            operation.save()
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("UPDATE core_machineoperation SET total_cost = %s WHERE id = %s", ["1", operation.pk.hex])

    def test_machine_operation_api_returns_cost_snapshot(self):
        seed_supplied_machine_rates(division_id=self.division.pk, actor=self.manager)
        response = self.client.post("/api/production/machine-operations/", {
            "job_card": str(self.job.pk),
            "operation_type": "laser_cutting",
            "duration_minutes": "15",
            "description": "Laser cut test",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["rate_snapshot"], "20.0000")
        self.assertEqual(response.data["total_cost"], "300.0000")

    def test_job_costing_aggregates_multiple_machine_operations_labour_and_all_adjustment_categories(self):
        from datetime import timedelta
        from django.utils import timezone

        seed_supplied_machine_rates(division_id=self.division.pk, actor=self.manager)
        operations = [
            (MachineOperation.OperationType.LASER_CUTTING, {"duration_minutes": Decimal("5")}),
            (MachineOperation.OperationType.LASER_CUTTING, {"duration_minutes": Decimal("7")}),
            (MachineOperation.OperationType.LASER_ENGRAVING, {"duration_minutes": Decimal("3")}),
            (MachineOperation.OperationType.CNC, {
                "area_sq_ft": Decimal("2"), "material_name": "Multy Wood",
                "thickness_specification": "8 mm",
            }),
        ]
        recorded = []
        for operation_type, dimensions in operations:
            recorded.append(record_machine_operation(
                job_card_id=self.job.pk,
                operation_type=operation_type,
                actor=self.manager,
                performed_by=self.manager,
                **dimensions,
            ))

        started = timezone.now() - timedelta(hours=2)
        JobLabourRate.objects.create(
            division=self.division, staff=self.manager,
            hourly_rate=Decimal("100.0000"),
            effective_from=timezone.localdate(started), created_by=self.manager,
        )
        timer = WorkTimeEntry.objects.create(
            staff=self.manager, job_card=self.job, started_at=started,
            work_description="Assembly and finishing",
        )
        timer.ended_at = started + timedelta(hours=2)
        timer.save()
        timer.refresh_from_db()
        self.assertEqual(timer.labour_cost_snapshot, Decimal("200.0000"))

        adjustment_types = (
            JobCostAdjustment.CostType.CONSUMABLES,
            JobCostAdjustment.CostType.FINISHING,
            JobCostAdjustment.CostType.OVERHEAD,
            JobCostAdjustment.CostType.PACKING,
            JobCostAdjustment.CostType.DELIVERY,
            JobCostAdjustment.CostType.INSTALLATION,
            JobCostAdjustment.CostType.OTHER,
        )
        adjustment_amounts = {}
        for index, cost_type in enumerate(adjustment_types, start=1):
            amount = Decimal(index * 10)
            adjustment_amounts[cost_type] = amount
            JobCostAdjustment.objects.create(
                job_card=self.job, cost_type=cost_type,
                description=f"Verified {cost_type} cost",
                amount=amount, created_by=self.manager,
            )

        estimate_amounts = {
            "laser_cutting": Decimal("300.0000"),
            "laser_engraving": Decimal("75.0000"),
            "cnc": Decimal("120.0000"),
            "labour": Decimal("150.0000"),
            **{key: value + Decimal("5.0000") for key, value in adjustment_amounts.items()},
        }
        for cost_type, amount in estimate_amounts.items():
            JobCostEstimate.objects.create(
                job_card=self.job, cost_type=cost_type,
                description=f"Estimate {cost_type}", amount=amount,
                revision=1, created_by=self.manager,
            )

        JobCostClosure.objects.create(
            job_card=self.job, closed_by=self.manager,
            notes="Verified machine, labour and adjustment cost closure",
        )
        summary = calculate_job_cost(self.job)

        self.assertEqual(len(recorded), 4)
        self.assertEqual(summary["machine_operation_count"], 4)
        self.assertEqual(summary["machine_cost"], Decimal("435.0000"))
        self.assertEqual(summary["actual_cost_by_type"]["laser_cutting"], Decimal("240.0000"))
        self.assertEqual(summary["actual_cost_by_type"]["laser_engraving"], Decimal("75.0000"))
        self.assertEqual(summary["actual_cost_by_type"]["cnc"], Decimal("120.0000"))
        self.assertEqual(summary["labour_cost"], Decimal("200.0000"))
        self.assertEqual(summary["additional_cost"], sum(adjustment_amounts.values()))
        self.assertTrue(summary["complete"])
        self.assertEqual(summary["actual_cost"], Decimal("915.0000"))
        self.assertEqual(summary["estimated_cost"], sum(estimate_amounts.values()))
        self.assertEqual(summary["cost_variance"], Decimal("-45.0000"))
        self.assertEqual(summary["cost_variance_status"], "available")
        for cost_type, amount in adjustment_amounts.items():
            self.assertEqual(summary["actual_cost_by_type"][cost_type], amount)
            self.assertEqual(summary["cost_variance_by_type"][cost_type], Decimal("-5.0000"))

