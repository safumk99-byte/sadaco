# Generated manually for the approved Site Visit → Quotation relationship.
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0069_sitevisit_decided_at_sitevisit_decided_by"),
    ]

    operations = [
        migrations.AddField(
            model_name="quotation",
            name="site_visit",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="quotation",
                to="core.sitevisit",
            ),
        ),
    ]
