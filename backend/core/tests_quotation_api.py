from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from .models import (
    AuditEvent, Customer, Division, Permission, Role, RolePermission,
    StaffDivision, StaffProfile, StaffRole, Quotation, QuotationItem,
)
from .site_visit_models import SiteVisit


class QuotationAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.division = Division.objects.create(code="quote-test", name="Quotation Test", manager_discount_limit_percentage=Decimal("10.00"))
        user_model = get_user_model()
        self.manager_user = user_model.objects.create_user(
            username="quotation-manager", password="test-password-123"
        )
        self.founder_user = user_model.objects.create_user(
            username="quotation-founder", password="test-password-123"
        )
        self.manager = StaffProfile.objects.create(
            user=self.manager_user, display_name="Quotation Manager"
        )
        self.founder = StaffProfile.objects.create(
            user=self.founder_user, display_name="Quotation Founder"
        )
        StaffDivision.objects.create(staff=self.manager, division=self.division)
        manager_role = Role.objects.create(code="quotation-test-manager", name="Quotation Manager")
        StaffRole.objects.create(staff=self.manager, role=manager_role, division=self.division)
        for code in ["quotation.view", "quotation.manage"]:
            permission, _ = Permission.objects.get_or_create(
                code=code, defaults={"description": f"Quotation API test: {code}"}
            )
            RolePermission.objects.get_or_create(role=manager_role, permission=permission)
        founder_role = Role.objects.create(code="founder", name="Founder")
        StaffRole.objects.create(staff=self.founder, role=founder_role)
        self.customer = Customer.objects.create(
            customer_code="QUOTE-C1", display_name="Quotation Customer"
        )
        self.client.force_authenticate(self.manager_user)

    def create_payload(self, number="QT-API-001"):
        return {
            "quotation_number": number,
            "customer": str(self.customer.pk),
            "division": str(self.division.pk),
            "subtotal": "1000.00",
            "discount_amount": "50.00",
            "tax_rate": "5.0000",
            "tax_amount": "47.50",
            "total_amount": "997.50",
            "currency": "INR",
            "items": [{
                "line_number": 1,
                "description": "Custom sign board",
                "dimensions": {"width_mm": 1000, "height_mm": 500},
                "quantity": "1.000",
                "unit": "piece",
                "material_cost": "400.00",
                "labour_cost": "150.00",
                "machine_cost": "100.00",
                "finishing_cost": "50.00",
                "packing_cost": "25.00",
                "delivery_installation_cost": "75.00",
                "unit_price": "1000.00",
                "line_total": "1000.00",
            }],
        }

    def test_manager_can_create_and_retrieve_scoped_quotation_with_items(self):
        response = self.client.post("/api/quotations/", self.create_payload(), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["status"], Quotation.Status.DRAFT)
        self.assertEqual(len(response.data["items"]), 1)
        self.assertEqual(response.data["items"][0]["line_total"], "1000.00")
        self.assertEqual(response.data["prepared_by"], self.manager.pk)
        self.assertTrue(AuditEvent.objects.filter(
            entity_type="Quotation", action="created",
            entity_id=response.data["id"],
        ).exists())

        detail = self.client.get(f"/api/quotations/{response.data['id']}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["quotation_number"], "QT-API-001")

    def test_quotation_status_requires_transition_endpoint_and_manager_can_send_within_discount_limit(self):
        create = self.client.post("/api/quotations/", self.create_payload(), format="json")
        self.assertEqual(create.status_code, 201, create.data)
        quotation_id = create.data["id"]

        direct = self.client.patch(
            f"/api/quotations/{quotation_id}/",
            {"status": "sent"},
            format="json",
        )
        self.assertEqual(direct.status_code, 200)
        self.assertEqual(direct.data["status"], Quotation.Status.DRAFT)

        pending = self.client.post(
            f"/api/quotations/{quotation_id}/transition/",
            {"status": Quotation.Status.PENDING},
            format="json",
        )
        self.assertEqual(pending.status_code, 200, pending.data)
        self.assertEqual(pending.data["status"], Quotation.Status.PENDING)

        sent = self.client.post(
            f"/api/quotations/{quotation_id}/transition/",
            {"status": Quotation.Status.SENT, "reason": "Within configured manager discount limit."},
            format="json",
        )
        self.assertEqual(sent.status_code, 200, sent.data)
        self.assertEqual(sent.data["status"], Quotation.Status.SENT)
        self.assertEqual(sent.data["approved_by"], self.manager.pk)
        self.assertIsNotNone(sent.data["approved_at"])
        self.assertTrue(AuditEvent.objects.filter(
            entity_type="Quotation", action="status_changed",
            entity_id=quotation_id,
        ).exists())

    def test_quotation_pdf_download_contains_valid_pdf_and_attachment_headers(self):
        self.division.legal_name = "SADACO Creatives"
        self.division.address = "Business address configured by administrator"
        self.division.phone = "Configured phone"
        self.division.email = "office@example.test"
        self.division.gst_number = "GST-CONFIGURED"
        self.division.save()

        create = self.client.post(
            "/api/quotations/", self.create_payload("QT-PDF-001"), format="json"
        )
        self.assertEqual(create.status_code, 201, create.data)
        response = self.client.get(f"/api/quotations/{create.data['id']}/pdf/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertIn('attachment; filename="quotation-QT-PDF-001.pdf"', response["Content-Disposition"])
        self.assertTrue(response.content.startswith(b"%PDF-"))

    def test_manager_can_send_ordinary_pending_quotation(self):
        create = self.client.post("/api/quotations/", self.create_payload(), format="json")
        self.assertEqual(create.status_code, 201, create.data)
        quotation_id = create.data["id"]
        pending = self.client.post(
            f"/api/quotations/{quotation_id}/transition/",
            {"status": Quotation.Status.PENDING},
            format="json",
        )
        self.assertEqual(pending.status_code, 200)
        sent = self.client.post(
            f"/api/quotations/{quotation_id}/transition/",
            {"status": Quotation.Status.SENT},
            format="json",
        )
        self.assertEqual(sent.status_code, 200, sent.data)
        self.assertEqual(sent.data["status"], Quotation.Status.SENT)

    def test_discount_above_manager_limit_requires_reason_and_founder_approval(self):
        payload = self.create_payload("QT-SPECIAL-001")
        payload["discount_amount"] = "200.00"
        create = self.client.post("/api/quotations/", payload, format="json")
        self.assertEqual(create.status_code, 201, create.data)
        self.assertTrue(create.data["requires_special_discount_approval"])
        quotation_id = create.data["id"]

        missing_reason = self.client.post(
            f"/api/quotations/{quotation_id}/transition/",
            {"status": Quotation.Status.PENDING},
            format="json",
        )
        self.assertEqual(missing_reason.status_code, 400, missing_reason.data)

        pending = self.client.post(
            f"/api/quotations/{quotation_id}/transition/",
            {"status": Quotation.Status.PENDING, "reason": "Customer requested an exceptional discount."},
            format="json",
        )
        self.assertEqual(pending.status_code, 200, pending.data)
        self.assertTrue(pending.data["requires_special_discount_approval"])

        manager_send = self.client.post(
            f"/api/quotations/{quotation_id}/transition/",
            {"status": Quotation.Status.SENT},
            format="json",
        )
        self.assertEqual(manager_send.status_code, 403, manager_send.data)

        self.client.force_authenticate(self.founder_user)
        sent = self.client.post(
            f"/api/quotations/{quotation_id}/transition/",
            {"status": Quotation.Status.SENT, "reason": "Founder approved special discount."},
            format="json",
        )
        self.assertEqual(sent.status_code, 200, sent.data)
        self.assertEqual(sent.data["approved_by"], self.founder.pk)
        self.assertTrue(AuditEvent.objects.filter(
            entity_type="Quotation", action="status_changed", entity_id=quotation_id,
            reason="Founder approved special discount.",
        ).exists())

    def test_manager_cannot_access_other_division_quotation(self):
        other_division = Division.objects.create(
            code="quote-other", name="Other Quotation Division"
        )
        other_user = get_user_model().objects.create_user(
            username="quotation-other-staff", password="test-password-123"
        )
        other_staff = StaffProfile.objects.create(
            user=other_user, display_name="Other Division Staff"
        )
        StaffDivision.objects.create(staff=other_staff, division=other_division)
        other_quote = Quotation.objects.create(
            quotation_number="QT-OTHER-001",
            customer=self.customer,
            division=other_division,
            prepared_by=other_staff,
            subtotal=Decimal("0"),
            total_amount=Decimal("0"),
        )
        response = self.client.get(f"/api/quotations/{other_quote.pk}/")
        self.assertEqual(response.status_code, 404)

    def test_quotation_item_create_update_delete_are_audited(self):
        create = self.client.post(
            "/api/quotations/", self.create_payload("QT-ITEM-AUDIT-001"), format="json"
        )
        self.assertEqual(create.status_code, 201, create.data)
        item_id = create.data["items"][0]["id"]

        created_event = AuditEvent.objects.filter(
            entity_type="QuotationItem", entity_id=item_id, action="created"
        ).latest("occurred_at")
        self.assertEqual(created_event.after_data["description"], "Custom sign board")
        self.assertEqual(created_event.after_data["quotation_id"], str(create.data["id"]))

        updated = self.client.patch(
            f"/api/quotation-items/{item_id}/",
            {"description": "Updated sign board", "quantity": "2.000"},
            format="json",
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        update_event = AuditEvent.objects.filter(
            entity_type="QuotationItem", entity_id=item_id, action="updated"
        ).latest("occurred_at")
        self.assertEqual(update_event.before_data["description"], "Custom sign board")
        self.assertEqual(update_event.after_data["description"], "Updated sign board")
        self.assertEqual(update_event.before_data["quantity"], "1.000")
        self.assertEqual(update_event.after_data["quantity"], "2.000")

        deleted = self.client.delete(f"/api/quotation-items/{item_id}/")
        self.assertEqual(deleted.status_code, 204)
        self.assertFalse(QuotationItem.objects.filter(pk=item_id).exists())
        delete_event = AuditEvent.objects.filter(
            entity_type="QuotationItem", entity_id=item_id, action="deleted"
        ).latest("occurred_at")
        self.assertEqual(delete_event.before_data["description"], "Updated sign board")
        self.assertEqual(delete_event.before_data["quantity"], "2.000")

    def test_quotation_item_changes_are_blocked_after_submission(self):
        create = self.client.post(
            "/api/quotations/", self.create_payload("QT-ITEM-LOCK-001"), format="json"
        )
        self.assertEqual(create.status_code, 201, create.data)
        quotation_id = create.data["id"]
        item_id = create.data["items"][0]["id"]
        pending = self.client.post(
            f"/api/quotations/{quotation_id}/transition/",
            {"status": Quotation.Status.PENDING},
            format="json",
        )
        self.assertEqual(pending.status_code, 200, pending.data)
        update = self.client.patch(
            f"/api/quotation-items/{item_id}/",
            {"description": "Should not change"},
            format="json",
        )
        self.assertEqual(update.status_code, 400, update.data)
        self.assertIn("Items can only be changed while the quotation is Draft.", str(update.data))
        self.assertEqual(QuotationItem.objects.get(pk=item_id).description, "Custom sign board")

    def test_nested_quotation_item_replacement_is_fully_audited(self):
        create = self.client.post(
            "/api/quotations/", self.create_payload("QT-NESTED-ITEM-AUDIT-001"), format="json"
        )
        self.assertEqual(create.status_code, 201, create.data)
        quotation_id = create.data["id"]
        old_item_id = create.data["items"][0]["id"]

        replacement = self.create_payload("QT-NESTED-ITEM-AUDIT-001")["items"]
        replacement[0]["description"] = "Revised sign board"
        replacement[0]["quantity"] = "2.000"
        updated = self.client.patch(
            f"/api/quotations/{quotation_id}/",
            {"items": replacement},
            format="json",
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(len(updated.data["items"]), 1)
        new_item_id = updated.data["items"][0]["id"]
        self.assertNotEqual(new_item_id, old_item_id)

        deleted_event = AuditEvent.objects.get(
            entity_type="QuotationItem", entity_id=old_item_id, action="deleted"
        )
        self.assertEqual(deleted_event.before_data["description"], "Custom sign board")
        created_event = AuditEvent.objects.get(
            entity_type="QuotationItem", entity_id=new_item_id, action="created"
        )
        self.assertEqual(created_event.after_data["description"], "Revised sign board")
        self.assertEqual(created_event.after_data["quantity"], "2.000")

    def _approved_site_visit(self, *, customer=None, division=None, status=SiteVisit.Status.APPROVED):
        from django.utils import timezone
        now = timezone.now()
        return SiteVisit.objects.create(
            division=division or self.division,
            customer=customer or self.customer,
            visit_reference=f"SV-QUOTE-{(customer or self.customer).pk}-{status}",
            scheduled_at=now,
            visited_at=now,
            site_address="Customer site",
            measurements={"wall A": {"width": "3000", "height": "2400", "unit": "mm"}},
            visit_report="Approved site survey",
            status=status,
            created_by=self.manager,
            approved_by=self.manager if status == SiteVisit.Status.APPROVED else None,
            approved_at=now if status == SiteVisit.Status.APPROVED else None,
            decided_by=self.manager if status in {SiteVisit.Status.APPROVED, SiteVisit.Status.REJECTED} else None,
            decided_at=now if status in {SiteVisit.Status.APPROVED, SiteVisit.Status.REJECTED} else None,
        )

    def test_quotation_can_only_link_matching_manager_approved_site_visit(self):
        visit = self._approved_site_visit()
        payload = self.create_payload("QT-SITE-APPROVED")
        payload["site_visit"] = str(visit.pk)
        response = self.client.post("/api/quotations/", payload, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(str(response.data["site_visit"]), str(visit.pk))
        self.assertEqual(Quotation.objects.get(pk=response.data["id"]).site_visit_id, visit.pk)

    def test_quotation_rejects_unapproved_or_mismatched_site_visit(self):
        pending = self._approved_site_visit(status=SiteVisit.Status.PENDING_APPROVAL)
        payload = self.create_payload("QT-SITE-PENDING")
        payload["site_visit"] = str(pending.pk)
        response = self.client.post("/api/quotations/", payload, format="json")
        self.assertEqual(response.status_code, 400, response.data)

        other_customer = Customer.objects.create(
            customer_code="QUOTE-C2", display_name="Different Customer"
        )
        mismatched = self._approved_site_visit(customer=other_customer)
        payload = self.create_payload("QT-SITE-CUSTOMER-MISMATCH")
        payload["site_visit"] = str(mismatched.pk)
        response = self.client.post("/api/quotations/", payload, format="json")
        self.assertEqual(response.status_code, 400, response.data)
