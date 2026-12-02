import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0019_jobcard_department"),
    ]

    operations = [
        migrations.CreateModel(
            name="JobCardMaterialLine",
            fields=[
                ("id", models.UUIDField(default=__import__("uuid").uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("line_number", models.PositiveIntegerField()),
                ("material_name", models.CharField(max_length=180)),
                ("specification", models.CharField(blank=True, max_length=240)),
                ("colour_or_variant", models.CharField(blank=True, max_length=120)),
                ("unit", models.CharField(max_length=30)),
                ("planned_quantity", models.DecimalField(decimal_places=3, max_digits=14)),
                ("actual_quantity", models.DecimalField(blank=True, decimal_places=3, max_digits=14, null=True)),
                ("notes", models.TextField(blank=True)),
                ("job_card", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="material_lines", to="core.jobcard")),
            ],
            options={"ordering": ["line_number"]},
        ),
        migrations.AddConstraint(
            model_name="jobcardmaterialline",
            constraint=models.UniqueConstraint(fields=("job_card", "line_number"), name="uq_job_material_line"),
        ),
        migrations.AddConstraint(
            model_name="jobcardmaterialline",
            constraint=models.CheckConstraint(condition=models.Q(("planned_quantity__gt", 0)), name="ck_job_material_planned_positive"),
        ),
        migrations.AddConstraint(
            model_name="jobcardmaterialline",
            constraint=models.CheckConstraint(condition=models.Q(("actual_quantity__isnull", True), ("actual_quantity__gte", 0), _connector="OR"), name="ck_job_material_actual_nonnegative"),
        ),
        migrations.CreateModel(
            name="WorkTimeEntry",
            fields=[
                ("id", models.UUIDField(default=__import__("uuid").uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("started_at", models.DateTimeField()),
                ("ended_at", models.DateTimeField(blank=True, null=True)),
                ("work_description", models.TextField(blank=True)),
                ("job_card", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="work_time_entries", to="core.jobcard")),
                ("production_stage", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="work_time_entries", to="core.productionstage")),
                ("staff", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="work_time_entries", to="core.staffprofile")),
            ],
            options={"ordering": ["-started_at"]},
        ),
        migrations.AddConstraint(
            model_name="worktimeentry",
            constraint=models.CheckConstraint(condition=models.Q(("ended_at__isnull", True), ("ended_at__gt", models.F("started_at")), _connector="OR"), name="ck_work_time_positive_interval"),
        ),
        migrations.AddConstraint(
            model_name="worktimeentry",
            constraint=models.UniqueConstraint(condition=models.Q(("ended_at__isnull", True)), fields=("staff",), name="uq_staff_single_open_timer"),
        ),
        migrations.AddIndex(
            model_name="worktimeentry",
            index=models.Index(fields=["job_card", "staff", "started_at"], name="ix_worktime_job_staff"),
        ),
    ]
