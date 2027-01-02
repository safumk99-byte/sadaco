import uuid

import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0058_job_cost_closure"),
    ]

    operations = [
        migrations.CreateModel(
            name="FinanceAccount",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("account_type", models.CharField(choices=[("cash", "Cash"), ("bank", "Bank"), ("upi", "UPI")], max_length=12)),
                ("account_name", models.CharField(max_length=120)),
                ("opening_balance", models.DecimalField(decimal_places=2, max_digits=16)),
                ("opening_date", models.DateField()),
                ("is_active", models.BooleanField(default=True)),
                ("notes", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="created_finance_accounts", to="core.staffprofile")),
                ("division", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="finance_accounts", to="core.division")),
            ],
            options={"ordering": ["division__name", "account_type"]},
        ),
        migrations.AddConstraint(
            model_name="financeaccount",
            constraint=models.UniqueConstraint(fields=("division", "account_type"), name="uq_finance_account_div_type"),
        ),
    ]
