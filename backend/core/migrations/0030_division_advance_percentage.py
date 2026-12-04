from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0029_division_and_quotation_images"),
    ]

    operations = [
        migrations.AddField(
            model_name="division",
            name="advance_percentage",
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True),
        ),
    ]
