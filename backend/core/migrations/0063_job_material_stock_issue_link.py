from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0062_job_material_area_tracking"),
    ]

    operations = [
        migrations.AddField(
            model_name="jobcardmaterialline",
            name="inventory_material",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="job_material_lines",
                to="core.inventorymaterial",
            ),
        ),
        migrations.AddField(
            model_name="jobcardmaterialline",
            name="source_issue",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="job_material_line",
                to="core.stockmovement",
            ),
        ),
    ]
