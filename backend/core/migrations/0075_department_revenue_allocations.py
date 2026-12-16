import uuid

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("core", "0074_job_costing_template")]

    operations = [
        migrations.CreateModel(
            name="DepartmentRevenueAllocation",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("revision", models.PositiveIntegerField()),
                ("amount", models.DecimalField(max_digits=14, decimal_places=2)),
                ("allocated_at", models.DateTimeField(auto_now_add=True)),
                ("allocated_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="department_revenue_allocations_made", to="core.staffprofile")),
                ("department", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="revenue_allocations", to="core.department")),
                ("sales_order", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="department_revenue_allocations", to="core.salesorder")),
            ],
            options={"ordering": ["department__name", "id"]},
        ),
        migrations.AddConstraint(model_name="departmentrevenueallocation", constraint=models.UniqueConstraint(fields=("sales_order", "revision", "department"), name="uq_order_dept_revenue_revision")),
        migrations.AddConstraint(model_name="departmentrevenueallocation", constraint=models.CheckConstraint(condition=models.Q(("amount__gt", 0)), name="ck_dept_revenue_amount_positive")),
        migrations.AddConstraint(model_name="departmentrevenueallocation", constraint=models.CheckConstraint(condition=models.Q(("revision__gt", 0)), name="ck_dept_revenue_revision_positive")),
        migrations.AddIndex(model_name="departmentrevenueallocation", index=models.Index(fields=["sales_order", "revision"], name="ix_dept_revenue_order_rev")),
    ]
