import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0057_job_cost_estimates"),
    ]

    operations = [
        migrations.CreateModel(
            name="JobCostClosure",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("notes", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("closed_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="closed_job_costs", to="core.staffprofile")),
                ("job_card", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="cost_closures", to="core.jobcard")),
            ],
            options={"ordering": ["-created_at"]},
        ),
    ]
