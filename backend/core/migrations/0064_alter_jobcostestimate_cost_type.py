from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0063_job_material_stock_issue_link"),
    ]

    operations = [
        migrations.AlterField(
            model_name="jobcostestimate",
            name="cost_type",
            field=models.CharField(
                choices=[
                    ("material", "Material"),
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
