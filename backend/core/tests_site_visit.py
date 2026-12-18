from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.files.storage import default_storage
import tempfile
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Permission, Role, RolePermission
from .site_visit_models import SiteVisit
from .site_visit_services import complete_site_visit, decide_site_visit, submit_site_visit_for_approval
from .tests_production_api import ProductionAPITests


class SiteVisitWorkflowTests(TestCase):
    def setUp(self):
        ProductionAPITests.setUp(self)
        self.client = self.client or APIClient()
        role = Role.objects.get(code="manager")
        for code in ("interior.sitevisit.view", "interior.sitevisit.record", "interior.sitevisit.approve"):
            permission, _ = Permission.objects.get_or_create(code=code, defaults={"description": code})
            RolePermission.objects.get_or_create(role=role, permission=permission)

    def create_visit(self):
        response = self.client.post("/api/interior/site-visits/", {
            "division": str(self.division.pk),
            "customer": str(self.order.customer_id),
            "visit_reference": "SV-TEST-001",
            "scheduled_at": (timezone.now() + timezone.timedelta(days=1)).isoformat(),
            "site_address": "Customer site address",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return SiteVisit.objects.get(pk=response.data["id"])

    def test_visit_can_be_scheduled_completed_submitted_and_approved(self):
        visit = self.create_visit()
        self.assertEqual(visit.status, SiteVisit.Status.SCHEDULED)
        visit = complete_site_visit(
            visit_id=visit.pk, actor=self.manager, visited_at=timezone.now(),
            measurements={"wall_width_mm": 2400, "wall_height_mm": 1800},
            visit_report="Wall assessed; dimensions recorded.",
            wall_space_condition="Sound wall surface.",
            lighting_conditions="Natural and ceiling lighting.",
            viewing_angle="Front-facing viewing angle.",
        )
        self.assertEqual(visit.status, SiteVisit.Status.COMPLETED)
        visit = submit_site_visit_for_approval(visit_id=visit.pk, actor=self.manager)
        self.assertEqual(visit.status, SiteVisit.Status.PENDING_APPROVAL)
        visit = decide_site_visit(visit_id=visit.pk, actor=self.manager, approve=True, note="Measurements reviewed.")
        self.assertEqual(visit.status, SiteVisit.Status.APPROVED)
        self.assertEqual(visit.approved_by_id, self.manager.pk)
        self.assertIsNotNone(visit.approved_at)
        self.assertEqual(visit.measurements["wall_width_mm"], 2400)

    def test_empty_measurements_cannot_complete_visit(self):
        visit = self.create_visit()
        with self.assertRaises(ValidationError):
            complete_site_visit(visit_id=visit.pk, actor=self.manager,
                visited_at=timezone.now(), measurements={}, visit_report="No measurements.")
        visit.refresh_from_db()
        self.assertEqual(visit.status, SiteVisit.Status.SCHEDULED)

    def test_scheduled_visit_cannot_be_submitted_without_completion(self):
        visit = self.create_visit()
        with self.assertRaises(ValidationError):
            submit_site_visit_for_approval(visit_id=visit.pk, actor=self.manager)

    def test_rejection_requires_reason_and_decision_is_final(self):
        visit = self.create_visit()
        visit = complete_site_visit(visit_id=visit.pk, actor=self.manager,
            visited_at=timezone.now(), measurements={"wall_width_mm": 2400},
            visit_report="Measurements recorded.")
        visit = submit_site_visit_for_approval(visit_id=visit.pk, actor=self.manager)
        with self.assertRaises(ValidationError):
            decide_site_visit(visit_id=visit.pk, actor=self.manager, approve=False, note="")
        visit = decide_site_visit(visit_id=visit.pk, actor=self.manager, approve=False, note="Please recheck the wall dimensions.")
        self.assertEqual(visit.status, SiteVisit.Status.REJECTED)
        with self.assertRaises(ValidationError):
            decide_site_visit(visit_id=visit.pk, actor=self.manager, approve=True, note="Retry.")


    @override_settings(MEDIA_ROOT=tempfile.gettempdir())
    def test_site_visit_evidence_download_is_shared_with_same_division_reviewers_only(self):
        visit = self.create_visit()
        key = default_storage.save(
            "private_uploads/site-visit-evidence-test.pdf",
            SimpleUploadedFile("site-visit-evidence-test.pdf", b"%PDF-1.4 site visit evidence", content_type="application/pdf"),
        )
        stored = None
        try:
            from .models import StoredFile
            stored = StoredFile.objects.create(
                storage_key=key,
                original_name="site-visit-evidence-test.pdf",
                mime_type="application/pdf",
                byte_size=28,
                checksum_sha256="c" * 64,
                uploaded_by=self.staff,
                is_private=True,
            )
            visit.evidence_files.add(stored)

            self.client.force_authenticate(self.manager.user)
            allowed = self.client.get(f"/api/files/{stored.pk}/")
            self.assertEqual(allowed.status_code, 200)
            self.assertIn("attachment", allowed["Content-Disposition"])

            self.client.force_authenticate(self.outsider.user)
            denied = self.client.get(f"/api/files/{stored.pk}/")
            self.assertEqual(denied.status_code, 403)
        finally:
            default_storage.delete(key)


    def test_site_visit_api_is_division_scoped(self):
        visit = self.create_visit()
        self.client.force_authenticate(self.outsider.user)
        response = self.client.get("/api/interior/site-visits/")
        self.assertEqual(response.status_code, 403)
