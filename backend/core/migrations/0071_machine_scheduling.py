import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0070_quotation_site_visit"),
    ]

    operations = [
        migrations.CreateModel(
            name="MachineAsset",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("asset_code", models.CharField(max_length=60)),
                ("name", models.CharField(max_length=160)),
                ("machine_type", models.CharField(choices=[("laser", "Laser"), ("cnc", "CNC"), ("other", "Other")], max_length=16)),
                ("status", models.CharField(choices=[("active", "Active"), ("maintenance", "Under maintenance"), ("out_of_service", "Out of service")], default="active", max_length=24)),
                ("location", models.CharField(blank=True, max_length=180)),
                ("notes", models.TextField(blank=True)),
                ("is_active", models.BooleanField(default=True)),
                ("division", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="machine_assets", to="core.division")),
            ],
            options={"ordering": ["division__name", "name"]},
        ),
        migrations.AddConstraint(
            model_name="machineasset",
            constraint=models.UniqueConstraint(fields=("division", "asset_code"), name="uq_machine_asset_div_code"),
        ),
        migrations.CreateModel(
            name="MachineSchedule",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("scheduled_start", models.DateTimeField()),
                ("scheduled_end", models.DateTimeField()),
                ("actual_start", models.DateTimeField(blank=True, null=True)),
                ("actual_end", models.DateTimeField(blank=True, null=True)),
                ("status", models.CharField(choices=[("scheduled", "Scheduled"), ("in_progress", "In progress"), ("on_hold", "On hold"), ("completed", "Completed"), ("cancelled", "Cancelled")], default="scheduled", max_length=20)),
                ("downtime_minutes", models.PositiveIntegerField(default=0)),
                ("downtime_reason", models.TextField(blank=True)),
                ("waste_quantity", models.DecimalField(blank=True, decimal_places=3, max_digits=14, null=True)),
                ("waste_unit", models.CharField(blank=True, max_length=30)),
                ("waste_reason", models.TextField(blank=True)),
                ("notes", models.TextField(blank=True)),
                ("approved_design_revision", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="machine_schedules", to="core.designrevision")),
                ("assigned_to", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="machine_schedules", to="core.staffprofile")),
                ("completion_evidence", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="machine_schedule_completions", to="core.storedfile")),
                ("cutting_file", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="machine_schedules", to="core.storedfile")),
                ("job_card", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="machine_schedules", to="core.jobcard")),
                ("machine", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="schedules", to="core.machineasset")),
                ("production_stage", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="machine_schedules", to="core.productionstage")),
            ],
            options={"ordering": ["scheduled_start", "machine__name"]},
        ),
        migrations.AddConstraint(
            model_name="machineschedule",
            constraint=models.CheckConstraint(condition=models.Q(("scheduled_end__gt", models.F("scheduled_start"))), name="ck_machine_sched_positive_window"),
        ),
        migrations.AddConstraint(
            model_name="machineschedule",
            constraint=models.CheckConstraint(condition=models.Q(("actual_end__isnull", True), models.Q(("actual_start__isnull", False), ("actual_end__gt", models.F("actual_start"))), _connector="OR"), name="ck_machine_sched_actual_window"),
        ),
        migrations.AddIndex(
            model_name="machineschedule",
            index=models.Index(fields=["machine", "status", "scheduled_start"], name="ix_machine_sched_asset"),
        ),
        migrations.AddIndex(
            model_name="machineschedule",
            index=models.Index(fields=["job_card", "status"], name="ix_machine_sched_job"),
        ),
    ]
