from django.db import migrations


def add_permission(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    Permission.objects.get_or_create(
        code="finance.expense.record",
        defaults={"description":"Record and view division-scoped operating expenses."},
    )
    Permission.objects.get_or_create(
        code="finance.cashbook.view",
        defaults={"description":"View division-scoped customer receipts and operating expenses in the cashbook."},
    )


def remove_permission(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    Permission.objects.filter(code__in=["finance.expense.record","finance.cashbook.view"]).delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0049_finance_expenses")]
    operations = [migrations.RunPython(add_permission, remove_permission)]
