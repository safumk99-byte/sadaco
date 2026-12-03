from datetime import datetime, time
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import (
    AuditEvent,
    Department,
    Customer,
    Division,
    Enquiry,
    FollowUp,
    StaffDivision,
    StaffProfile,
    Role, Permission, RolePermission, StaffRole,
)


class CRMActionAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.division = Division.objects.create(
            code="crm-actions", name="CRM Actions Division"
        )
        self.other_division = Division.objects.create(
            code="crm-other", name="CRM Other Division"
        )
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="crm-actions-user", password="test-password-123"
        )
        self.other_user = user_model.objects.create_user(
            username="crm-other-user", password="test-password-123"
        )
        self.staff = StaffProfile.objects.create(
            user=self.user, display_name="CRM Actions User"
        )
        self.other_staff = StaffProfile.objects.create(
            user=self.other_user, display_name="CRM Other User"
        )
        StaffDivision.objects.create(staff=self.staff, division=self.division)
        StaffDivision.objects.create(
            staff=self.other_staff, division=self.other_division
        )
        manager_role = Role.objects.create(code="crm-actions-manager", name="CRM Actions Manager")
        StaffRole.objects.create(staff=self.staff, role=manager_role, division=self.division)
        for code in [
            "crm.enquiry.view", "crm.enquiry.create", "crm.enquiry.update",
            "crm.enquiry.transition", "crm.enquiry.delete", "crm.followup.view", "crm.followup.create",
            "crm.followup.update", "crm.followup.delete", "crm.followup.complete",
            "crm.customer.view", "crm.customer.create", "crm.customer.update", "crm.customer.delete",
            "crm.communication.view", "crm.communication.create",
        ]:
            permission, _ = Permission.objects.get_or_create(
                code=code,
                defaults={"description": f"CRM API test grant: {code}"},
            )
            RolePermission.objects.create(role=manager_role, permission=permission)
        self.customer = Customer.objects.create(
            customer_code="CRM-ACTION-C1", display_name="CRM Action Customer"
        )
        self.enquiry = Enquiry.objects.create(
            enquiry_number="CRM-ACTION-E1",
            customer=self.customer,
            division=self.division,
            source=Enquiry.Source.PHONE,
            requested_product_service="Test service",
            created_by=self.staff,
        )
        self.follow_up = FollowUp.objects.create(
            enquiry=self.enquiry,
            due_at=timezone.now() + timezone.timedelta(days=1),
        )
        self.client.force_authenticate(self.user)

    def test_module_form_options_include_design_task_and_production_only_roles(self):
        user = get_user_model().objects.create_user(
            username="crm-options-operations-user", password="test-password-123"
        )
        staff = StaffProfile.objects.create(
            user=user, display_name="Operations Options User"
        )
        StaffDivision.objects.create(staff=staff, division=self.division)
        role = Role.objects.create(
            code="crm-options-operations-manager", name="Operations Options Manager"
        )
        StaffRole.objects.create(staff=staff, role=role, division=self.division)
        for code in (
            "design.manage", "task.manage", "production.jobcard.create",
            "production.stage.assign",
        ):
            permission, _ = Permission.objects.get_or_create(
                code=code, defaults={"description": f"Options test grant: {code}"}
            )
            RolePermission.objects.create(role=role, permission=permission)

        Department.objects.create(division=self.division, name="Operations Options Department")
        self.client.force_login(user)
        response = self.client.get("/api/crm-form-options/")

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            [row["id"] for row in response.json()["divisions"]],
            [str(self.division.pk)],
        )
        returned_staff_ids = {row["id"] for row in response.json()["staff"]}
        self.assertEqual(
            returned_staff_ids,
            {str(self.staff.pk), str(staff.pk)},
        )
        self.assertNotIn(str(self.other_staff.pk), returned_staff_ids)
        self.assertEqual(
            [row["division_id"] for row in response.json()["departments"]],
            [str(self.division.pk)],
        )

    def test_customer_update_audit_captures_all_business_contact_fields(self):
        response = self.client.patch(
            f"/api/customers/{self.customer.pk}/",
            {
                "display_name": "Updated CRM Customer",
                "mobile": "98765 43210",
                "whatsapp_mobile": "91234 56780",
                "email": "customer@example.com",
                "address": "12 Market Road",
                "location": "Kochi",
                "customer_type": "business",
                "notes": "Prefers email contact",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        event = AuditEvent.objects.get(
            entity_type="Customer", entity_id=self.customer.pk, action="updated"
        )
        self.assertEqual(event.before_data["display_name"], "CRM Action Customer")
        self.assertEqual(event.before_data["mobile"], "")
        self.assertEqual(event.after_data["display_name"], "Updated CRM Customer")
        self.assertEqual(event.after_data["whatsapp_mobile"], "91234 56780")
        self.assertEqual(event.after_data["email"], "customer@example.com")
        self.assertEqual(event.after_data["address"], "12 Market Road")
        self.assertEqual(event.after_data["customer_type"], "business")
        self.assertEqual(event.after_data["notes"], "Prefers email contact")

    def test_inactive_customer_cannot_be_used_for_new_enquiry(self):
        self.customer.is_active = False
        self.customer.save(update_fields=["is_active", "updated_at"])
        response = self.client.post(
            "/api/enquiries/",
            {
                "enquiry_number": "CRM-INACTIVE-CUSTOMER-E1",
                "customer": str(self.customer.pk),
                "division": str(self.division.pk),
                "source": Enquiry.Source.PHONE,
                "requested_product_service": "New enquiry against inactive customer",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("customer", response.data)
        self.assertFalse(
            Enquiry.objects.filter(enquiry_number="CRM-INACTIVE-CUSTOMER-E1").exists()
        )

    def test_customer_search_and_type_filters(self):
        second = Customer.objects.create(
            customer_code="CRM-SEARCH-C2",
            display_name="Northside Acrylic Client",
            mobile="98765 43210",
            customer_type="business",
            location="Kochi",
        )
        Enquiry.objects.create(
            enquiry_number="CRM-SEARCH-E2",
            customer=second,
            division=self.division,
            source=Enquiry.Source.PHONE,
            requested_product_service="Acrylic signage",
            created_by=self.staff,
        )
        response = self.client.get("/api/customers/", {"search": "9876543210"})
        self.assertEqual(response.status_code, 200)
        records = response.data["results"] if isinstance(response.data, dict) else response.data
        self.assertEqual([item["id"] for item in records], [str(second.pk)])

        by_name = self.client.get("/api/customers/", {"search": "Northside"})
        self.assertEqual(by_name.status_code, 200)
        records = by_name.data["results"] if isinstance(by_name.data, dict) else by_name.data
        self.assertEqual([item["id"] for item in records], [str(second.pk)])

        by_type = self.client.get("/api/customers/", {"customer_type": "BUSINESS"})
        self.assertEqual(by_type.status_code, 200)
        records = by_type.data["results"] if isinstance(by_type.data, dict) else by_type.data
        self.assertEqual([item["id"] for item in records], [str(second.pk)])

    def test_customer_delete_deactivates_and_audits_instead_of_removing(self):
        response = self.client.delete(f"/api/customers/{self.customer.pk}/")
        self.assertEqual(response.status_code, 204)
        self.customer.refresh_from_db()
        self.assertFalse(self.customer.is_active)
        event = AuditEvent.objects.get(
            entity_type="Customer", entity_id=self.customer.pk, action="deactivated"
        )
        self.assertEqual(event.actor, self.staff)
        self.assertEqual(event.before_data, {"is_active": True})
        self.assertEqual(event.after_data["is_active"], False)

    def test_customer_list_can_filter_active_and_inactive_records(self):
        self.customer.is_active = False
        self.customer.save(update_fields=["is_active", "updated_at"])

        inactive = self.client.get("/api/customers/?is_active=false")
        self.assertEqual(inactive.status_code, 200)
        inactive_records = inactive.data["results"] if isinstance(inactive.data, dict) else inactive.data
        self.assertEqual([str(item["id"]) for item in inactive_records], [str(self.customer.pk)])

        active = self.client.get("/api/customers/?is_active=true")
        self.assertEqual(active.status_code, 200)
        active_records = active.data["results"] if isinstance(active.data, dict) else active.data
        self.assertFalse(any(str(item["id"]) == str(self.customer.pk) for item in active_records))

        invalid = self.client.get("/api/customers/?is_active=maybe")
        self.assertEqual(invalid.status_code, 400)

    def test_followup_delete_cancels_and_audits_instead_of_removing(self):
        response = self.client.delete(f"/api/follow-ups/{self.follow_up.pk}/")
        self.assertEqual(response.status_code, 204)
        self.follow_up.refresh_from_db()
        self.assertEqual(self.follow_up.status, FollowUp.Status.CANCELLED)
        self.assertTrue(FollowUp.objects.filter(pk=self.follow_up.pk).exists())
        event = AuditEvent.objects.get(
            entity_type="FollowUp", entity_id=self.follow_up.pk, action="cancelled"
        )
        self.assertEqual(event.actor, self.staff)
        self.assertEqual(event.before_data["status"], FollowUp.Status.OPEN)
        self.assertEqual(event.after_data["status"], FollowUp.Status.CANCELLED)

    def test_completed_followup_cannot_be_cancelled(self):
        self.follow_up.status = FollowUp.Status.COMPLETED
        self.follow_up.completed_at = timezone.now()
        self.follow_up.save(update_fields=["status", "completed_at", "updated_at"])
        response = self.client.delete(f"/api/follow-ups/{self.follow_up.pk}/")
        self.assertEqual(response.status_code, 400)
        self.follow_up.refresh_from_db()
        self.assertEqual(self.follow_up.status, FollowUp.Status.COMPLETED)

    def test_enquiry_with_followups_cannot_be_deleted(self):
        response = self.client.delete(f"/api/enquiries/{self.enquiry.pk}/")
        self.assertEqual(response.status_code, 400)
        self.assertTrue(Enquiry.objects.filter(pk=self.enquiry.pk).exists())
        self.assertFalse(
            AuditEvent.objects.filter(entity_type="Enquiry", entity_id=self.enquiry.pk, action="deleted").exists()
        )

    def test_unlinked_enquiry_delete_is_audited(self):
        deletable = Enquiry.objects.create(
            enquiry_number="CRM-DELETE-E1",
            customer=self.customer,
            division=self.division,
            source=Enquiry.Source.PHONE,
            requested_product_service="Unlinked enquiry",
            created_by=self.staff,
        )
        response = self.client.delete(f"/api/enquiries/{deletable.pk}/")
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Enquiry.objects.filter(pk=deletable.pk).exists())
        event = AuditEvent.objects.get(
            entity_type="Enquiry", entity_id=deletable.pk, action="deleted"
        )
        self.assertEqual(event.actor, self.staff)
        self.assertEqual(event.before_data["enquiry_number"], "CRM-DELETE-E1")

    def test_enquiry_create_and_update_are_audited(self):
        created = self.client.post(
            "/api/enquiries/",
            {
                "enquiry_number": "CRM-AUDIT-E1",
                "customer": str(self.customer.pk),
                "division": str(self.division.pk),
                "source": "whatsapp",
                "requested_product_service": "Initial requirement",
                "notes": "Initial note",
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        enquiry_id = created.data["id"]
        create_event = AuditEvent.objects.get(entity_type="Enquiry", entity_id=enquiry_id)
        self.assertEqual(create_event.action, "created")
        self.assertEqual(create_event.actor, self.staff)
        self.assertEqual(create_event.after_data["requested_product_service"], "Initial requirement")

        updated = self.client.patch(
            f"/api/enquiries/{enquiry_id}/",
            {"notes": "Updated note", "requested_product_service": "Updated requirement"},
            format="json",
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        update_event = AuditEvent.objects.get(
            entity_type="Enquiry", entity_id=enquiry_id, action="updated"
        )
        self.assertEqual(update_event.actor, self.staff)
        self.assertEqual(update_event.before_data["notes"], "Initial note")
        self.assertEqual(update_event.after_data["notes"], "Updated note")
        self.assertEqual(update_event.after_data["requested_product_service"], "Updated requirement")

    def test_followup_create_and_update_are_audited(self):
        due_at = (timezone.now() + timezone.timedelta(days=3)).isoformat()
        created = self.client.post(
            "/api/follow-ups/",
            {
                "enquiry": str(self.enquiry.pk),
                "due_at": due_at,
                "note": "Initial follow-up",
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        follow_up_id = created.data["id"]
        create_event = AuditEvent.objects.get(entity_type="FollowUp", entity_id=follow_up_id)
        self.assertEqual(create_event.action, "created")
        self.assertEqual(create_event.actor, self.staff)
        self.assertEqual(create_event.after_data["note"], "Initial follow-up")

        updated = self.client.patch(
            f"/api/follow-ups/{follow_up_id}/",
            {"note": "Updated follow-up note"},
            format="json",
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        update_event = AuditEvent.objects.get(
            entity_type="FollowUp", entity_id=follow_up_id, action="updated"
        )
        self.assertEqual(update_event.actor, self.staff)
        self.assertEqual(update_event.before_data["note"], "Initial follow-up")
        self.assertEqual(update_event.after_data["note"], "Updated follow-up note")

    def test_transition_endpoint_updates_status_and_audits(self):
        response = self.client.post(
            f"/api/enquiries/{self.enquiry.pk}/transition/",
            {"status": Enquiry.Status.CONTACTED, "reason": "Called customer"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], Enquiry.Status.CONTACTED)
        event = AuditEvent.objects.get(entity_id=self.enquiry.pk)
        self.assertEqual(event.action, "status_changed")
        self.assertEqual(event.actor, self.staff)
        self.assertEqual(event.before_data, {"status": Enquiry.Status.NEW})
        self.assertEqual(event.after_data, {"status": Enquiry.Status.CONTACTED})
        self.assertEqual(event.reason, "Called customer")

    def test_transition_endpoint_rejects_invalid_transition(self):
        response = self.client.post(
            f"/api/enquiries/{self.enquiry.pk}/transition/",
            {"status": Enquiry.Status.CONFIRMED},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.enquiry.refresh_from_db()
        self.assertEqual(self.enquiry.status, Enquiry.Status.NEW)
        self.assertFalse(AuditEvent.objects.exists())

    def test_followup_complete_endpoint_updates_and_audits(self):
        response = self.client.post(
            f"/api/follow-ups/{self.follow_up.pk}/complete/",
            {"note": "Customer confirmed receipt of quotation"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], FollowUp.Status.COMPLETED)
        self.assertIsNotNone(response.data["completed_at"])
        self.follow_up.refresh_from_db()
        self.assertEqual(
            self.follow_up.note, "Customer confirmed receipt of quotation"
        )
        event = AuditEvent.objects.get(entity_id=self.follow_up.pk)
        self.assertEqual(event.action, "completed")
        self.assertEqual(event.actor, self.staff)

    def test_completed_followup_cannot_be_completed_again(self):
        first = self.client.post(
            f"/api/follow-ups/{self.follow_up.pk}/complete/",
            {"note": "First completion"},
            format="json",
        )
        second = self.client.post(
            f"/api/follow-ups/{self.follow_up.pk}/complete/",
            {"note": "Second completion"},
            format="json",
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 400)
        self.assertEqual(
            AuditEvent.objects.filter(entity_id=self.follow_up.pk).count(), 1
        )

    def test_staff_cannot_transition_enquiry_in_another_division(self):
        other_enquiry = Enquiry.objects.create(
            enquiry_number="CRM-ACTION-E2",
            customer=self.customer,
            division=self.other_division,
            source=Enquiry.Source.PHONE,
            requested_product_service="Restricted service",
            created_by=self.other_staff,
        )

        response = self.client.post(
            f"/api/enquiries/{other_enquiry.pk}/transition/",
            {"status": Enquiry.Status.CONTACTED},
            format="json",
        )

        self.assertEqual(response.status_code, 404)
        self.assertFalse(AuditEvent.objects.filter(entity_id=other_enquiry.pk).exists())

    def test_staff_cannot_complete_followup_in_another_division(self):
        other_enquiry = Enquiry.objects.create(
            enquiry_number="CRM-ACTION-E3",
            customer=self.customer,
            division=self.other_division,
            source=Enquiry.Source.PHONE,
            requested_product_service="Restricted service",
            created_by=self.other_staff,
        )
        other_follow_up = FollowUp.objects.create(
            enquiry=other_enquiry,
            due_at=timezone.now() + timezone.timedelta(days=1),
        )

        response = self.client.post(
            f"/api/follow-ups/{other_follow_up.pk}/complete/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 404)
        self.assertFalse(
            AuditEvent.objects.filter(entity_id=other_follow_up.pk).exists()
        )
    def test_enquiry_status_cannot_be_set_or_changed_directly(self):
        create_response = self.client.post(
            "/api/enquiries/",
            {
                "enquiry_number": "CRM-ACTION-E4",
                "customer": str(self.customer.pk),
                "division": str(self.division.pk),
                "source": "phone",
                "requested_product_service": "Direct status attempt",
                "status": "confirmed",
            },
            format="json",
        )
        self.assertEqual(create_response.status_code, 201)
        self.assertEqual(create_response.data["status"], Enquiry.Status.NEW)

        update_response = self.client.patch(
            f"/api/enquiries/{self.enquiry.pk}/",
            {"status": "lost"},
            format="json",
        )
        self.assertEqual(update_response.status_code, 200)
        self.enquiry.refresh_from_db()
        self.assertEqual(self.enquiry.status, Enquiry.Status.NEW)
        self.assertFalse(
            AuditEvent.objects.filter(entity_type="Enquiry", entity_id=self.enquiry.pk, action="status_changed").exists()
        )

    def test_followup_status_and_completion_time_are_read_only(self):
        create_response = self.client.post(
            "/api/follow-ups/",
            {
                "enquiry": str(self.enquiry.pk),
                "due_at": (timezone.now() + timezone.timedelta(days=2)).isoformat(),
                "status": "completed",
                "completed_at": timezone.now().isoformat(),
            },
            format="json",
        )
        self.assertEqual(create_response.status_code, 201)
        created = FollowUp.objects.get(pk=create_response.data["id"])
        self.assertEqual(created.status, FollowUp.Status.OPEN)
        self.assertIsNone(created.completed_at)

        update_response = self.client.patch(
            f"/api/follow-ups/{self.follow_up.pk}/",
            {"status": "completed", "completed_at": timezone.now().isoformat()},
            format="json",
        )
        self.assertEqual(update_response.status_code, 200)
        self.follow_up.refresh_from_db()
        self.assertEqual(self.follow_up.status, FollowUp.Status.OPEN)
        self.assertIsNone(self.follow_up.completed_at)
        self.assertFalse(
            AuditEvent.objects.filter(entity_type="FollowUp", entity_id=self.follow_up.pk, action="completed").exists()
        )



    def test_duplicate_customer_mobile_is_rejected_after_normalization(self):
        first = self.client.post(
            "/api/customers/",
            {"customer_code": "CRM-MOBILE-001", "display_name": "Mobile Customer One", "mobile": "98765 43210"},
            format="json",
        )
        self.assertEqual(first.status_code, 201, first.data)
        duplicate = self.client.post(
            "/api/customers/",
            {"customer_code": "CRM-MOBILE-002", "display_name": "Mobile Customer Two", "mobile": "9876543210"},
            format="json",
        )
        self.assertEqual(duplicate.status_code, 400)
        self.assertIn("mobile", duplicate.data)
        self.assertEqual(Customer.objects.filter(mobile_normalized="9876543210").count(), 1)

    def test_customer_communication_can_be_recorded_and_listed_by_customer(self):
        create = self.client.post(
            "/api/customer-communications/",
            {
                "customer": str(self.customer.pk),
                "division": str(self.division.pk),
                "enquiry": str(self.enquiry.pk),
                "channel": "whatsapp",
                "direction": "outbound",
                "summary": "Sent product dimensions and quotation update",
            },
            format="json",
        )
        self.assertEqual(create.status_code, 201, create.data)
        self.assertEqual(str(create.data["recorded_by"]), str(self.staff.pk))
        self.assertEqual(create.data["customer_name"], self.customer.display_name)
        event = AuditEvent.objects.get(entity_type="CustomerCommunication", entity_id=create.data["id"])
        self.assertEqual(event.actor, self.staff)
        self.assertEqual(event.action, "created")

        listing = self.client.get(
            "/api/customer-communications/",
            {"customer": str(self.customer.pk)},
        )
        self.assertEqual(listing.status_code, 200)
        records = listing.data["results"] if isinstance(listing.data, dict) else listing.data
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["summary"], "Sent product dimensions and quotation update")

        filtered = self.client.get(
            "/api/customer-communications/",
            {"channel": "whatsapp", "direction": "outbound", "date_from": timezone.localdate().isoformat()},
        )
        self.assertEqual(filtered.status_code, 200)
        filtered_records = filtered.data["results"] if isinstance(filtered.data, dict) else filtered.data
        self.assertEqual([item["id"] for item in filtered_records], [create.data["id"]])

        no_match = self.client.get("/api/customer-communications/", {"channel": "phone"})
        self.assertEqual(no_match.status_code, 200)
        no_match_records = no_match.data["results"] if isinstance(no_match.data, dict) else no_match.data
        self.assertEqual(no_match_records, [])

    def test_customer_communication_rejects_mismatched_enquiry(self):
        other_customer = Customer.objects.create(
            customer_code="CRM-COMM-OTHER", display_name="Other Communication Customer"
        )
        response = self.client.post(
            "/api/customer-communications/",
            {
                "customer": str(other_customer.pk),
                "division": str(self.division.pk),
                "enquiry": str(self.enquiry.pk),
                "channel": "phone",
                "summary": "Invalid cross-customer communication",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(AuditEvent.objects.filter(entity_type="CustomerCommunication").exists())

    def test_enquiry_search_and_filters_are_scoped_and_combinable(self):
        second = Enquiry.objects.create(
            enquiry_number="CRM-ACTION-E5",
            customer=self.customer,
            division=self.division,
            source=Enquiry.Source.WHATSAPP,
            requested_product_service="Custom acrylic signage",
            created_by=self.staff,
        )
        response = self.client.get(
            "/api/enquiries/",
            {"search": "acrylic", "source": "whatsapp", "status": "new"},
        )
        self.assertEqual(response.status_code, 200)
        records = response.data["results"] if isinstance(response.data, dict) else response.data
        self.assertEqual([item["id"] for item in records], [str(second.pk)])

    def test_followup_overdue_and_due_today_indicators_and_filters(self):
        local_today = timezone.localdate()
        due_today_at = timezone.make_aware(datetime.combine(local_today, time(23, 59)))
        overdue_at = due_today_at - timezone.timedelta(days=1)
        overdue = FollowUp.objects.create(
            enquiry=self.enquiry,
            due_at=overdue_at,
        )
        today = FollowUp.objects.create(
            enquiry=self.enquiry,
            due_at=due_today_at,
        )
        listing = self.client.get("/api/follow-ups/")
        self.assertEqual(listing.status_code, 200)
        records = listing.data["results"] if isinstance(listing.data, dict) else listing.data
        by_id = {item["id"]: item for item in records}
        self.assertTrue(by_id[str(overdue.pk)]["is_overdue"])
        self.assertFalse(by_id[str(overdue.pk)]["is_due_today"])
        self.assertFalse(by_id[str(today.pk)]["is_overdue"])
        self.assertTrue(by_id[str(today.pk)]["is_due_today"])

        overdue_listing = self.client.get("/api/follow-ups/", {"overdue": "true"})
        self.assertEqual(overdue_listing.status_code, 200)
        overdue_records = overdue_listing.data["results"] if isinstance(overdue_listing.data, dict) else overdue_listing.data
        self.assertEqual([item["id"] for item in overdue_records], [str(overdue.pk)])

        today_listing = self.client.get("/api/follow-ups/", {"due_today": "true"})
        self.assertEqual(today_listing.status_code, 200)
        today_records = today_listing.data["results"] if isinstance(today_listing.data, dict) else today_listing.data
        self.assertEqual([item["id"] for item in today_records], [str(today.pk)])

    def test_enquiry_status_transition_matrix_accepts_only_defined_paths(self):
        allowed = {
            Enquiry.Status.NEW: [Enquiry.Status.CONTACTED, Enquiry.Status.LOST],
            Enquiry.Status.CONTACTED: [
                Enquiry.Status.QUOTATION_SENT, Enquiry.Status.FOLLOW_UP,
                Enquiry.Status.CONFIRMED, Enquiry.Status.LOST,
            ],
            Enquiry.Status.QUOTATION_SENT: [
                Enquiry.Status.FOLLOW_UP, Enquiry.Status.CONFIRMED, Enquiry.Status.LOST,
            ],
            Enquiry.Status.FOLLOW_UP: [
                Enquiry.Status.CONTACTED, Enquiry.Status.QUOTATION_SENT,
                Enquiry.Status.CONFIRMED, Enquiry.Status.LOST,
            ],
        }
        for source_status, target_statuses in allowed.items():
            for index, target_status in enumerate(target_statuses):
                enquiry = Enquiry.objects.create(
                    enquiry_number=f"CRM-MATRIX-{source_status}-{index}",
                    customer=self.customer,
                    division=self.division,
                    source=Enquiry.Source.PHONE,
                    requested_product_service="Transition matrix verification",
                    created_by=self.staff,
                )
                Enquiry.objects.filter(pk=enquiry.pk).update(status=source_status)
                response = self.client.post(
                    f"/api/enquiries/{enquiry.pk}/transition/",
                    {"status": target_status, "reason": "Transition matrix test"},
                    format="json",
                )
                self.assertEqual(response.status_code, 200, response.data)
                enquiry.refresh_from_db()
                self.assertEqual(enquiry.status, target_status)
                self.assertTrue(
                    AuditEvent.objects.filter(
                        entity_type="Enquiry", entity_id=enquiry.pk,
                        action="status_changed",
                    ).exists()
                )

    def test_enquiry_terminal_and_unknown_status_transitions_are_rejected(self):
        for terminal_status in (Enquiry.Status.CONFIRMED, Enquiry.Status.LOST):
            enquiry = Enquiry.objects.create(
                enquiry_number=f"CRM-TERMINAL-{terminal_status}",
                customer=self.customer,
                division=self.division,
                source=Enquiry.Source.PHONE,
                requested_product_service="Terminal status verification",
                created_by=self.staff,
            )
            Enquiry.objects.filter(pk=enquiry.pk).update(status=terminal_status)
            response = self.client.post(
                f"/api/enquiries/{enquiry.pk}/transition/",
                {"status": Enquiry.Status.CONTACTED},
                format="json",
            )
            self.assertEqual(response.status_code, 400)
            enquiry.refresh_from_db()
            self.assertEqual(enquiry.status, terminal_status)
            self.assertFalse(
                AuditEvent.objects.filter(
                    entity_type="Enquiry", entity_id=enquiry.pk,
                    action="status_changed",
                ).exists()
            )

        unknown = self.client.post(
            f"/api/enquiries/{self.enquiry.pk}/transition/",
            {"status": "not_a_real_status"},
            format="json",
        )
        self.assertEqual(unknown.status_code, 400)
        self.enquiry.refresh_from_db()
        self.assertEqual(self.enquiry.status, Enquiry.Status.NEW)

    def test_customer_mobile_normalization_allows_unchanged_and_rejects_duplicate_updates(self):
        first = self.client.post(
            "/api/customers/",
            {
                "customer_code": "CRM-MOBILE-UPD-1",
                "display_name": "Mobile Update One",
                "mobile": "98765 43210",
            },
            format="json",
        )
        second = self.client.post(
            "/api/customers/",
            {
                "customer_code": "CRM-MOBILE-UPD-2",
                "display_name": "Mobile Update Two",
                "mobile": "91234 56780",
            },
            format="json",
        )
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(second.status_code, 201, second.data)

        # Customer lists are intentionally scoped to divisions where the
        # customer has an enquiry or order; create scoped records for both.
        Enquiry.objects.create(
            enquiry_number="CRM-MOBILE-UPD-E1",
            customer_id=first.data["id"],
            division=self.division,
            source=Enquiry.Source.PHONE,
            requested_product_service="Mobile update validation",
            created_by=self.staff,
        )
        Enquiry.objects.create(
            enquiry_number="CRM-MOBILE-UPD-E2",
            customer_id=second.data["id"],
            division=self.division,
            source=Enquiry.Source.PHONE,
            requested_product_service="Mobile update validation",
            created_by=self.staff,
        )

        unchanged = self.client.patch(
            f"/api/customers/{first.data['id']}/",
            {"display_name": "Mobile Update One Renamed"},
            format="json",
        )
        self.assertEqual(unchanged.status_code, 200, unchanged.data)

        duplicate = self.client.patch(
            f"/api/customers/{second.data['id']}/",
            {"mobile": "9876543210"},
            format="json",
        )
        self.assertEqual(duplicate.status_code, 400)
        self.assertIn("mobile", duplicate.data)
        first_customer = Customer.objects.get(pk=first.data["id"])
        second_customer = Customer.objects.get(pk=second.data["id"])
        self.assertEqual(first_customer.mobile_normalized, "9876543210")
        self.assertEqual(second_customer.mobile_normalized, "9123456780")


    def test_session_me_returns_only_active_role_permissions(self):
        # force_authenticate does not create a Django session; this endpoint
        # intentionally verifies the browser session authentication contract.
        self.client.force_login(self.user)
        response = self.client.get("/api/auth/me/")
        self.assertEqual(response.status_code, 200, response.content)
        payload = response.json()
        self.assertIn("crm.communication.create", payload["permissions"])
        self.assertIn("crm.enquiry.create", payload["permissions"])
        self.assertFalse(payload["is_founder"])

        StaffRole.objects.filter(staff=self.staff).update(
            valid_from=timezone.now() + timezone.timedelta(days=1)
        )
        expired = self.client.get("/api/auth/me/")
        self.assertEqual(expired.status_code, 200)
        self.assertEqual(expired.json()["permissions"], [])
        self.assertEqual(expired.json()["roles"], [])

    def test_crm_form_options_are_authenticated_and_scoped(self):
        anonymous = APIClient().get("/api/crm-form-options/")
        self.assertEqual(anonymous.status_code, 401)

        self.client.force_login(self.user)
        response = self.client.get("/api/crm-form-options/")
        self.assertEqual(response.status_code, 200, response.content)
        payload = response.json()
        self.assertEqual(
            [item["id"] for item in payload["divisions"]],
            [str(self.division.pk)],
        )
        self.assertIn(
            str(self.customer.pk),
            [item["id"] for item in payload["customers"]],
        )
        self.assertIn(
            str(self.enquiry.pk),
            [item["id"] for item in payload["enquiries"]],
        )
        self.assertIn(
            str(self.staff.pk),
            [item["id"] for item in payload["staff"]],
        )
        self.assertIn(
            {"value": Enquiry.Source.PHONE, "label": "Phone"},
            payload["sources"],
        )
    def test_audit_history_is_founder_only_and_returns_immutable_events(self):
        event = AuditEvent.objects.create(
            actor=self.staff, entity_type="Customer", entity_id=self.customer.pk,
            action="created", after_data={"display_name": self.customer.display_name},
        )
        denied = self.client.get("/api/audit-events/")
        self.assertEqual(denied.status_code, 403)
        founder_user = get_user_model().objects.create_user(
            username="crm-audit-founder", password="test-password-123"
        )
        founder = StaffProfile.objects.create(
            user=founder_user, display_name="Audit Founder"
        )
        founder_role = Role.objects.create(code="founder", name="Founder")
        StaffRole.objects.create(staff=founder, role=founder_role)
        self.client.force_authenticate(founder_user)
        response = self.client.get("/api/audit-events/")
        self.assertEqual(response.status_code, 200, response.content)
        rows = response.data if isinstance(response.data, list) else response.data.get("results", [])
        self.assertTrue(any(row["id"] == str(event.pk) for row in rows))
        self.assertEqual(
            next(row for row in rows if row["id"] == str(event.pk))["after_data"]["display_name"],
            self.customer.display_name,
        )
