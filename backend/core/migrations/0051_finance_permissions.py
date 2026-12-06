from django.db import migrations


PERMISSIONS = [
    ("finance.expense.manage","Record and view division-scoped operating expenses."),
    ("finance.cashbook.view","View division-scoped customer receipts and operating expenses in the cashbook."),
]


def add_permissions(apps,schema_editor):
    Permission=apps.get_model("core","Permission")
    for code,description in PERMISSIONS:
        Permission.objects.get_or_create(code=code,defaults={"description":description})


def remove_permissions(apps,schema_editor):
    Permission=apps.get_model("core","Permission")
    Permission.objects.filter(code__in=[code for code,_ in PERMISSIONS]).delete()


class Migration(migrations.Migration):
    dependencies=[("core","0050_finance_immutability")]
    operations=[migrations.RunPython(add_permissions,remove_permissions)]
