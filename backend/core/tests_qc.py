from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from .models import JobCard, ProductionStage, Permission, Role, RolePermission, StoredFile, StaffProfile, StaffDivision
from .qc_models import QCInspection
from .qc_services import record_qc_inspection
from .tests_production_api import ProductionAPITests


class QCInspectionTests(TestCase):
    def setUp(self):
        ProductionAPITests.setUp(self)
        response = ProductionAPITests.create_job_card(self, "QC-TEST-JOB")
        self.assertEqual(response.status_code, 201, response.data)
        self.job = JobCard.objects.get(pk=response.data["id"])
        self.evidence = StoredFile.objects.create(storage_key="qc-test/evidence.jpg", original_name="evidence.jpg", mime_type="image/jpeg", byte_size=128, checksum_sha256="a".ljust(64, "0"), uploaded_by=self.manager)
        role = Role.objects.get(code="manager")
        permission, _ = Permission.objects.get_or_create(
            code="production.qc.inspect",
            defaults={"description": "Record quality inspections."},
        )
        RolePermission.objects.get_or_create(role=role, permission=permission)
        self.results = {
            code: {"result": "passed", "reason": ""}
            for code in {"design","measurements","cutting","assembly","sticking","polishing",
                "finishing","colour","electrical_led","appearance","packing"}
        }

    def test_department_scoped_qc_history_hides_sibling_department_records(self):
        from .models import Department, StaffRole
        sibling_department = Department.objects.create(
            division=self.job.division, name="QC Sibling Department"
        )
        sibling_response = self.client.post(
            "/api/job-cards/",
            {
                "job_number": "QC-SIBLING-DEPT-JOB",
                "sales_order": str(self.job.sales_order_id),
                "approved_design_revision": str(self.job.approved_design_revision_id),
                "division": str(self.job.division_id),
                "department": str(sibling_department.pk),
                "requirements": "Sibling department QC scope fixture",
            },
            format="json",
        )
        self.assertEqual(sibling_response.status_code, 201, sibling_response.data)
        sibling_job = JobCard.objects.get(pk=sibling_response.data["id"])
        own_inspection = record_qc_inspection(
            job_card_id=self.job.pk, checklist_results=self.results, defects=[],
            actor=self.manager, evidence_file_id=self.evidence.pk,
        )
        sibling_inspection = record_qc_inspection(
            job_card_id=sibling_job.pk, checklist_results=self.results, defects=[],
            actor=self.manager, evidence_file_id=self.evidence.pk,
        )

        StaffRole.objects.filter(staff=self.manager, role__code="manager").delete()
        scoped_role = Role.objects.create(
            code="qc-department-manager", name="QC Department Manager"
        )
        permission = Permission.objects.get(code="production.qc.inspect")
        RolePermission.objects.create(role=scoped_role, permission=permission)
        StaffRole.objects.create(
            staff=self.manager, role=scoped_role,
            division=self.job.division, department=self.job.department,
        )

        response = self.client.get("/api/production/qc-inspections/")
        self.assertEqual(response.status_code, 200, response.data)
        inspection_items = response.data.get("results", []) if isinstance(response.data, dict) else response.data
        inspection_ids = {str(item["id"]) for item in inspection_items}
        self.assertIn(str(own_inspection.pk), inspection_ids)
        self.assertNotIn(str(sibling_inspection.pk), inspection_ids)

    def test_passed_inspection_completes_qc_stage(self):
        inspection = record_qc_inspection(
            job_card_id=self.job.pk, checklist_results=self.results, defects=[],
            actor=self.manager, evidence_file_id=self.evidence.pk, remarks="All checklist items passed.",
        )
        self.assertEqual(inspection.status, QCInspection.Status.PASSED)
        stage = self.job.stages.get(stage_code="final-assembly-qc")
        stage.refresh_from_db()
        self.assertEqual(stage.status, ProductionStage.Status.COMPLETED)
        self.assertEqual(inspection.inspection_number, 1)

    def test_inspection_requires_uploaded_evidence(self):
        with self.assertRaises(ValidationError):
            record_qc_inspection(
                job_card_id=self.job.pk, checklist_results=self.results, defects=[],
                actor=self.manager,
            )
        self.assertEqual(QCInspection.objects.filter(job_card=self.job).count(), 0)

    def test_failed_item_creates_rework_assignment_and_reinspection_history(self):
        self.results["polishing"] = {"result": "failed", "reason": ""}
        stage = self.job.stages.get(stage_code="polishing-painting")
        inspection = record_qc_inspection(
            job_card_id=self.job.pk, checklist_results=self.results,
            defects=[{
                "checklist_item": "polishing", "defect_type": "Surface finish",
                "severity": "major", "description": "Visible uneven finish",
                "rework_stage": str(stage.pk), "assigned_to": str(self.manager.pk),
            }],
            actor=self.manager, evidence_file_id=self.evidence.pk, remarks="Return to polishing.",
        )
        self.assertEqual(inspection.status, QCInspection.Status.REWORK_REQUIRED)
        stage.refresh_from_db()
        self.assertEqual(stage.status, ProductionStage.Status.REWORK)
        self.assertEqual(stage.assigned_to_id, self.manager.pk)
        qc_stage = self.job.stages.get(stage_code="final-assembly-qc")
        qc_stage.refresh_from_db()
        self.assertEqual(qc_stage.status, ProductionStage.Status.REWORK)

        self.results["polishing"] = {"result": "passed", "reason": ""}
        with self.assertRaises(ValidationError):
            record_qc_inspection(
                job_card_id=self.job.pk, checklist_results=self.results, defects=[],
                actor=self.manager, evidence_file_id=self.evidence.pk, reinspection_of_id=inspection.pk,
                remarks="Cannot re-inspect before production rework is complete.",
            )
        stage.status = ProductionStage.Status.COMPLETED
        stage.save()
        passed = record_qc_inspection(
            job_card_id=self.job.pk, checklist_results=self.results, defects=[],
            actor=self.manager, evidence_file_id=self.evidence.pk, reinspection_of_id=inspection.pk,
            remarks="Rework verified and passed.",
        )
        self.assertEqual(passed.status, QCInspection.Status.PASSED)
        self.assertEqual(passed.inspection_number, 2)
        self.assertEqual(passed.reinspection_of_id, inspection.pk)

    def test_failed_inspection_cannot_be_bypassed_without_reinspection_reference(self):
        self.results["cutting"] = {"result": "failed", "reason": ""}
        stage = self.job.stages.get(stage_code="acrylic-laser-cutting")
        failed = record_qc_inspection(
            job_card_id=self.job.pk, checklist_results=self.results,
            defects=[{
                "checklist_item": "cutting", "defect_type": "Cut accuracy",
                "severity": "major", "description": "Dimension outside approved tolerance",
                "rework_stage": str(stage.pk),
            }],
            actor=self.manager, evidence_file_id=self.evidence.pk,
        )
        stage.status = ProductionStage.Status.COMPLETED
        stage.save()
        with self.assertRaises(ValidationError):
            record_qc_inspection(
                job_card_id=self.job.pk, checklist_results=self.results, defects=[],
                actor=self.manager, evidence_file_id=self.evidence.pk,
            )
        self.assertEqual(QCInspection.objects.filter(job_card=self.job).count(), 1)

    def test_passed_job_cannot_receive_an_unlinked_duplicate_inspection(self):
        first = record_qc_inspection(
            job_card_id=self.job.pk, checklist_results=self.results, defects=[],
            actor=self.manager, evidence_file_id=self.evidence.pk,
        )
        with self.assertRaises(ValidationError):
            record_qc_inspection(
                job_card_id=self.job.pk, checklist_results=self.results, defects=[],
                actor=self.manager, evidence_file_id=self.evidence.pk,
            )
        self.assertEqual(first.status, QCInspection.Status.PASSED)
        self.assertEqual(QCInspection.objects.filter(job_card=self.job).count(), 1)

    def test_defect_cannot_be_attached_to_a_checklist_item_that_passed(self):
        stage = self.job.stages.get(stage_code="polishing-painting")
        with self.assertRaises(ValidationError):
            record_qc_inspection(
                job_card_id=self.job.pk, checklist_results=self.results,
                defects=[{
                    "checklist_item": "polishing", "defect_type": "Surface finish",
                    "severity": "minor", "description": "Unreported checklist failure",
                    "rework_stage": str(stage.pk),
                }],
                actor=self.manager, evidence_file_id=self.evidence.pk,
            )
        self.assertEqual(QCInspection.objects.filter(job_card=self.job).count(), 0)

    def test_failed_checklist_item_requires_a_linked_production_defect(self):
        self.results["measurements"] = {"result": "failed", "reason": ""}
        with self.assertRaises(ValidationError):
            record_qc_inspection(
                job_card_id=self.job.pk, checklist_results=self.results, defects=[],
                actor=self.manager, evidence_file_id=self.evidence.pk,
            )
        self.assertEqual(QCInspection.objects.filter(job_card=self.job).count(), 0)

    def test_reinspection_must_target_latest_failed_inspection(self):
        self.results["polishing"] = {"result": "failed", "reason": ""}
        stage = self.job.stages.get(stage_code="polishing-painting")
        first = record_qc_inspection(
            job_card_id=self.job.pk, checklist_results=self.results,
            defects=[{
                "checklist_item": "polishing", "defect_type": "Surface finish",
                "severity": "major", "description": "Uneven finish",
                "rework_stage": str(stage.pk),
            }],
            actor=self.manager, evidence_file_id=self.evidence.pk,
        )
        stage.status = ProductionStage.Status.COMPLETED
        stage.save()
        second = record_qc_inspection(
            job_card_id=self.job.pk, checklist_results=self.results,
            defects=[{
                "checklist_item": "polishing", "defect_type": "Surface finish",
                "severity": "minor", "description": "Still uneven",
                "rework_stage": str(stage.pk),
            }],
            actor=self.manager, evidence_file_id=self.evidence.pk, reinspection_of_id=first.pk,
        )
        with self.assertRaises(ValidationError):
            record_qc_inspection(
                job_card_id=self.job.pk, checklist_results=self.results, defects=[],
                actor=self.manager, evidence_file_id=self.evidence.pk, reinspection_of_id=first.pk,
            )
        self.assertEqual(QCInspection.objects.filter(job_card=self.job).count(), 2)

    def test_not_applicable_check_requires_reason(self):
        self.results["electrical_led"] = {"result": "not_applicable", "reason": ""}
        with self.assertRaises(ValidationError):
            record_qc_inspection(
                job_card_id=self.job.pk, checklist_results=self.results, defects=[],
                actor=self.manager, evidence_file_id=self.evidence.pk,
            )

    def test_defect_must_target_stage_in_same_job(self):
        other_job_response = ProductionAPITests.create_job_card(self, "QC-OTHER-JOB")
        other_job = JobCard.objects.get(pk=other_job_response.data["id"])
        other_stage = other_job.stages.first()
        with self.assertRaises(ValidationError):
            record_qc_inspection(
                job_card_id=self.job.pk, checklist_results=self.results,
                defects=[{
                    "checklist_item": "appearance", "defect_type": "Damage",
                    "severity": "critical", "description": "Cracked edge",
                    "rework_stage": str(other_stage.pk),
                }],
                actor=self.manager, evidence_file_id=self.evidence.pk,
            )

    def test_inspection_history_is_immutable_through_model_and_database(self):
        inspection = record_qc_inspection(
            job_card_id=self.job.pk, checklist_results=self.results, defects=[],
            actor=self.manager, evidence_file_id=self.evidence.pk,
        )
        with self.assertRaises(ValidationError):
            QCInspection.objects.filter(pk=inspection.pk).update(remarks="rewritten")
        with self.assertRaises(ValidationError):
            inspection.save()
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("UPDATE core_qcinspection SET remarks = %s WHERE id = %s", ["rewritten", inspection.pk.hex])

    def test_staff_without_qc_permission_cannot_inspect_other_division_job(self):
        with self.assertRaises(ValidationError):
            record_qc_inspection(
                job_card_id=self.job.pk, checklist_results=self.results, defects=[],
                actor=self.outsider,
            )


    def test_packing_delivery_completion_is_blocked_until_qc_passes(self):
        packing = self.job.stages.get(stage_code="packing-installation")
        response = self.client.post(
            f"/api/production-stages/{packing.pk}/progress/",
            {"status": "completed", "note": "Attempt before QC"},
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        record_qc_inspection(
            job_card_id=self.job.pk, checklist_results=self.results, defects=[],
            actor=self.manager, evidence_file_id=self.evidence.pk, remarks="All QC checks passed.",
        )
        response = self.client.post(
            f"/api/production-stages/{packing.pk}/progress/",
            {"status": "completed", "note": "Packing released after QC pass"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)


    def test_authenticated_qc_api_denies_foreign_division_actor(self):
        client = APIClient()
        client.force_authenticate(self.outsider.user)
        response = client.post("/api/production/qc-inspections/", {
            "job_card": str(self.job.pk),
            "checklist_results": self.results,
            "defects": [],
            "evidence_file": str(self.evidence.pk),
            "remarks": "Cross-division QC acceptance attempt",
        }, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(QCInspection.objects.filter(job_card=self.job).count(), 0)


    def test_same_division_staff_without_qc_permission_cannot_create_inspection(self):
        user = get_user_model().objects.create_user(
            username="qc-same-division-denied", password="test-password-123"
        )
        staff = StaffProfile.objects.create(user=user, display_name="QC No Permission")
        StaffDivision.objects.create(staff=staff, division=self.job.division)
        client = APIClient()
        client.force_authenticate(user)
        before = QCInspection.objects.filter(job_card=self.job).count()
        response = client.post("/api/production/qc-inspections/", {
            "job_card": str(self.job.pk),
            "checklist_results": self.results,
            "defects": [],
            "evidence_file": str(self.evidence.pk),
            "remarks": "Same-division user without QC permission must be denied.",
        }, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(QCInspection.objects.filter(job_card=self.job).count(), before)

    def test_qc_api_rejects_evidence_from_another_division(self):
        from .models import Division, StaffProfile, StaffDivision
        other_division = Division.objects.create(code="qc-evidence-other", name="QC Evidence Other")
        other_user = type(self.manager.user).objects.create_user(
            username="qc-foreign-evidence-uploader", password="test-password-123"
        )
        other_staff = StaffProfile.objects.create(user=other_user, display_name="Foreign Evidence Uploader")
        StaffDivision.objects.create(staff=other_staff, division=other_division)
        foreign_evidence = StoredFile.objects.create(
            storage_key="qc-test/foreign-evidence.jpg", original_name="foreign-evidence.jpg",
            mime_type="image/jpeg", byte_size=128, checksum_sha256="b".ljust(64, "0"),
            uploaded_by=other_staff,
        )
        response = self.client.post("/api/production/qc-inspections/", {
            "job_card": str(self.job.pk),
            "checklist_results": self.results,
            "defects": [],
            "evidence_file": str(foreign_evidence.pk),
            "remarks": "Foreign evidence must be rejected",
        }, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(QCInspection.objects.filter(job_card=self.job).count(), 0)


    def test_qc_api_requires_evidence_and_defect_for_failed_checklist_item(self):
        missing_evidence = self.client.post("/api/production/qc-inspections/", {
            "job_card": str(self.job.pk),
            "checklist_results": self.results,
            "defects": [],
            "remarks": "API acceptance: evidence is mandatory",
        }, format="json")
        self.assertEqual(missing_evidence.status_code, 400, missing_evidence.data)
        self.assertEqual(QCInspection.objects.filter(job_card=self.job).count(), 0)

        failed_results = dict(self.results)
        failed_results["measurements"] = {"result": "failed", "reason": "Outside approved tolerance"}
        missing_defect = self.client.post("/api/production/qc-inspections/", {
            "job_card": str(self.job.pk),
            "checklist_results": failed_results,
            "defects": [],
            "evidence_file": str(self.evidence.pk),
            "remarks": "API acceptance: failed item must create linked defect",
        }, format="json")
        self.assertEqual(missing_defect.status_code, 400, missing_defect.data)
        self.assertEqual(QCInspection.objects.filter(job_card=self.job).count(), 0)
