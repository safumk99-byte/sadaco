from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0030_division_advance_percentage"),
    ]

    operations = [
        migrations.AddField(
            model_name="division",
            name="manager_discount_limit_percentage",
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True),
        ),
    ]
