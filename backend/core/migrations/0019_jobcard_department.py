from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0018_sales_order_division_immutability"),
    ]

    operations = [
        migrations.AddField(
            model_name="jobcard",
            name="department",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="job_cards",
                to="core.department",
            ),
        ),
    ]
