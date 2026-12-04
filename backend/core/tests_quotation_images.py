import base64
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .models import Customer, Division, Permission, Quotation, QuotationItem, Role, StaffProfile, StaffRole
from .quotation_pdf import build_quotation_pdf


PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/XioAAAAASUVORK5CYII="
)


@override_settings(MEDIA_ROOT=tempfile.gettempdir())
class QuotationImageTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        User = get_user_model()
        user = User.objects.create_user(username="quotation-image-founder", password="test-password-123")
        self.founder = StaffProfile.objects.create(user=user, display_name="Image Founder")
        founder_role = Role.objects.create(code="founder", name="Founder")
        StaffRole.objects.create(staff=self.founder, role=founder_role)
        self.division = Division.objects.create(
            code="image-division", name="Image Division", legal_name="Image Division Ltd."
        )
        self.customer = Customer.objects.create(
            customer_code="IMAGE-CUSTOMER", display_name="Image Customer"
        )
        self.quotation = Quotation.objects.create(
            quotation_number="QT-IMAGE-001", customer=self.customer,
            division=self.division, prepared_by=self.founder,
        )
        self.item = QuotationItem.objects.create(
            quotation=self.quotation, line_number=1, description="Custom display board",
            dimensions={"width_mm": 1000, "height_mm": 500}, quantity="1.000",
            unit="piece", unit_price="1000.00", line_total="1000.00",
        )
        self.client.force_authenticate(user)

    def tearDown(self):
        for file in self.division.logo_file and [self.division.logo_file] or []:
            default_storage.delete(file.storage_key)
        if self.item.image_file_id:
            default_storage.delete(self.item.image_file.storage_key)

    def test_founder_uploads_company_logo_and_product_image_used_by_pdf(self):
        logo = self.client.post("/api/files/upload/", {
            "file": SimpleUploadedFile("company-logo.png", PNG_1PX, content_type="image/png"),
            "context_type": "division_logo", "context_id": str(self.division.pk),
        }, format="multipart")
        self.assertEqual(logo.status_code, 201, logo.data)
        self.division.refresh_from_db()
        self.assertIsNotNone(self.division.logo_file_id)

        product = self.client.post("/api/files/upload/", {
            "file": SimpleUploadedFile("product.png", PNG_1PX, content_type="image/png"),
            "context_type": "quotation_item_image", "context_id": str(self.item.pk),
        }, format="multipart")
        self.assertEqual(product.status_code, 201, product.data)
        self.item.refresh_from_db()
        self.assertIsNotNone(self.item.image_file_id)

        pdf = build_quotation_pdf(
            Quotation.objects.select_related("division__logo_file", "customer")
            .prefetch_related("items__image_file").get(pk=self.quotation.pk)
        )
        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertGreater(len(pdf), 1000)


class QuotationImageAccessTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        User = get_user_model()
        founder_user = User.objects.create_user(username="image-access-founder", password="test-password-123")
        self.founder = StaffProfile.objects.create(user=founder_user, display_name="Image Access Founder")
        founder_role = Role.objects.create(code="founder", name="Founder")
        StaffRole.objects.create(staff=self.founder, role=founder_role)
        self.division = Division.objects.create(code="image-access", name="Image Access")
        self.customer = Customer.objects.create(customer_code="IMAGE-ACCESS-C1", display_name="Image Access Customer")
        self.quotation = Quotation.objects.create(
            quotation_number="QT-IMAGE-ACCESS-001", customer=self.customer,
            division=self.division, prepared_by=self.founder,
        )
        self.item = QuotationItem.objects.create(
            quotation=self.quotation, line_number=1, description="Product with image",
            quantity="1.000", unit="piece", unit_price="100.00", line_total="100.00",
        )
        self.client.force_authenticate(founder_user)
        upload = self.client.post("/api/files/upload/", {
            "file": SimpleUploadedFile("shared-product.png", PNG_1PX, content_type="image/png"),
            "context_type": "quotation_item_image", "context_id": str(self.item.pk),
        }, format="multipart")
        self.assertEqual(upload.status_code, 201, upload.data)
        self.file_id = upload.data["id"]
        self.item.refresh_from_db()
        self.storage_key = self.item.image_file.storage_key

    def tearDown(self):
        if self.storage_key:
            default_storage.delete(self.storage_key)

    def test_scoped_quotation_viewer_can_download_image_uploaded_by_another_staff_member(self):
        User = get_user_model()
        viewer_user = User.objects.create_user(username="image-access-viewer", password="test-password-123")
        viewer = StaffProfile.objects.create(user=viewer_user, display_name="Quotation Viewer")
        role = Role.objects.create(code="image-access-viewer", name="Quotation Viewer")
        permission, _ = Permission.objects.get_or_create(code="quotation.view", defaults={"description": "View quotations"})
        role.permissions.add(permission)
        StaffRole.objects.create(staff=viewer, role=role, division=self.division)

        self.client.force_authenticate(viewer_user)
        response = self.client.get(f"/api/files/{self.file_id}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")

    def test_staff_without_quotation_scope_cannot_download_product_image(self):
        User = get_user_model()
        outsider_user = User.objects.create_user(username="image-access-outsider", password="test-password-123")
        StaffProfile.objects.create(user=outsider_user, display_name="Unscoped Staff")
        self.client.force_authenticate(outsider_user)
        response = self.client.get(f"/api/files/{self.file_id}/")
        self.assertEqual(response.status_code, 403)
