import uuid

import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies=[("core","0051_finance_history_guards")]
    operations=[
        migrations.AddField(
            model_name="division",name="manager_expense_limit",
            field=models.DecimalField(blank=True,decimal_places=2,max_digits=14,null=True),
        ),
        migrations.AddField(
            model_name="expenserecord",name="approval_required",
            field=models.BooleanField(default=False),
        ),
        migrations.CreateModel(
            name="ExpenseApproval",
            fields=[
                ("id",models.UUIDField(default=uuid.uuid4,editable=False,primary_key=True,serialize=False)),
                ("decision",models.CharField(choices=[("approved","Approved"),("rejected","Rejected")],max_length=12)),
                ("reason",models.TextField()),
                ("created_at",models.DateTimeField(default=django.utils.timezone.now)),
                ("actor",models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,related_name="expense_approvals",to="core.staffprofile")),
                ("expense",models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,related_name="approvals",to="core.expenserecord")),
            ],
            options={"ordering":["-created_at"]},
        ),
        migrations.AddConstraint(
            model_name="expenserecord",
            constraint=models.CheckConstraint(condition=models.Q(("approval_required__in",[True,False])),name="ck_expense_approval_flag_valid"),
        ),
        migrations.AddConstraint(
            model_name="expenseapproval",
            constraint=models.UniqueConstraint(fields=("expense",),name="uq_expense_single_approval"),
        ),
    ]
