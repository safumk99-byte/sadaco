from django.db import migrations


def add_permission(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    Permission.objects.get_or_create(
        code="production.delivery.manage",
        defaults={"description":"Create, schedule, dispatch and complete delivery and installation workflows."},
    )


def remove_permission(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    Permission.objects.filter(code="production.delivery.manage").delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0046_delivery_workflow")]
    operations = [migrations.RunPython(add_permission, remove_permission)]
