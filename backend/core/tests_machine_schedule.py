from datetime import timedelta
from decimal import Decimal

from django.core.files.storage import default_storage
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from .machine_schedule_models import MachineAsset, MachineSchedule
from .machine_schedule_services import create_machine_asset, create_machine_schedule, transition_machine_schedule
from .models import AuditEvent, DesignRevision, DesignRevisionFile, JobCard, StoredFile
from .tests_production_api import ProductionAPITests
from .services import record_design_approval


class MachineScheduleWorkflowTests(TestCase):
    def setUp(self):
        ProductionAPITests.setUp(self)
        from .models import Role, StaffRole, Permission, RolePermission
        founder_role = Role.objects.create(code="founder", name="Founder")
        StaffRole.objects.create(staff=self.manager, role=founder_role, division=None)
        permission, _ = Permission.objects.get_or_create(
            code="production.machine.record",
            defaults={"description": "Schedule and record machine jobs."},
        )
        manager_role = Role.objects.get(code="manager")
        RolePermission.objects.get_or_create(role=manager_role, permission=permission)

        self.revision = DesignRevision.objects.create(
            design_record=self.revision.design_record, revision_number=2,
            status="submitted", created_by=self.manager,
        )
        self.cutting_file = StoredFile.objects.create(
            storage_key="machine-schedule/test-cutting-file.dxf",
            original_name="approved-cutting-file.dxf", mime_type="application/dxf",
            byte_size=128, uploaded_by=self.manager,
        )
        DesignRevisionFile.objects.create(
            design_revision=self.revision, stored_file=self.cutting_file,
        )
        record_design_approval(
            revision_id=self.revision.pk, reviewer_type="customer",
            decision="approved", actor=self.manager,
        )
        record_design_approval(
            revision_id=self.revision.pk, reviewer_type="manager",
            decision="approved", actor=self.manager,
        )
        response = self.client.post("/api/job-cards/", {
            "job_number": "MACHINE-SCHEDULE-JOB",
            "sales_order": str(self.order.pk),
            "approved_design_revision": str(self.revision.pk),
            "division": str(self.division.pk),
            "department": str(self.department.pk),
            "requirements": "Machine schedule test",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.job = JobCard.objects.get(pk=response.data["id"])
        self.stage = self.job.stages.get(stage_code="wood-cnc-cutting")
        self.machine = create_machine_asset(
            division_id=self.division.pk, asset_code="CNC-01",
            name="CNC Router 01", machine_type=MachineAsset.MachineType.CNC,
            actor=self.manager, location="Factory floor",
        )
        self.start = timezone.now() + timedelta(hours=1)
        self.end = self.start + timedelta(hours=2)

    def create_schedule(self, **overrides):
        values = {
            "machine_id": self.machine.pk, "job_card_id": self.job.pk,
            "production_stage_id": self.stage.pk, "cutting_file_id": self.cutting_file.pk,
            "assigned_to_id": self.staff.pk, "scheduled_start": self.start,
            "scheduled_end": self.end, "actor": self.manager,
        }
        values.update(overrides)
        return create_machine_schedule(**values)

    def test_schedule_requires_approved_file_and_records_complete_machine_lifecycle(self):
        schedule = self.create_schedule()
        self.assertEqual(schedule.status, MachineSchedule.Status.SCHEDULED)
        self.assertEqual(schedule.approved_design_revision_id, self.revision.pk)
        started = transition_machine_schedule(
            schedule_id=schedule.pk, action="start", actor=self.manager,
        )
        self.assertEqual(started.status, MachineSchedule.Status.IN_PROGRESS)
        self.assertIsNotNone(started.actual_start)
        completed = transition_machine_schedule(
            schedule_id=schedule.pk, action="complete", actor=self.manager,
            downtime_minutes=12, downtime_reason="Tool alignment",
            waste_quantity=Decimal("0.250"), waste_unit="sq_ft",
            waste_reason="Damaged edge during cutting",
            completion_evidence_id=self.cutting_file.pk,
        )
        self.assertEqual(completed.status, MachineSchedule.Status.COMPLETED)
        self.assertIsNotNone(completed.actual_end)
        self.assertEqual(completed.downtime_minutes, 12)
        self.assertEqual(completed.waste_quantity, Decimal("0.250"))
        self.assertEqual(
            AuditEvent.objects.filter(entity_type="MachineSchedule", entity_id=schedule.pk).count(), 3,
        )

    def test_hold_resume_and_cancel_follow_allowed_state_transitions(self):
        schedule = self.create_schedule()

        with self.assertRaises(ValidationError):
            transition_machine_schedule(
                schedule_id=schedule.pk, action="resume", actor=self.manager,
            )

        started = transition_machine_schedule(
            schedule_id=schedule.pk, action="start", actor=self.manager,
        )
        self.assertEqual(started.status, MachineSchedule.Status.IN_PROGRESS)

        held = transition_machine_schedule(
            schedule_id=schedule.pk, action="hold", actor=self.manager,
        )
        self.assertEqual(held.status, MachineSchedule.Status.ON_HOLD)

        with self.assertRaises(ValidationError):
            transition_machine_schedule(
                schedule_id=schedule.pk, action="hold", actor=self.manager,
            )

        resumed = transition_machine_schedule(
            schedule_id=schedule.pk, action="resume", actor=self.manager,
        )
        self.assertEqual(resumed.status, MachineSchedule.Status.IN_PROGRESS)

        completed = transition_machine_schedule(
            schedule_id=schedule.pk, action="complete", actor=self.manager,
        )
        self.assertEqual(completed.status, MachineSchedule.Status.COMPLETED)

        with self.assertRaises(ValidationError):
            transition_machine_schedule(
                schedule_id=schedule.pk, action="cancel", actor=self.manager,
            )

        cancellable = self.create_schedule(
            scheduled_start=self.end + timedelta(hours=1),
            scheduled_end=self.end + timedelta(hours=3),
        )
        cancelled = transition_machine_schedule(
            schedule_id=cancellable.pk, action="cancel", actor=self.manager,
        )
        self.assertEqual(cancelled.status, MachineSchedule.Status.CANCELLED)
        self.assertEqual(
            AuditEvent.objects.filter(
                entity_type="MachineSchedule", entity_id=schedule.pk,
            ).count(),
            5,
        )

    def test_overlapping_machine_schedule_is_rejected(self):
        self.create_schedule()
        with self.assertRaises(ValidationError):
            self.create_schedule(
                scheduled_start=self.start + timedelta(minutes=30),
                scheduled_end=self.end + timedelta(hours=1),
            )

    def test_schedule_rejects_file_not_attached_to_locked_approved_revision(self):
        other_file = StoredFile.objects.create(
            storage_key="machine-schedule/unapproved-file.dxf",
            original_name="unapproved.dxf", mime_type="application/dxf",
            byte_size=64, uploaded_by=self.manager,
        )
        with self.assertRaises(ValidationError):
            self.create_schedule(cutting_file_id=other_file.pk)

    def test_machine_cannot_be_scheduled_while_under_maintenance(self):
        self.machine.status = MachineAsset.Status.MAINTENANCE
        self.machine.save()
        with self.assertRaises(ValidationError):
            self.create_schedule()

    def test_machine_type_must_match_production_stage(self):
        self.machine.machine_type = MachineAsset.MachineType.LASER
        self.machine.save()
        with self.assertRaises(ValidationError):
            self.create_schedule()

    def test_completion_metrics_cannot_be_submitted_during_start(self):
        schedule = self.create_schedule()
        with self.assertRaises(ValidationError):
            transition_machine_schedule(
                schedule_id=schedule.pk, action="start", actor=self.manager,
                downtime_minutes=5, downtime_reason="Unexpected delay",
            )
        schedule.refresh_from_db()
        self.assertEqual(schedule.status, MachineSchedule.Status.SCHEDULED)

    def test_completion_evidence_must_belong_to_machine_division(self):
        from .models import Division, StaffProfile
        other_division = Division.objects.create(code="other-machine", name="Other Machine Division")
        other_user = type(self.manager.user).objects.create_user(
            username="other-machine-uploader", password="test-password",
        )
        other_staff = StaffProfile.objects.create(
            user=other_user, display_name="Other Division Uploader",
        )
        from .models import StaffDivision
        StaffDivision.objects.create(staff=other_staff, division=other_division)
        evidence = StoredFile.objects.create(
            storage_key="machine-schedule/foreign-evidence.jpg",
            original_name="foreign-evidence.jpg", mime_type="image/jpeg",
            byte_size=128, uploaded_by=other_staff,
        )
        schedule = self.create_schedule()
        transition_machine_schedule(schedule_id=schedule.pk, action="start", actor=self.manager)
        with self.assertRaises(ValidationError):
            transition_machine_schedule(
                schedule_id=schedule.pk, action="complete", actor=self.manager,
                completion_evidence_id=evidence.pk,
            )
        schedule.refresh_from_db()
        self.assertEqual(schedule.status, MachineSchedule.Status.IN_PROGRESS)


    def test_maintenance_lifecycle_blocks_machine_and_restores_availability(self):
        from .machine_schedule_models import MachineMaintenanceRecord
        record = MachineMaintenanceRecord.objects.create(
            machine=self.machine, maintenance_type=MachineMaintenanceRecord.MaintenanceType.PREVENTIVE,
            description="Quarterly spindle service", scheduled_at=timezone.now(),
            created_by=self.manager,
        )
        from .machine_maintenance_views import MachineMaintenanceTransitionView
        from rest_framework.test import APIRequestFactory, force_authenticate
        factory = APIRequestFactory()
        request = factory.post("/api/production/machine-maintenance/%s/transition/" % record.pk,
            {"action": "start"}, format="json")
        force_authenticate(request, user=self.manager.user)
        response = MachineMaintenanceTransitionView.as_view()(request, record_id=record.pk)
        self.assertEqual(response.status_code, 200, getattr(response, "data", None))
        self.machine.refresh_from_db()
        self.assertEqual(self.machine.status, MachineAsset.Status.MAINTENANCE)
        with self.assertRaises(ValidationError):
            self.create_schedule(
                scheduled_start=self.end + timedelta(hours=1),
                scheduled_end=self.end + timedelta(hours=3),
            )
        request = factory.post("/api/production/machine-maintenance/%s/transition/" % record.pk,
            {"action": "complete", "cost": "1250.00", "downtime_minutes": 90}, format="json")
        force_authenticate(request, user=self.manager.user)
        response = MachineMaintenanceTransitionView.as_view()(request, record_id=record.pk)
        self.assertEqual(response.status_code, 200, getattr(response, "data", None))
        record.refresh_from_db()
        self.machine.refresh_from_db()
        self.assertEqual(record.status, MachineMaintenanceRecord.Status.COMPLETED)
        self.assertEqual(record.cost, Decimal("1250.00"))
        self.assertEqual(record.downtime_minutes, 90)
        self.assertEqual(self.machine.status, MachineAsset.Status.ACTIVE)
        with self.assertRaises(ValidationError):
            record.notes = "tampered"
            record.save()

    def test_machine_kpis_report_completed_runtime_and_separate_waste_units(self):
        from .machine_maintenance_views import MachineKPIView
        from rest_framework.test import APIRequestFactory, force_authenticate
        schedule = self.create_schedule()
        schedule.status = MachineSchedule.Status.COMPLETED
        schedule.actual_start = timezone.now() - timedelta(hours=2)
        schedule.actual_end = timezone.now() - timedelta(hours=1)
        schedule.downtime_minutes = 15
        schedule.downtime_reason = "Tool change"
        schedule.waste_quantity = Decimal("0.5")
        schedule.waste_unit = "sq_ft"
        schedule.waste_reason = "Edge trim"
        schedule.save()
        factory = APIRequestFactory()
        request = factory.get("/api/production/machine-kpis/")
        force_authenticate(request, user=self.manager.user)
        response = MachineKPIView.as_view()(request)
        self.assertEqual(response.status_code, 200, getattr(response, "data", None))
        row = next(item for item in response.data["machines"] if item["machine_id"] == str(self.machine.pk))
        self.assertEqual(row["completed_jobs"], 1)
        self.assertEqual(row["schedule_runtime_hours"], 1.0)
        self.assertEqual(row["production_downtime_minutes"], 15)
        self.assertEqual(row["waste_by_unit"], {"sq_ft": "0.500"})


    def _schedule_api_payload(self, **overrides):
        payload = {
            "machine": str(self.machine.pk),
            "job_card": str(self.job.pk),
            "production_stage": str(self.stage.pk),
            "cutting_file": str(self.cutting_file.pk),
            "assigned_to": str(self.staff.pk),
            "scheduled_start": self.start.isoformat(),
            "scheduled_end": self.end.isoformat(),
            "notes": "Machine schedule API acceptance",
        }
        payload.update(overrides)
        return payload

    def test_machine_schedule_api_rejects_overlapping_active_schedule(self):
        first = self.client.post(
            "/api/production/machine-schedules/", self._schedule_api_payload(), format="json"
        )
        self.assertEqual(first.status_code, 201, first.data)
        overlapping = self.client.post(
            "/api/production/machine-schedules/",
            self._schedule_api_payload(
                scheduled_start=(self.start + timedelta(minutes=15)).isoformat(),
                scheduled_end=(self.end + timedelta(minutes=30)).isoformat(),
            ), format="json",
        )
        self.assertEqual(overlapping.status_code, 400, overlapping.data)
        self.assertEqual(MachineSchedule.objects.filter(machine=self.machine).count(), 1)

    def test_machine_status_cannot_be_changed_while_maintenance_is_in_progress(self):
        from .machine_schedule_models import MachineMaintenanceRecord
        from .machine_maintenance_views import MachineMaintenanceTransitionView
        from rest_framework.test import APIRequestFactory, force_authenticate

        record = MachineMaintenanceRecord.objects.create(
            machine=self.machine,
            maintenance_type=MachineMaintenanceRecord.MaintenanceType.CORRECTIVE,
            description="Status lock regression",
            scheduled_at=timezone.now(),
            created_by=self.manager,
        )
        factory = APIRequestFactory()
        start = factory.post(
            f"/api/production/machine-maintenance/{record.pk}/transition/",
            {"action": "start"}, format="json",
        )
        force_authenticate(start, user=self.manager.user)
        started = MachineMaintenanceTransitionView.as_view()(start, record_id=record.pk)
        self.assertEqual(started.status_code, 200, getattr(started, "data", None))

        for requested_status in (MachineAsset.Status.ACTIVE, MachineAsset.Status.OUT_OF_SERVICE):
            response = self.client.post(
                f"/api/production/machines/{self.machine.pk}/set-status/",
                {"status": requested_status}, format="json",
            )
            self.assertEqual(response.status_code, 400, response.data)
            self.machine.refresh_from_db()
            self.assertEqual(self.machine.status, MachineAsset.Status.MAINTENANCE)

    def test_machine_schedule_api_rejects_machine_in_maintenance(self):
        maintenance = self.client.post(
            f"/api/production/machines/{self.machine.pk}/set-status/",
            {"status": MachineAsset.Status.MAINTENANCE}, format="json",
        )
        self.assertEqual(maintenance.status_code, 200, maintenance.data)
        denied = self.client.post(
            "/api/production/machine-schedules/", self._schedule_api_payload(), format="json"
        )
        self.assertEqual(denied.status_code, 400, denied.data)
        self.assertEqual(MachineSchedule.objects.filter(machine=self.machine).count(), 0)
