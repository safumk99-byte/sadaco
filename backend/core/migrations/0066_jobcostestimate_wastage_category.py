from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0065_jobcostestimate_planned_dimensions"),
    ]

    operations = [
        migrations.AlterField(
            model_name="jobcostestimate",
            name="cost_type",
            field=models.CharField(
                choices=[
                    ("material", "Material"),
                    ("wastage", "Wastage"),
                    ("labour", "Labour"),
                    ("machine", "Other machine"),
                    ("laser_cutting", "Laser cutting"),
                    ("laser_engraving", "Laser engraving"),
                    ("cnc", "CNC"),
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
