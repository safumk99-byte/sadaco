from django.db import migrations


def add_permission(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    Permission.objects.get_or_create(
        code="production.qc.inspect",
        defaults={"description": "Record and re-inspect quality control results within permitted divisions."},
    )


def remove_permission(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    Permission.objects.filter(code="production.qc.inspect").delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0043_qc_inspections")]
    operations = [migrations.RunPython(add_permission, remove_permission)]
