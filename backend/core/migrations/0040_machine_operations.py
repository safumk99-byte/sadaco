import uuid

import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0039_purchasing_insert_guards"),
    ]

    operations = [
        migrations.CreateModel(
            name="MachineRate",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("machine_type", models.CharField(choices=[("laser_cutting", "Laser Cutting"), ("laser_engraving", "Laser Engraving"), ("cnc", "CNC"), ("other", "Other Machine")], max_length=24)),
                ("rate_code", models.CharField(max_length=80)),
                ("material_name", models.CharField(blank=True, max_length=160)),
                ("thickness_specification", models.CharField(blank=True, max_length=80)),
                ("unit", models.CharField(max_length=24)),
                ("rate", models.DecimalField(decimal_places=4, max_digits=14)),
                ("effective_from", models.DateField()),
                ("source_reference", models.CharField(blank=True, max_length=180)),
                ("notes", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="created_machine_rates", to="core.staffprofile")),
                ("division", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="machine_rates", to="core.division")),
            ],
            options={"ordering": ["machine_type", "material_name", "thickness_specification", "-effective_from"]},
        ),
        migrations.AddConstraint(
            model_name="machinerate",
            constraint=models.UniqueConstraint(fields=("division", "rate_code", "effective_from"), name="uq_machine_rate_effective"),
        ),
        migrations.AddConstraint(
            model_name="machinerate",
            constraint=models.CheckConstraint(condition=models.Q(("rate__gte", 0)), name="ck_machine_rate_nonnegative"),
        ),
        migrations.AddIndex(
            model_name="machinerate",
            index=models.Index(fields=["division", "machine_type", "effective_from"], name="ix_machine_rate_lookup"),
        ),
        migrations.CreateModel(
            name="MachineOperation",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("operation_type", models.CharField(choices=[("laser_cutting", "Laser Cutting"), ("laser_engraving", "Laser Engraving"), ("cnc", "CNC"), ("other", "Other Machine")], max_length=24)),
                ("description", models.CharField(blank=True, max_length=240)),
                ("material_name_snapshot", models.CharField(blank=True, max_length=160)),
                ("thickness_snapshot", models.CharField(blank=True, max_length=80)),
                ("duration_minutes", models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True)),
                ("area_sq_ft", models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True)),
                ("quantity", models.DecimalField(decimal_places=3, default=1, max_digits=12)),
                ("rate_snapshot", models.DecimalField(decimal_places=4, max_digits=14)),
                ("rate_unit_snapshot", models.CharField(max_length=24)),
                ("total_cost", models.DecimalField(decimal_places=4, max_digits=16)),
                ("performed_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("notes", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("division", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="machine_operations", to="core.division")),
                ("job_card", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="machine_operations", to="core.jobcard")),
                ("performed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="machine_operations", to="core.staffprofile")),
                ("rate", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="operations", to="core.machinerate")),
            ],
            options={"ordering": ["-performed_at"]},
        ),
        migrations.AddConstraint(
            model_name="machineoperation",
            constraint=models.CheckConstraint(condition=models.Q(("quantity__gt", 0)), name="ck_machine_op_quantity_positive"),
        ),
        migrations.AddConstraint(
            model_name="machineoperation",
            constraint=models.CheckConstraint(condition=models.Q(("duration_minutes__isnull", True), ("duration_minutes__gt", 0), _connector="OR"), name="ck_machine_op_minutes_positive"),
        ),
        migrations.AddConstraint(
            model_name="machineoperation",
            constraint=models.CheckConstraint(condition=models.Q(("area_sq_ft__isnull", True), ("area_sq_ft__gt", 0), _connector="OR"), name="ck_machine_op_area_positive"),
        ),
        migrations.AddConstraint(
            model_name="machineoperation",
            constraint=models.CheckConstraint(condition=models.Q(("rate_snapshot__gte", 0), ("total_cost__gte", 0)), name="ck_machine_op_cost_nonnegative"),
        ),
        migrations.AddIndex(
            model_name="machineoperation",
            index=models.Index(fields=["division", "job_card", "operation_type"], name="ix_machine_op_job_type"),
        ),
    ]
