import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0031_division_manager_discount_limit"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="InventoryMaterial",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("material_code", models.CharField(max_length=60)),
                ("name", models.CharField(max_length=180)),
                ("category", models.CharField(max_length=100)),
                ("brand", models.CharField(blank=True, max_length=120)),
                ("thickness_specification", models.CharField(blank=True, max_length=180)),
                ("variant_colour", models.CharField(blank=True, max_length=120)),
                ("unit", models.CharField(max_length=30)),
                ("sheet_width_mm", models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True)),
                ("sheet_height_mm", models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True)),
                ("minimum_stock", models.DecimalField(blank=True, decimal_places=3, max_digits=14, null=True)),
                ("storage_location", models.CharField(blank=True, max_length=180)),
                ("is_active", models.BooleanField(default=True)),
                ("notes", models.TextField(blank=True)),
                ("division", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="inventory_materials", to="core.division")),
            ],
            options={
                "ordering": ["division__name", "name", "material_code"],
                "indexes": [
                    models.Index(fields=["division", "category", "is_active"], name="ix_inv_material_div_cat"),
                    models.Index(fields=["division", "name"], name="ix_inv_material_div_name"),
                ],
                "constraints": [
                    models.UniqueConstraint(fields=("division", "material_code"), name="uq_inventory_material_div_code"),
                    models.CheckConstraint(condition=models.Q(("minimum_stock__isnull", True), ("minimum_stock__gte", 0), _connector="OR"), name="ck_inventory_min_stock_nonnegative"),
                    models.CheckConstraint(condition=models.Q(("sheet_width_mm__isnull", True), ("sheet_width_mm__gt", 0), _connector="OR"), name="ck_inventory_sheet_width_positive"),
                    models.CheckConstraint(condition=models.Q(("sheet_height_mm__isnull", True), ("sheet_height_mm__gt", 0), _connector="OR"), name="ck_inventory_sheet_height_positive"),
                ],
            },
        ),
        migrations.CreateModel(
            name="OffcutRecord",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("offcut_code", models.CharField(max_length=60)),
                ("width_mm", models.DecimalField(decimal_places=3, max_digits=12)),
                ("height_mm", models.DecimalField(decimal_places=3, max_digits=12)),
                ("usable_area_sq_mm", models.DecimalField(decimal_places=3, max_digits=16)),
                ("quantity", models.DecimalField(decimal_places=3, default=1, max_digits=14)),
                ("unit_rate_snapshot", models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True)),
                ("storage_location", models.CharField(blank=True, max_length=180)),
                ("status", models.CharField(choices=[("available", "Available"), ("consumed", "Consumed"), ("scrapped", "Scrapped")], default="available", max_length=16)),
                ("notes", models.TextField(blank=True)),
                ("division", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="inventory_offcuts", to="core.division")),
                ("material", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="offcuts", to="core.inventorymaterial")),
                ("source_job_card", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="returned_offcuts", to="core.jobcard")),
            ],
            options={
                "ordering": ["-created_at"],
                "indexes": [models.Index(fields=["division", "status", "created_at"], name="ix_offcut_div_status")],
                "constraints": [
                    models.UniqueConstraint(fields=("division", "offcut_code"), name="uq_offcut_div_code"),
                    models.CheckConstraint(condition=models.Q(("width_mm__gt", 0), ("height_mm__gt", 0), ("usable_area_sq_mm__gt", 0), ("quantity__gt", 0)), name="ck_offcut_dimensions_positive"),
                    models.CheckConstraint(condition=models.Q(("usable_area_sq_mm__lte", models.F("width_mm") * models.F("height_mm"))), name="ck_offcut_area_within_bounds"),
                ],
            },
        ),
        migrations.CreateModel(
            name="MaterialRate",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("rate_type", models.CharField(choices=[("purchase", "Purchase"), ("retail", "Retail")], max_length=16)),
                ("rate", models.DecimalField(decimal_places=4, max_digits=14)),
                ("effective_from", models.DateField()),
                ("source_reference", models.CharField(blank=True, max_length=180)),
                ("notes", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="created_material_rates", to="core.staffprofile")),
                ("material", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="rate_history", to="core.inventorymaterial")),
            ],
            options={
                "ordering": ["-effective_from", "-created_at"],
                "indexes": [models.Index(fields=["material", "rate_type", "-effective_from"], name="ix_material_rate_lookup")],
                "constraints": [
                    models.UniqueConstraint(fields=("material", "rate_type", "effective_from"), name="uq_material_rate_effective"),
                    models.CheckConstraint(condition=models.Q(("rate__gte", 0)), name="ck_material_rate_nonnegative"),
                ],
            },
        ),
        migrations.CreateModel(
            name="StockMovement",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("movement_type", models.CharField(choices=[
                    ("opening", "Opening"), ("purchase_receipt", "Purchase Receipt"),
                    ("job_issue", "Job Issue"), ("return", "Return"),
                    ("offcut_return", "Reusable Offcut Return"), ("offcut_issue", "Offcut Issue"),
                    ("wastage", "Wastage"), ("adjustment_in", "Adjustment In"),
                    ("adjustment_out", "Adjustment Out"), ("closing_in", "Closing In"),
                    ("closing_out", "Closing Out"), ("reversal", "Reversal"),
                ], max_length=24)),
                ("direction", models.CharField(choices=[("in", "In"), ("out", "Out")], max_length=3)),
                ("quantity", models.DecimalField(decimal_places=3, max_digits=14)),
                ("unit_rate", models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True)),
                ("movement_date", models.DateField(default=django.utils.timezone.localdate)),
                ("reference", models.CharField(blank=True, max_length=180)),
                ("reason", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="created_stock_movements", to="core.staffprofile")),
                ("division", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="stock_movements", to="core.division")),
                ("employee", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="stock_movements", to="core.staffprofile")),
                ("job_card", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="stock_movements", to="core.jobcard")),
                ("material", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="stock_movements", to="core.inventorymaterial")),
                ("offcut", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="stock_movements", to="core.offcutrecord")),
                ("reversal_of", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="reversed_by", to="core.stockmovement")),
                ("sales_order", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="stock_movements", to="core.salesorder")),
            ],
            options={
                "ordering": ["-movement_date", "-created_at"],
                "indexes": [
                    models.Index(fields=["division", "material", "movement_date"], name="ix_stock_div_material_date"),
                    models.Index(fields=["job_card", "movement_date"], name="ix_stock_job_date"),
                    models.Index(fields=["movement_type", "movement_date"], name="ix_stock_type_date"),
                ],
                "constraints": [
                    models.CheckConstraint(condition=models.Q(("quantity__gt", 0)), name="ck_stock_movement_quantity_positive"),
                    models.CheckConstraint(condition=models.Q(("unit_rate__isnull", True), ("unit_rate__gte", 0), _connector="OR"), name="ck_stock_movement_rate_nonnegative"),
                ],
            },
        ),
    ]
