from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0034_inventory_permissions")]
    operations = [
        migrations.AddField(
            model_name="division",
            name="manager_purchase_limit",
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=14, null=True),
        ),
    ]
