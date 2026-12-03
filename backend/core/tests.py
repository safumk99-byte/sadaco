        self.revision = DesignRevision.objects.create(
            design_record=design, revision_number=1, status="submitted", created_by=self.designer,
        )
        self.approval_url = f"/api/design-revisions/{self.revision.pk}/approval/"

    def test_customer_and_manager_approval_api_flow_locks_revision(self):
        from .models import AuditEvent
        self.client.force_authenticate(self.manager_user)
        customer_response = self.client.post(self.approval_url, {
            "reviewer_type": "customer",
            "decision": "approved",
            "comments": "Customer approved the final artwork",
        }, format="json")
        self.assertEqual(customer_response.status_code, 201)
        manager_response = self.client.post(self.approval_url, {
            "reviewer_type": "manager",
            "decision": "approved",
            "comments": "Confirmed for production",
        }, format="json")
        self.assertEqual(manager_response.status_code, 201)
        self.revision.refresh_from_db()
        self.assertEqual(self.revision.status, "approved")
        self.assertIsNotNone(self.revision.locked_at)
        detail = self.client.get(f"/api/design-revisions/{self.revision.pk}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(len(detail.data["approvals"]), 2)
        self.assertEqual(AuditEvent.objects.filter(entity_id=self.revision.pk).count(), 2)

    def test_pending_revision_cannot_receive_approval_before_submission(self):
        self.revision.status = "pending"
        self.revision.save(update_fields=["status", "updated_at"])
        self.client.force_authenticate(self.manager_user)
        response = self.client.post(self.approval_url, {
            "reviewer_type": "customer",
            "decision": "approved",
        }, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("submitted", str(response.data).lower())
        self.assertEqual(self.revision.approvals.count(), 0)

    def test_design_revision_api_is_read_only(self):
        self.client.force_authenticate(self.manager_user)
        response = self.client.patch(
            f"/api/design-revisions/{self.revision.pk}/",
            {"change_summary": "Attempted edit"},
            format="json",
        )
        self.assertEqual(response.status_code, 405)

    def test_staff_outside_division_cannot_read_or_approve_revision(self):
        other_division = Division.objects.create(code="approval-api-other", name="Other API Division")
        other_user = get_user_model().objects.create_user(username="approval-api-outsider", password="password123")
        other_staff = StaffProfile.objects.create(user=other_user, display_name="Outside Staff")
        StaffDivision.objects.create(staff=other_staff, division=other_division)
        self.client.force_authenticate(other_user)
        response = self.client.post(self.approval_url, {
            "reviewer_type": "customer", "decision": "approved",
        }, format="json")
        self.assertEqual(response.status_code, 404)

    def test_designer_cannot_record_customer_or_manager_approval(self):
        self.client.force_authenticate(self.designer_user)
        response = self.client.post(self.approval_url, {
            "reviewer_type": "customer", "decision": "approved",
        }, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.revision.approvals.count(), 0)


    def test_unassigned_same_division_staff_cannot_read_design_revision(self):
        outsider_user = get_user_model().objects.create_user(
            username="approval-api-same-division-outsider", password="password123"
        )
        outsider = StaffProfile.objects.create(
            user=outsider_user, display_name="Unassigned Same Division Staff"
        )
        StaffDivision.objects.create(staff=outsider, division=self.division)
        self.client.force_authenticate(outsider_user)
        response = self.client.get(f"/api/design-revisions/{self.revision.pk}/")
        self.assertEqual(response.status_code, 404)



class CRMRelationshipScopeTests(TestCase):
    def setUp(self):
        self.division = Division.objects.create(code="crm-scope", name="CRM Scope Division")
        self.other_division = Division.objects.create(code="crm-other", name="CRM Other Division")
        User = get_user_model()
        self.user = User.objects.create_user(username="crm-scope-staff", password="test-password-123")
        self.staff = StaffProfile.objects.create(user=self.user, display_name="CRM Scope Staff")
        StaffDivision.objects.create(staff=self.staff, division=self.division)
        self.other_user = User.objects.create_user(username="crm-outsider", password="test-password-123")
        self.outsider = StaffProfile.objects.create(user=self.other_user, display_name="CRM Outsider")
        StaffDivision.objects.create(staff=self.outsider, division=self.other_division)
        self.customer = Customer.objects.create(
            customer_code="CRM-SCOPE-CUSTOMER", display_name="CRM Scope Customer"
        )
        self.other_customer = Customer.objects.create(