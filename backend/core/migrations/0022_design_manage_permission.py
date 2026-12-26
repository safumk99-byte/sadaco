from django.db import migrations


def add_design_manage_permission(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    Permission.objects.get_or_create(
        code="design.manage",
        defaults={"description": "Create and assign design records within authorized divisions."},
    )


def remove_design_manage_permission(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    Permission.objects.filter(code="design.manage").delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0021_task_manage_permission"),
    ]

    operations = [
        migrations.RunPython(add_design_manage_permission, remove_design_manage_permission),
    ]
