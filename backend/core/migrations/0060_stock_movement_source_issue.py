import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0059_finance_accounts"),
    ]

    operations = [
        migrations.AddField(
            model_name="stockmovement",
            name="source_issue",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="derived_wastage_and_offcut_returns",
                to="core.stockmovement",
            ),
        ),
    ]
