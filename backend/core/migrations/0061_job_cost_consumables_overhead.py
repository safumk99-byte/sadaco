from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0060_stock_movement_source_issue"),
    ]

    operations = [
        migrations.AlterField(
            model_name="jobcostadjustment",
            name="cost_type",
            field=models.CharField(
                choices=[
                    ("consumables", "Consumables"),
                    ("finishing", "Finishing"),
                    ("overhead", "Allocated Overhead"),
                    ("packing", "Packing"),
                    ("delivery", "Delivery"),
                    ("installation", "Installation"),
                    ("other", "Other"),
                ],
                max_length=20,
            ),
        ),
        migrations.AlterField(
            model_name="jobcostestimate",
            name="cost_type",
            field=models.CharField(
                choices=[
                    ("material", "Material"),
                    ("labour", "Labour"),
                    ("machine", "Machine"),
                    ("consumables", "Consumables"),
                    ("finishing", "Finishing"),
                    ("overhead", "Allocated Overhead"),
                    ("packing", "Packing"),
                    ("delivery", "Delivery"),
                    ("installation", "Installation"),
                    ("other", "Other"),
                ],
                max_length=20,
            ),
        ),
    ]
