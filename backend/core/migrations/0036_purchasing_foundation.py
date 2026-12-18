import uuid

from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0035_division_manager_purchase_limit"),
    ]

    operations = [
        migrations.CreateModel(
            name="Supplier",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("supplier_code", models.CharField(max_length=60)),
                ("name", models.CharField(max_length=180)),
                ("contact_person", models.CharField(blank=True, max_length=180)),
                ("phone", models.CharField(blank=True, max_length=40)),
                ("whatsapp", models.CharField(blank=True, max_length=40)),
                ("email", models.EmailField(blank=True, max_length=254)),
                ("address", models.TextField(blank=True)),
                ("gst_number", models.CharField(blank=True, max_length=30)),
                ("notes", models.TextField(blank=True)),
                ("is_active", models.BooleanField(default=True)),
                ("division", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="suppliers", to="core.division")),
            ],
            options={
                "ordering": ["division__name", "name"],
                "indexes": [models.Index(fields=["division", "name"], name="ix_supplier_div_name")],
                "constraints": [models.UniqueConstraint(fields=("division", "supplier_code"), name="uq_supplier_div_code")],
            },
        ),
        migrations.CreateModel(
            name="PurchaseRequest",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("request_number", models.CharField(max_length=60)),
                ("required_by", models.DateField(blank=True, null=True)),
                ("status", models.CharField(choices=[("draft", "Draft"), ("pending_approval", "Pending Approval"), ("approved", "Approved"), ("rejected", "Rejected"), ("converted", "Converted to Purchase Order"), ("cancelled", "Cancelled")], default="draft", max_length=24)),
                ("submitted_at", models.DateTimeField(blank=True, null=True)),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("rejection_reason", models.TextField(blank=True)),
                ("notes", models.TextField(blank=True)),
                ("approved_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="approved_purchase_requests", to="core.staffprofile")),
                ("division", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="purchase_requests", to="core.division")),
                ("requested_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="purchase_requests", to="core.staffprofile")),
                ("supplier", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="purchase_requests", to="core.supplier")),
            ],
            options={
                "ordering": ["-created_at"],
                "indexes": [models.Index(fields=["division", "status", "created_at"], name="ix_purchase_request_status")],
                "constraints": [models.UniqueConstraint(fields=("division", "request_number"), name="uq_purchase_request_div_number")],
            },
        ),
        migrations.CreateModel(
            name="PurchaseRequestLine",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("quantity", models.DecimalField(decimal_places=3, max_digits=14)),
                ("estimated_unit_rate", models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True)),
                ("notes", models.TextField(blank=True)),
                ("material", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="purchase_request_lines", to="core.inventorymaterial")),
                ("purchase_request", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="lines", to="core.purchaserequest")),
            ],
            options={
                "ordering": ["created_at"],
                "constraints": [
                    models.CheckConstraint(condition=models.Q(("quantity__gt", 0)), name="ck_purchase_request_qty_positive"),
                    models.CheckConstraint(condition=models.Q(("estimated_unit_rate__isnull", True), ("estimated_unit_rate__gte", 0), _connector="OR"), name="ck_purchase_request_rate_nonnegative"),
                ],
            },
        ),
        migrations.CreateModel(
            name="PurchaseOrder",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("purchase_order_number", models.CharField(max_length=60)),
                ("order_date", models.DateField(default=django.utils.timezone.localdate)),
                ("expected_date", models.DateField(blank=True, null=True)),
                ("status", models.CharField(choices=[("issued", "Issued"), ("partially_received", "Partially Received"), ("received", "Received"), ("cancelled", "Cancelled")], default="issued", max_length=24)),
                ("notes", models.TextField(blank=True)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="created_purchase_orders", to="core.staffprofile")),
                ("division", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="purchase_orders", to="core.division")),
                ("purchase_request", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="purchase_order", to="core.purchaserequest")),
                ("supplier", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="purchase_orders", to="core.supplier")),
            ],
            options={
                "ordering": ["-order_date", "-created_at"],
                "indexes": [models.Index(fields=["division", "status", "order_date"], name="ix_purchase_order_status")],
                "constraints": [models.UniqueConstraint(fields=("division", "purchase_order_number"), name="uq_purchase_order_div_number")],
            },
        ),
        migrations.CreateModel(
            name="PurchaseOrderLine",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("quantity", models.DecimalField(decimal_places=3, max_digits=14)),
                ("unit_rate", models.DecimalField(decimal_places=4, max_digits=14)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("material", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="purchase_order_lines", to="core.inventorymaterial")),
                ("purchase_order", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="lines", to="core.purchaseorder")),
                ("request_line", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="purchase_order_line", to="core.purchaserequestline")),
            ],
            options={
                "ordering": ["created_at"],
                "constraints": [
                    models.CheckConstraint(condition=models.Q(("quantity__gt", 0)), name="ck_purchase_order_qty_positive"),
                    models.CheckConstraint(condition=models.Q(("unit_rate__gte", 0)), name="ck_purchase_order_rate_nonnegative"),
                ],
            },
        ),
        migrations.CreateModel(
            name="SupplierInvoice",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("invoice_number", models.CharField(max_length=100)),
                ("invoice_date", models.DateField()),
                ("due_date", models.DateField(blank=True, null=True)),
                ("total_amount", models.DecimalField(decimal_places=2, max_digits=16)),
                ("variance_reason", models.TextField(blank=True)),
                ("reference", models.CharField(blank=True, max_length=180)),
                ("notes", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="created_supplier_invoices", to="core.staffprofile")),
                ("purchase_order", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="invoices", to="core.purchaseorder")),
                ("supplier", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="invoices", to="core.supplier")),
            ],
            options={
                "ordering": ["-invoice_date", "-created_at"],
                "indexes": [models.Index(fields=["supplier", "invoice_date"], name="ix_supplier_invoice_date")],
                "constraints": [
                    models.UniqueConstraint(fields=("supplier", "invoice_number"), name="uq_supplier_invoice_number"),
                    models.CheckConstraint(condition=models.Q(("total_amount__gte", 0)), name="ck_supplier_invoice_amount_nonnegative"),
                ],
            },
        ),
        migrations.CreateModel(
            name="GoodsReceiptNote",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("grn_number", models.CharField(max_length=60)),
                ("received_date", models.DateField(default=django.utils.timezone.localdate)),
                ("status", models.CharField(choices=[("draft", "Draft"), ("posted", "Posted")], default="draft", max_length=12)),
                ("posted_at", models.DateTimeField(blank=True, null=True)),
                ("notes", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("division", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="goods_receipt_notes", to="core.division")),
                ("posted_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="posted_goods_notes", to="core.staffprofile")),
                ("purchase_order", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="goods_receipts", to="core.purchaseorder")),
                ("received_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="received_goods_notes", to="core.staffprofile")),
                ("supplier_invoice", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="goods_receipts", to="core.supplierinvoice")),
            ],
            options={
                "ordering": ["-received_date", "-created_at"],
                "indexes": [models.Index(fields=["division", "status", "received_date"], name="ix_grn_div_status")],
                "constraints": [models.UniqueConstraint(fields=("division", "grn_number"), name="uq_grn_div_number")],
            },
        ),
        migrations.CreateModel(
            name="GoodsReceiptLine",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("received_quantity", models.DecimalField(decimal_places=3, max_digits=14)),
                ("accepted_quantity", models.DecimalField(decimal_places=3, max_digits=14)),
                ("rejected_quantity", models.DecimalField(decimal_places=3, default=0, max_digits=14)),
                ("discrepancy_reason", models.TextField(blank=True)),
                ("notes", models.TextField(blank=True)),
                ("goods_receipt", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="lines", to="core.goodsreceiptnote")),
                ("purchase_order_line", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="receipt_lines", to="core.purchaseorderline")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("goods_receipt", "purchase_order_line"), name="uq_grn_po_line"),
                    models.CheckConstraint(condition=models.Q(("received_quantity__gt", 0)), name="ck_grn_received_positive"),
                    models.CheckConstraint(condition=models.Q(("accepted_quantity__gte", 0), ("rejected_quantity__gte", 0)), name="ck_grn_accepted_rejected_nonnegative"),
                ],
            },
        ),
        migrations.CreateModel(
            name="SupplierPayment",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("payment_date", models.DateField(default=django.utils.timezone.localdate)),
                ("amount", models.DecimalField(decimal_places=2, max_digits=16)),
                ("method", models.CharField(choices=[("cash", "Cash"), ("bank", "Bank"), ("upi", "UPI"), ("other", "Other")], max_length=12)),
                ("reference", models.CharField(blank=True, max_length=180)),
                ("notes", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("recorded_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="recorded_supplier_payments", to="core.staffprofile")),
                ("supplier_invoice", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="payments", to="core.supplierinvoice")),
            ],
            options={
                "ordering": ["-payment_date", "-created_at"],
                "indexes": [models.Index(fields=["payment_date", "method"], name="ix_supplier_payment_date")],
                "constraints": [models.CheckConstraint(condition=models.Q(("amount__gt", 0)), name="ck_supplier_payment_positive")],
            },
        ),
        migrations.AddField(
            model_name="stockmovement",
            name="purchase_order_line",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="stock_movements", to="core.purchaseorderline"),
        ),
        migrations.AddField(
            model_name="stockmovement",
            name="supplier_invoice",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="stock_movements", to="core.supplierinvoice"),
        ),
        migrations.AddField(
            model_name="stockmovement",
            name="goods_receipt_note",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="stock_movements", to="core.goodsreceiptnote"),
        ),
    ]
