import django.db.models.deletion
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0073_machine_maintenance"),
    ]

    operations = [
        migrations.CreateModel(
            name="JobCostingTemplate",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("name", models.CharField(max_length=160)),
                ("product_type", models.CharField(blank=True, max_length=100)),
                ("description", models.TextField(blank=True)),
                ("template_lines", models.JSONField(blank=True, default=list)),
                ("is_active", models.BooleanField(default=True)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="created_job_costing_templates", to="core.staffprofile")),
                ("division", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="job_costing_templates", to="core.division")),
            ],
            options={
                "ordering": ["division__name", "name"],
                "constraints": [
                    models.UniqueConstraint(fields=("division", "name"), name="uq_job_cost_template_div_name"),
                ],
            },
        ),
    ]
