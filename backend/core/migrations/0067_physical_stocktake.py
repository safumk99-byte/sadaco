import uuid

from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0066_jobcostestimate_wastage_category"),
    ]

    operations = [
        migrations.CreateModel(
            name="StocktakeRecord",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("counted_on", models.DateField(default=django.utils.timezone.localdate)),
                ("book_quantity", models.DecimalField(max_digits=14, decimal_places=3)),
                ("counted_quantity", models.DecimalField(max_digits=14, decimal_places=3)),
                ("reason", models.TextField()),
                ("status", models.CharField(max_length=12, choices=[("draft", "Draft"), ("approved", "Approved")], default="draft")),
                ("approved_by", models.ForeignKey(to="core.staffprofile", on_delete=django.db.models.deletion.PROTECT, null=True, blank=True, related_name="stocktakes_approved")),
                ("adjustment_movement", models.OneToOneField(to="core.stockmovement", on_delete=django.db.models.deletion.PROTECT, null=True, blank=True, related_name="stocktake_record")),
                ("counted_by", models.ForeignKey(to="core.staffprofile", on_delete=django.db.models.deletion.PROTECT, related_name="stocktakes_counted")),
                ("division", models.ForeignKey(to="core.division", on_delete=django.db.models.deletion.PROTECT, related_name="stocktakes")),
                ("material", models.ForeignKey(to="core.inventorymaterial", on_delete=django.db.models.deletion.PROTECT, related_name="stocktakes")),
            ],
            options={"ordering": ["-counted_on", "-created_at"]},
        ),
        migrations.AddIndex(
            model_name="stocktakerecord",
            index=models.Index(fields=["division", "status", "counted_on"], name="ix_stocktake_div_status"),
        ),
    ]
