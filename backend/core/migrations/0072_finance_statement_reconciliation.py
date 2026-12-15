import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0071_machine_scheduling"),
    ]

    operations = [
        migrations.CreateModel(
            name="FinanceStatementReconciliation",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("period_start", models.DateField()),
                ("period_end", models.DateField()),
                ("statement_opening_balance", models.DecimalField(decimal_places=2, max_digits=16)),
                ("statement_closing_balance", models.DecimalField(decimal_places=2, max_digits=16)),
                ("book_closing_balance", models.DecimalField(blank=True, decimal_places=2, max_digits=16, null=True)),
                ("variance", models.DecimalField(blank=True, decimal_places=2, max_digits=16, null=True)),
                ("status", models.CharField(choices=[("open", "Open"), ("reconciled", "Reconciled")], default="open", max_length=16)),
                ("notes", models.TextField(blank=True)),
                ("reconciled_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(default=__import__("django.utils.timezone", fromlist=["now"]).now)),
                ("account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="reconciliations", to="core.financeaccount")),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="created_finance_reconciliations", to="core.staffprofile")),
                ("reconciled_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="completed_finance_reconciliations", to="core.staffprofile")),
            ],
            options={"ordering": ["-period_end", "-created_at"]},
        ),
        migrations.AddConstraint(
            model_name="financestatementreconciliation",
            constraint=models.CheckConstraint(condition=models.Q(("period_end__gte", models.F("period_start"))), name="ck_fin_recon_period"),
        ),
        migrations.AddConstraint(
            model_name="financestatementreconciliation",
            constraint=models.UniqueConstraint(fields=("account", "period_start", "period_end"), name="uq_fin_recon_account_period"),
        ),
        migrations.CreateModel(
            name="FinanceStatementLine",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("transaction_date", models.DateField()),
                ("description", models.CharField(max_length=240)),
                ("reference", models.CharField(blank=True, max_length=180)),
                ("direction", models.CharField(choices=[("credit", "Credit"), ("debit", "Debit")], max_length=8)),
                ("amount", models.DecimalField(decimal_places=2, max_digits=16)),
                ("source_type", models.CharField(blank=True, max_length=24)),
                ("source_id", models.UUIDField(blank=True, null=True)),
                ("matched_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(default=__import__("django.utils.timezone", fromlist=["now"]).now)),
                ("matched_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="matched_statement_lines", to="core.staffprofile")),
                ("reconciliation", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="lines", to="core.financestatementreconciliation")),
            ],
            options={"ordering": ["transaction_date", "created_at"]},
        ),
        migrations.AddConstraint(
            model_name="financestatementline",
            constraint=models.CheckConstraint(condition=models.Q(("amount__gt", 0)), name="ck_fin_statement_line_positive"),
        ),
        migrations.AddConstraint(
            model_name="financestatementline",
            constraint=models.UniqueConstraint(condition=models.Q(("source_id__isnull", False)), fields=("source_type", "source_id"), name="uq_fin_statement_source_match"),
        ),
    ]
