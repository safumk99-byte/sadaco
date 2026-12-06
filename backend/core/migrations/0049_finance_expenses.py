import uuid

import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0048_delivery_database_guards")]

    operations = [
        migrations.AddField(
            model_name="paymentrecord",
            name="payment_method",
            field=models.CharField(
                choices=[("cash","Cash"),("bank","Bank"),("upi","UPI"),("other","Other"),("unclassified","Unclassified legacy payment")],
                default="unclassified", max_length=16,
            ),
        ),
        migrations.CreateModel(
            name="ExpenseRecord",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("expense_date", models.DateField(default=django.utils.timezone.localdate)),
                ("category", models.CharField(max_length=120)),
                ("description", models.TextField()),
                ("amount", models.DecimalField(decimal_places=2, max_digits=14)),
                ("payment_method", models.CharField(choices=[("cash","Cash"),("bank","Bank"),("upi","UPI"),("other","Other")], max_length=16)),
                ("reference", models.CharField(blank=True, max_length=180)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("notes", models.TextField(blank=True)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="expense_records", to="core.staffprofile")),
                ("division", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="expense_records", to="core.division")),
                ("sales_order", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="expense_records", to="core.salesorder")),
                ("supplier", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="expense_records", to="core.supplier")),
            ],
            options={"ordering":["-expense_date","-created_at"]},
        ),
        migrations.AddConstraint(
            model_name="expenserecord",
            constraint=models.CheckConstraint(condition=models.Q(("amount__gt",0)),name="ck_expense_amount_positive"),
        ),
        migrations.AddIndex(
            model_name="expenserecord",
            index=models.Index(fields=["division","expense_date","category"],name="ix_expense_div_date_cat"),
        ),
    ]
