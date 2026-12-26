import uuid

import django.db.models.deletion
from django.db import migrations, models
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0027_customer_communication_permissions"),
    ]

    operations = [
        migrations.CreateModel(
            name="PaymentRecord",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("payment_type", models.CharField(max_length=20, choices=[("advance", "Advance"), ("payment", "Payment")])),
                ("amount", models.DecimalField(max_digits=14, decimal_places=2)),
                ("recorded_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("notes", models.TextField(blank=True)),
                ("recorded_by", models.ForeignKey(to="core.staffprofile", on_delete=django.db.models.deletion.PROTECT)),
                ("sales_order", models.ForeignKey(to="core.salesorder", on_delete=django.db.models.deletion.PROTECT, related_name="payment_records")),
            ],
            options={"ordering": ["-recorded_at", "-id"]},
        ),
        migrations.AddConstraint(
            model_name="paymentrecord",
            constraint=models.CheckConstraint(condition=models.Q(("amount__gt", 0)), name="ck_payment_record_amount_positive"),
        ),
    ]
