from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.test import TestCase

from .machine_models import MachineOperation, MachineRate
from .machine_services import record_machine_operation, seed_supplied_machine_rates
from .models import JobCard, Permission, Role, RolePermission, StaffRole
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
