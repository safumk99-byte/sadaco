import uuid

import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0045_qc_history_immutability")]

    operations = [
        migrations.CreateModel(
            name="DeliveryJob",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("status", models.CharField(choices=[("ready", "Ready"), ("scheduled", "Scheduled"), ("out_for_delivery", "Out for Delivery"), ("delivered", "Delivered"), ("installation_pending", "Installation Pending"), ("installation_completed", "Installation Completed")], default="ready", max_length=28)),
                ("delivery_address", models.TextField()),
                ("contact_name", models.CharField(max_length=160)),
                ("contact_phone", models.CharField(max_length=40)),
                ("installation_required", models.BooleanField(default=False)),
                ("scheduled_at", models.DateTimeField(blank=True, null=True)),
                ("delivered_at", models.DateTimeField(blank=True, null=True)),
                ("installation_completed_at", models.DateTimeField(blank=True, null=True)),
                ("customer_confirmation", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("assigned_staff", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="delivery_assignments", to="core.staffprofile")),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="created_delivery_jobs", to="core.staffprofile")),
                ("division", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="delivery_jobs", to="core.division")),
                ("evidence_file", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="delivery_jobs", to="core.storedfile")),
                ("job_card", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="delivery_jobs", to="core.jobcard")),
                ("sales_order", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="delivery_jobs", to="core.salesorder")),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.AddConstraint(
            model_name="deliveryjob",
            constraint=models.UniqueConstraint(fields=("job_card",), name="uq_delivery_job_card"),
        ),
        migrations.AddIndex(
            model_name="deliveryjob",
            index=models.Index(fields=["division", "status", "scheduled_at"], name="ix_delivery_div_status"),
        ),
        migrations.CreateModel(
            name="DeliveryEvent",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("from_status", models.CharField(blank=True, max_length=28)),
                ("to_status", models.CharField(max_length=28)),
                ("occurred_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("notes", models.TextField(blank=True)),
                ("actor", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="core.staffprofile")),
                ("delivery", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="events", to="core.deliveryjob")),
                ("evidence_file", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to="core.storedfile")),
            ],
            options={"ordering": ["occurred_at", "id"]},
        ),
    ]
