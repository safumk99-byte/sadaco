from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0068_site_visit"),
    ]

    operations = [
        migrations.AddField(
            model_name="sitevisit",
            name="decided_at",
            field=models.DateTimeField(null=True, blank=True),
        ),
        migrations.AddField(
            model_name="sitevisit",
            name="decided_by",
            field=models.ForeignKey(to="core.staffprofile", on_delete=django.db.models.deletion.PROTECT, null=True, blank=True, related_name="site_visits_decided"),
        ),
    ]
