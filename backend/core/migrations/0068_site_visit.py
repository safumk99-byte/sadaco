import uuid

from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0067_physical_stocktake"),
    ]

    operations = [
        migrations.CreateModel(
            name="SiteVisit",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("visit_reference", models.CharField(max_length=60)),
                ("scheduled_at", models.DateTimeField()),
                ("visited_at", models.DateTimeField(null=True, blank=True)),
                ("site_address", models.TextField()),
                ("measurements", models.JSONField(default=dict, blank=True)),
                ("wall_space_condition", models.TextField(blank=True)),
                ("lighting_conditions", models.TextField(blank=True)),
                ("viewing_angle", models.TextField(blank=True)),
                ("design_notes", models.TextField(blank=True)),
                ("visit_report", models.TextField(blank=True)),
                ("status", models.CharField(max_length=24, choices=[("scheduled","Scheduled"),("completed","Completed"),("pending_approval","Pending Approval"),("approved","Approved"),("rejected","Rejected")], default="scheduled")),
                ("approved_at", models.DateTimeField(null=True, blank=True)),
                ("approval_note", models.TextField(blank=True)),
                ("approved_by", models.ForeignKey(to="core.staffprofile", on_delete=django.db.models.deletion.PROTECT, null=True, blank=True, related_name="site_visits_approved")),
                ("created_by", models.ForeignKey(to="core.staffprofile", on_delete=django.db.models.deletion.PROTECT, related_name="site_visits_created")),
                ("customer", models.ForeignKey(to="core.customer", on_delete=django.db.models.deletion.PROTECT, related_name="site_visits")),
                ("division", models.ForeignKey(to="core.division", on_delete=django.db.models.deletion.PROTECT, related_name="site_visits")),
                ("enquiry", models.ForeignKey(to="core.enquiry", on_delete=django.db.models.deletion.PROTECT, null=True, blank=True, related_name="site_visits")),
                ("evidence_files", models.ManyToManyField(to="core.storedfile", blank=True, related_name="site_visit_evidence")),
            ],
            options={"ordering": ["-scheduled_at", "-created_at"]},
        ),
        migrations.AddConstraint(
            model_name="sitevisit",
            constraint=models.UniqueConstraint(fields=("division", "visit_reference"), name="uq_sitevisit_div_reference"),
        ),
        migrations.AddIndex(
            model_name="sitevisit",
            index=models.Index(fields=["division", "status", "scheduled_at"], name="ix_sitevisit_div_status"),
        ),
    ]
