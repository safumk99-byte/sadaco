import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0072_finance_statement_reconciliation")]

    operations = [
        migrations.CreateModel(
            name="MachineMaintenanceRecord",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("maintenance_type", models.CharField(choices=[("preventive", "Preventive"), ("corrective", "Corrective")], max_length=16)),
                ("description", models.TextField()),
                ("status", models.CharField(choices=[("scheduled", "Scheduled"), ("in_progress", "In progress"), ("completed", "Completed"), ("cancelled", "Cancelled")], default="scheduled", max_length=16)),
                ("scheduled_at", models.DateTimeField()),
                ("started_at", models.DateTimeField(blank=True, null=True)),
                ("completed_at", models.DateTimeField(blank=True, null=True)),
                ("cost", models.DecimalField(decimal_places=2, default=0, max_digits=14)),
                ("downtime_minutes", models.PositiveIntegerField(default=0)),
                ("notes", models.TextField(blank=True)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="machine_maintenance_created", to="core.staffprofile")),
                ("evidence", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="machine_maintenance_evidence", to="core.storedfile")),
                ("machine", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="maintenance_records", to="core.machineasset")),
                ("performed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="machine_maintenance_performed", to="core.staffprofile")),
            ],
            options={"ordering": ["-scheduled_at"]},
        ),
        migrations.AddConstraint(
            model_name="machinemaintenancerecord",
            constraint=models.CheckConstraint(condition=models.Q(("cost__gte", 0)), name="ck_machine_maint_cost_nonnegative"),
        ),
        migrations.AddIndex(
            model_name="machinemaintenancerecord",
            index=models.Index(fields=["machine", "status", "scheduled_at"], name="ix_machine_maint_asset"),
        ),
    ]
