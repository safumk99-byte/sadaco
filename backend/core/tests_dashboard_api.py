from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import (
    Customer, Division, Enquiry, Quotation, Role, SalesOrder,
    StaffDivision, StaffProfile, StaffRole,
)


class FounderDashboardAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        User = get_user_model()
        self.founder_user = User.objects.create_user(
            username="dashboard-founder", password="test-password-123"
        )
        self.staff_user = User.objects.create_user(
            username="dashboard-staff", password="test-password-123"
        )
        self.founder = StaffProfile.objects.create(
            user=self.founder_user, display_name="Dashboard Founder"
        )
        self.staff = StaffProfile.objects.create(
            user=self.staff_user, display_name="Dashboard Staff"
        )
        self.division = Division.objects.create(
            code="dashboard-division", name="Dashboard Division"
        )
        StaffDivision.objects.create(staff=self.staff, division=self.division)
        founder_role = Role.objects.create(code="founder", name="Founder")
        StaffRole.objects.create(staff=self.founder, role=founder_role)
        self.customer = Customer.objects.create(
            customer_code="DASH-CUSTOMER", display_name="Dashboard Customer"
        )

    def test_founder_receives_date_filtered_phase_one_metrics(self):
        today = timezone.localdate()
        Enquiry.objects.create(
            enquiry_number="DASH-ENQ-001",
            customer=self.customer,
            division=self.division,
            enquiry_date=today,
            source=Enquiry.Source.PHONE,
            requested_product_service="Display sign",
            created_by=self.staff,
        )
        Quotation.objects.create(
            quotation_number="DASH-QT-001",
            customer=self.customer,
            division=self.division,
            status=Quotation.Status.PENDING,
            subtotal=Decimal("1000.00"),
            total_amount=Decimal("1000.00"),
            prepared_by=self.staff,
        )
        SalesOrder.objects.create(
            order_number="DASH-SO-001",
            customer=self.customer,
            division=self.division,
            created_by=self.staff,
            order_date=today,
            confirmed_at=timezone.now(),
            grand_total=Decimal("1250.00"),
            balance_due=Decimal("1250.00"),
        )
        self.client.force_authenticate(self.founder_user)
        response = self.client.get(
            "/api/founder-dashboard/",
            {"start_date": today.isoformat(), "end_date": today.isoformat()},
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["overview"]["enquiries"], 1)
        self.assertEqual(response.data["overview"]["quotations_created"], 1)
        self.assertEqual(response.data["overview"]["quotations_pending_approval"], 1)
        self.assertEqual(response.data["overview"]["orders_created"], 1)
        self.assertEqual(response.data["overview"]["orders_confirmed"], 1)
        self.assertEqual(response.data["overview"]["orders_completed"], 0)
        self.assertEqual(response.data["overview"]["orders_delivery_due"], 0)
        self.assertEqual(Decimal(response.data["overview"]["order_value"]), Decimal("1250.00"))
        self.assertEqual(Decimal(response.data["overview"]["sales_today"]), Decimal("1250.00"))
        self.assertEqual(Decimal(response.data["overview"]["sales_month"]), Decimal("1250.00"))
        self.assertEqual(Decimal(response.data["overview"]["sales_year"]), Decimal("1250.00"))
        self.assertEqual(len(response.data["divisions"]), 1)
        self.assertEqual(response.data["divisions"][0]["name"], self.division.name)

    def test_non_founder_cannot_access_founder_dashboard(self):
        self.client.force_authenticate(self.staff_user)
        response = self.client.get("/api/founder-dashboard/")
        self.assertEqual(response.status_code, 403)

    def test_invalid_date_range_is_rejected(self):
        self.client.force_authenticate(self.founder_user)
        response = self.client.get(
            "/api/founder-dashboard/",
            {"start_date": "2026-12-10", "end_date": "2026-12-01"},
        )
        self.assertEqual(response.status_code, 400)
