from django.db import migrations


def add_permission(apps,schema_editor):
    Permission=apps.get_model("core","Permission")
    Permission.objects.get_or_create(
        code="finance.expense.approve",
        defaults={"description":"Review and approve or reject Manager expenses above configured division limits; Founder only."},
    )


def remove_permission(apps,schema_editor):
    Permission=apps.get_model("core","Permission")
    Permission.objects.filter(code="finance.expense.approve").delete()


class Migration(migrations.Migration):
    dependencies=[("core","0053_expense_approval_immutability")]
    operations=[migrations.RunPython(add_permission,remove_permission)]
