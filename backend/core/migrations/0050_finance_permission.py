from django.db import migrations


def add_permission(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    Permission.objects.get_or_create(
        code="finance.expense.record",
        defaults={"description":"Record and view division-scoped operating expenses and cashbook summaries."},
    )


def remove_permission(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    Permission.objects.filter(code="finance.expense.record").delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0049_finance_expenses")]
    operations = [migrations.RunPython(add_permission, remove_permission)]
