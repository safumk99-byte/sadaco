from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from .delivery_models import DeliveryJob
from .delivery_services import create_delivery_job, transition_delivery
from .models import JobCard, Permission, Role, RolePermission, StoredFile, StaffProfile, StaffDivision
from .qc_services import record_qc_inspection
from .tests_production_api import ProductionAPITests


class DeliveryWorkflowTests(TestCase):
    def setUp(self):
        ProductionAPITests.setUp(self)
        response = ProductionAPITests.create_job_card(self, "DELIVERY-TEST-JOB")
        self.assertEqual(response.status_code, 201, response.data)
        self.job = JobCard.objects.get(pk=response.data["id"])
        self.evidence = StoredFile.objects.create(storage_key="delivery-test/evidence.jpg", original_name="evidence.jpg", mime_type="image/jpeg", byte_size=128, checksum_sha256="b".ljust(64, "0"), uploaded_by=self.manager)
        self.job.sales_order.approved_credit = True
        self.job.sales_order.save(update_fields=["approved_credit"])
        role = Role.objects.get(code="manager")
        for code in ("production.qc.inspect","production.delivery.manage"):
            permission, _ = Permission.objects.get_or_create(code=code, defaults={"description":code})
            RolePermission.objects.get_or_create(role=role, permission=permission)
        self.checklist = {
            code: {"result":"passed","reason":""}
            for code in ("design","measurements","cutting","assembly","sticking","polishing",
                "finishing","colour","electrical_led","appearance","packing")
        }

    def clear_qc_and_packing(self):
        record_qc_inspection(job_card_id=self.job.pk,checklist_results=self.checklist,
            defects=[],actor=self.manager,remarks="QC passed.",evidence_file_id=self.evidence.pk)
        packing = self.job.stages.get(stage_code="packing-installation")
        packing.status = "completed"
        packing.save()

    def test_department_scoped_delivery_history_hides_sibling_department_records(self):
        from .models import Department, StaffRole
        sibling_department = Department.objects.create(
            division=self.job.division, name="Delivery Sibling Department"
        )
        sibling_response = self.client.post(
            "/api/job-cards/",
            {
                "job_number": "DELIVERY-SIBLING-DEPT-JOB",
                "sales_order": str(self.job.sales_order_id),
                "approved_design_revision": str(self.job.approved_design_revision_id),
                "division": str(self.job.division_id),
                "department": str(sibling_department.pk),
                "requirements": "Sibling department delivery scope fixture",
            },
            format="json",
        )
        self.assertEqual(sibling_response.status_code, 201, sibling_response.data)
        sibling_job = JobCard.objects.get(pk=sibling_response.data["id"])

        for job in (self.job, sibling_job):
            record_qc_inspection(
                job_card_id=job.pk, checklist_results=self.checklist, defects=[],
                actor=self.manager, evidence_file_id=self.evidence.pk,
            )
            packing = job.stages.get(stage_code="packing-installation")
            packing.status = "completed"
            packing.save()
        own_delivery = create_delivery_job(
            job_card_id=self.job.pk, delivery_address="Own department destination",
            contact_name="Customer", contact_phone="9000000000",
            installation_required=False, actor=self.manager,
        )
        sibling_delivery = create_delivery_job(
            job_card_id=sibling_job.pk, delivery_address="Sibling department destination",
            contact_name="Customer", contact_phone="9000000001",
            installation_required=False, actor=self.manager,
        )

        StaffRole.objects.filter(staff=self.manager, role__code="manager").delete()
        scoped_role = Role.objects.create(
            code="delivery-department-manager", name="Delivery Department Manager"
        )
        permission = Permission.objects.get(code="production.delivery.manage")
        RolePermission.objects.create(role=scoped_role, permission=permission)
        StaffRole.objects.create(
            staff=self.manager, role=scoped_role,
            division=self.job.division, department=self.job.department,
        )

        response = self.client.get("/api/production/deliveries/")
        self.assertEqual(response.status_code, 200, response.data)
        delivery_items = response.data.get("results", []) if isinstance(response.data, dict) else response.data
        delivery_ids = {str(item["id"]) for item in delivery_items}
        self.assertIn(str(own_delivery.pk), delivery_ids)
        self.assertNotIn(str(sibling_delivery.pk), delivery_ids)


    def test_same_division_staff_without_delivery_permission_cannot_create_delivery(self):
        user = get_user_model().objects.create_user(
            username="delivery-same-division-denied", password="test-password-123"
        )
        staff = StaffProfile.objects.create(user=user, display_name="Delivery No Permission")
        StaffDivision.objects.create(staff=staff, division=self.job.division)
        client = APIClient()
        client.force_authenticate(user)
        before = DeliveryJob.objects.filter(job_card=self.job).count()
        response = client.post("/api/production/deliveries/", {
            "job_card": str(self.job.pk),
            "delivery_address": "Permission test address",
            "contact_name": "Customer",
            "contact_phone": "9000000000",
            "installation_required": False,
        }, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(DeliveryJob.objects.filter(job_card=self.job).count(), before)

    def test_delivery_creation_is_blocked_by_unpaid_balance_without_founder_credit(self):
        self.job.sales_order.approved_credit = False
        self.job.sales_order.save(update_fields=["approved_credit"])
        with self.assertRaises(ValidationError) as raised:
            create_delivery_job(
                job_card_id=self.job.pk, delivery_address="Customer address",
                contact_name="Customer", contact_phone="9000000000",
                installation_required=False, actor=self.manager,
            )
        self.assertIn("Final payment must be received", str(raised.exception))
        self.assertEqual(DeliveryJob.objects.filter(job_card=self.job).count(), 0)

    def test_delivery_creation_is_blocked_until_qc_and_packing_pass(self):
        with self.assertRaises(ValidationError):
            create_delivery_job(job_card_id=self.job.pk,delivery_address="Customer address",
                contact_name="Customer",contact_phone="9000000000",installation_required=True,actor=self.manager)
        self.clear_qc_and_packing()
        delivery = create_delivery_job(job_card_id=self.job.pk,delivery_address="Customer address",
            contact_name="Customer",contact_phone="9000000000",installation_required=True,actor=self.manager)
        self.assertEqual(delivery.status,DeliveryJob.Status.READY)
        self.assertEqual(delivery.events.count(),1)

    def test_delivery_schedule_dispatch_delivery_and_installation_lifecycle(self):
        self.clear_qc_and_packing()
        delivery = create_delivery_job(job_card_id=self.job.pk,delivery_address="Customer address",
            contact_name="Customer",contact_phone="9000000000",installation_required=True,actor=self.manager)
        delivery = transition_delivery(delivery_id=delivery.pk,new_status=DeliveryJob.Status.SCHEDULED,
            actor=self.manager,scheduled_at=timezone.now()+timezone.timedelta(days=1),
            assigned_staff_id=self.manager.pk,notes="Scheduled with customer.")
        self.assertEqual(delivery.status,DeliveryJob.Status.SCHEDULED)
        delivery = transition_delivery(delivery_id=delivery.pk,new_status=DeliveryJob.Status.OUT_FOR_DELIVERY,
            actor=self.manager,notes="Dispatched.")
        self.assertEqual(delivery.status,DeliveryJob.Status.OUT_FOR_DELIVERY)
        # Even with customer acceptance and evidence, installation cannot skip
        # the explicit Installation Pending state.
        with self.assertRaises(ValidationError):
            transition_delivery(delivery_id=delivery.pk,new_status=DeliveryJob.Status.INSTALLATION_COMPLETED,
                actor=self.manager,customer_confirmation="Installation accepted.",
                evidence_file_id=self.evidence.pk)
        delivery.refresh_from_db()
        self.assertEqual(delivery.status,DeliveryJob.Status.OUT_FOR_DELIVERY)
        with self.assertRaises(ValidationError):
            transition_delivery(delivery_id=delivery.pk,new_status=DeliveryJob.Status.DELIVERED,
                actor=self.manager,customer_confirmation="",evidence_file_id=self.evidence.pk)
        with self.assertRaises(ValidationError):
            transition_delivery(delivery_id=delivery.pk,new_status=DeliveryJob.Status.DELIVERED,
                actor=self.manager,customer_confirmation="Received by customer.")
        delivery.refresh_from_db()
        delivery = transition_delivery(delivery_id=delivery.pk,new_status=DeliveryJob.Status.DELIVERED,
            actor=self.manager,customer_confirmation="Received by customer.",evidence_file_id=self.evidence.pk)
        self.assertIsNotNone(delivery.delivered_at)
        delivery = transition_delivery(delivery_id=delivery.pk,new_status=DeliveryJob.Status.INSTALLATION_PENDING,
            actor=self.manager,notes="Site installation pending.")
        with self.assertRaises(ValidationError):
            transition_delivery(delivery_id=delivery.pk,new_status=DeliveryJob.Status.INSTALLATION_COMPLETED,
                actor=self.manager,customer_confirmation="",evidence_file_id=self.evidence.pk)
        delivery = transition_delivery(delivery_id=delivery.pk,new_status=DeliveryJob.Status.INSTALLATION_COMPLETED,
            actor=self.manager,customer_confirmation="Installation accepted.",evidence_file_id=self.evidence.pk)
        self.assertEqual(delivery.status,DeliveryJob.Status.INSTALLATION_COMPLETED)
        self.assertIsNotNone(delivery.installation_completed_at)
        self.assertEqual(delivery.events.count(),6)
        with self.assertRaises(ValidationError):
            delivery.save()
        event = delivery.events.first()
        with self.assertRaises(ValidationError):
            delivery.events.filter(pk=event.pk).update(notes="rewritten")
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("UPDATE core_deliveryevent SET notes = %s WHERE id = %s", ["rewritten", event.pk.hex])

    def test_delivery_transition_cannot_skip_schedule_or_dispatch(self):
        self.clear_qc_and_packing()
        delivery = create_delivery_job(job_card_id=self.job.pk,delivery_address="Customer address",
            contact_name="Customer",contact_phone="9000000000",installation_required=False,actor=self.manager)
        with self.assertRaises(ValidationError):
            transition_delivery(delivery_id=delivery.pk,new_status=DeliveryJob.Status.DELIVERED,actor=self.manager)
        with self.assertRaises(ValidationError):
            transition_delivery(delivery_id=delivery.pk,new_status=DeliveryJob.Status.OUT_FOR_DELIVERY,actor=self.manager)

    def test_delivery_is_blocked_without_final_payment_or_approved_credit(self):
        self.job.sales_order.approved_credit = False
        self.job.sales_order.save(update_fields=["approved_credit"])
        self.clear_qc_and_packing()
        with self.assertRaises(ValidationError):
            create_delivery_job(job_card_id=self.job.pk,delivery_address="Customer address",
                contact_name="Customer",contact_phone="9000000000",installation_required=False,actor=self.manager)
        self.assertFalse(DeliveryJob.objects.filter(job_card=self.job).exists())

    def test_dispatch_rechecks_final_payment_or_approved_credit(self):
        self.clear_qc_and_packing()
        delivery = create_delivery_job(job_card_id=self.job.pk,delivery_address="Customer address",
            contact_name="Customer",contact_phone="9000000000",installation_required=False,actor=self.manager)
        transition_delivery(delivery_id=delivery.pk,new_status=DeliveryJob.Status.SCHEDULED,
            actor=self.manager,scheduled_at=timezone.now()+timezone.timedelta(days=1),
            assigned_staff_id=self.manager.pk)
        self.job.sales_order.approved_credit = False
        self.job.sales_order.save(update_fields=["approved_credit"])
        with self.assertRaises(ValidationError):
            transition_delivery(delivery_id=delivery.pk,new_status=DeliveryJob.Status.OUT_FOR_DELIVERY,
                actor=self.manager)
        delivery.refresh_from_db()
        self.assertEqual(delivery.status,DeliveryJob.Status.SCHEDULED)

    def test_authenticated_api_dispatch_rechecks_payment_or_approved_credit(self):
        self.clear_qc_and_packing()
        client = APIClient()
        client.force_authenticate(self.manager.user)
        created = client.post("/api/production/deliveries/", {
            "job_card": str(self.job.pk),
            "delivery_address": "Customer address",
            "contact_name": "Customer",
            "contact_phone": "9000000000",
            "installation_required": False,
        }, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        delivery_id = created.data["id"]

        scheduled = client.post(f"/api/production/deliveries/{delivery_id}/transition/", {
            "status": "scheduled",
            "scheduled_at": (timezone.now() + timezone.timedelta(days=1)).isoformat(),
            "assigned_staff": str(self.manager.pk),
        }, format="json")
        self.assertEqual(scheduled.status_code, 200, scheduled.data)

        self.job.sales_order.approved_credit = False
        self.job.sales_order.save(update_fields=["approved_credit"])
        denied = client.post(f"/api/production/deliveries/{delivery_id}/transition/", {
            "status": "out_for_delivery",
        }, format="json")
        self.assertEqual(denied.status_code, 400, denied.data)
        self.assertIn("Final payment must be received", str(denied.data))
        delivery = DeliveryJob.objects.get(pk=delivery_id)
        self.assertEqual(delivery.status, DeliveryJob.Status.SCHEDULED)
        self.assertEqual(delivery.events.count(), 2)
