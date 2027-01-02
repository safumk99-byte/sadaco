from django.db import migrations


def add_permission(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    Permission.objects.get_or_create(
        code="production.machine.record",
        defaults={"description": "View configured machine rates and record job machine operations."},
    )


def remove_permission(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    Permission.objects.filter(code="production.machine.record").delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0040_machine_operations")]
    operations = [migrations.RunPython(add_permission, remove_permission)]
