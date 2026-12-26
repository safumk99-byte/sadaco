from django.db import migrations


def add_task_manage_permission(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    Permission.objects.get_or_create(
        code="task.manage",
        defaults={"description": "Create, assign and manage staff tasks within authorized divisions."},
    )


def remove_task_manage_permission(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    Permission.objects.filter(code="task.manage").delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0020_job_material_and_work_time"),
    ]

    operations = [
        migrations.RunPython(add_task_manage_permission, remove_task_manage_permission),
    ]
