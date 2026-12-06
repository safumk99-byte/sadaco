import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0055_finance_database_guard_reconciliation"),
    ]

    operations = [
        migrations.AddField(
            model_name="worktimeentry",
            name="hourly_rate_snapshot",
            field=models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True),
        ),
        migrations.AddField(
            model_name="worktimeentry",
            name="labour_cost_snapshot",
            field=models.DecimalField(blank=True, decimal_places=4, max_digits=16, null=True),
        ),
        migrations.CreateModel(
            name="JobLabourRate",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("hourly_rate", models.DecimalField(decimal_places=4, max_digits=14)),
                ("effective_from", models.DateField()),
                ("notes", models.TextField(blank=True)),
                ("division", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="job_labour_rates", to="core.division")),
                ("staff", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="job_labour_rates", to="core.staffprofile")),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="created_job_labour_rates", to="core.staffprofile")),
            ],
            options={"ordering": ["division__name", "staff__display_name", "-effective_from"]},
        ),
        migrations.AddConstraint(
            model_name="joblabourrate",
            constraint=models.CheckConstraint(condition=models.Q(("hourly_rate__gte", 0)), name="ck_job_labour_rate_nonnegative"),
        ),
        migrations.AddConstraint(
            model_name="joblabourrate",
            constraint=models.UniqueConstraint(condition=models.Q(("staff__isnull", False)), fields=("division", "staff", "effective_from"), name="uq_job_labour_rate_staff_date"),
        ),
        migrations.AddConstraint(
            model_name="joblabourrate",
            constraint=models.UniqueConstraint(condition=models.Q(("staff__isnull", True)), fields=("division", "effective_from"), name="uq_job_labour_rate_div_date"),
        ),
    ]
