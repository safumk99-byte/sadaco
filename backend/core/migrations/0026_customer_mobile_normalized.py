from django.db import migrations, models


def populate_normalized_mobile(apps, schema_editor):
    Customer = apps.get_model("core", "Customer")
    for customer in Customer.objects.exclude(mobile="").only("pk", "mobile").iterator():
        normalized = "".join(character for character in customer.mobile if character.isdigit())
        Customer.objects.filter(pk=customer.pk).update(mobile_normalized=normalized)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0025_sales_order_permissions"),
    ]

    operations = [
        migrations.AddField(
            model_name="customer",
            name="mobile_normalized",
            field=models.CharField(blank=True, db_index=True, editable=False, max_length=30),
        ),
        migrations.RunPython(populate_normalized_mobile, migrations.RunPython.noop),
    ]
