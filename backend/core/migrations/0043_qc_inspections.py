import uuid

import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0042_machine_history_immutability"),
    ]

    operations = [
        migrations.CreateModel(
            name="QCInspection",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("inspection_number", models.PositiveIntegerField()),
                ("status", models.CharField(choices=[("passed", "Passed"), ("failed", "Failed"), ("rework_required", "Rework Required")], max_length=20)),
                ("checklist_results", models.JSONField(default=dict)),
                ("defects", models.JSONField(blank=True, default=list)),
                ("inspected_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("remarks", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("division", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="qc_inspections", to="core.division")),
                ("evidence_file", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="qc_inspections", to="core.storedfile")),
                ("inspector", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="qc_inspections", to="core.staffprofile")),
                ("job_card", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="qc_inspections", to="core.jobcard")),
                ("reinspection_of", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="reinspections", to="core.qcinspection")),
            ],
            options={"ordering": ["-inspected_at", "-inspection_number"]},
        ),
        migrations.AddConstraint(
            model_name="qcinspection",
            constraint=models.UniqueConstraint(fields=("job_card", "inspection_number"), name="uq_qc_job_inspection_no"),
        ),
        migrations.AddConstraint(
            model_name="qcinspection",
            constraint=models.CheckConstraint(condition=models.Q(("inspection_number__gt", 0)), name="ck_qc_inspection_number_positive"),
        ),
        migrations.AddIndex(
            model_name="qcinspection",
            index=models.Index(fields=["division", "job_card", "status"], name="ix_qc_div_job_status"),
        ),
    ]
