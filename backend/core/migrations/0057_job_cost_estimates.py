import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0056_job_labour_rates"),
    ]

    operations = [
        migrations.CreateModel(
            name="JobCostEstimate",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("cost_type", models.CharField(choices=[("material", "Material"), ("labour", "Labour"), ("machine", "Machine"), ("finishing", "Finishing"), ("packing", "Packing"), ("delivery", "Delivery"), ("installation", "Installation"), ("other", "Other")], max_length=20)),
                ("description", models.CharField(max_length=240)),
                ("amount", models.DecimalField(decimal_places=4, max_digits=16)),
                ("revision", models.PositiveIntegerField(default=1)),
                ("source_reference", models.CharField(blank=True, max_length=180)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="job_cost_estimates", to="core.staffprofile")),
                ("job_card", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="cost_estimates", to="core.jobcard")),
            ],
            options={"ordering": ["revision", "created_at"]},
        ),
        migrations.AddConstraint(
            model_name="jobcostestimate",
            constraint=models.CheckConstraint(condition=models.Q(("amount__gt", 0)), name="ck_job_cost_estimate_positive"),
        ),
    ]
