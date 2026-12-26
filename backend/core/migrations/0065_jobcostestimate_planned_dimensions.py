from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0064_alter_jobcostestimate_cost_type"),
    ]

    operations = [
        migrations.AddField(
            model_name="jobcostestimate",
            name="planned_quantity",
            field=models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True),
        ),
        migrations.AddField(
            model_name="jobcostestimate",
            name="planned_unit",
            field=models.CharField(blank=True, max_length=24),
        ),
        migrations.AddField(
            model_name="jobcostestimate",
            name="planned_minutes",
            field=models.DecimalField(blank=True, decimal_places=3, max_digits=14, null=True),
        ),
        migrations.AddField(
            model_name="jobcostestimate",
            name="planned_area_sq_ft",
            field=models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True),
        ),
        migrations.AddField(
            model_name="jobcostestimate",
            name="planned_hours",
            field=models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True),
        ),
        migrations.AddField(
            model_name="jobcostestimate",
            name="planned_rate",
            field=models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True),
        ),
        migrations.AddField(
            model_name="jobcostestimate",
            name="planned_staff",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="planned_job_cost_estimates", to="core.staffprofile"),
        ),
        migrations.AddField(
            model_name="jobcostestimate",
            name="planned_layout_notes",
            field=models.TextField(blank=True),
        ),
    ]
