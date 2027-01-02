from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0061_job_cost_consumables_overhead"),
    ]

    operations = [
        migrations.AddField(
            model_name="jobcardmaterialline",
            name="brand",
            field=models.CharField(blank=True, max_length=120),
        ),
        migrations.AddField(
            model_name="jobcardmaterialline",
            name="estimated_area_sq_ft",
            field=models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True),
        ),
        migrations.AddField(
            model_name="jobcardmaterialline",
            name="actual_area_sq_ft",
            field=models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True),
        ),
        migrations.AddField(
            model_name="jobcardmaterialline",
            name="sheets_used",
            field=models.DecimalField(blank=True, decimal_places=3, max_digits=14, null=True),
        ),
        migrations.AddField(
            model_name="jobcardmaterialline",
            name="layout_notes",
            field=models.TextField(blank=True),
        ),
        migrations.AddConstraint(
            model_name="jobcardmaterialline",
            constraint=models.CheckConstraint(
                condition=models.Q(("estimated_area_sq_ft__isnull", True), ("estimated_area_sq_ft__gte", 0), _connector="OR"),
                name="ck_job_mat_est_area_nonneg",
            ),
        ),
        migrations.AddConstraint(
            model_name="jobcardmaterialline",
            constraint=models.CheckConstraint(
                condition=models.Q(("actual_area_sq_ft__isnull", True), ("actual_area_sq_ft__gte", 0), _connector="OR"),
                name="ck_job_mat_actual_area_nonneg",
            ),
        ),
        migrations.AddConstraint(
            model_name="jobcardmaterialline",
            constraint=models.CheckConstraint(
                condition=models.Q(("sheets_used__isnull", True), ("sheets_used__gte", 0), _connector="OR"),
                name="ck_job_mat_sheets_nonneg",
            ),
        ),
    ]
