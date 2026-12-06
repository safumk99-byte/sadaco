from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0028_payment_record"),
    ]

    operations = [
        migrations.AddField(
            model_name="division",
            name="logo_file",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="division_logos", to="core.storedfile",
            ),
        ),
        migrations.AddField(
            model_name="quotationitem",
            name="image_file",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="quotation_item_images", to="core.storedfile",
            ),
        ),
    ]
