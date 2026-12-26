from django.db import migrations


def add_communication_permissions(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    for code, description in [
        ("crm.communication.view", "View customer communication history within authorized divisions."),
        ("crm.communication.create", "Record customer communications within authorized divisions."),
    ]:
        Permission.objects.get_or_create(code=code, defaults={"description": description})


def remove_communication_permissions(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    Permission.objects.filter(
        code__in=["crm.communication.view", "crm.communication.create"]
    ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0026_customer_mobile_normalized"),
    ]

    operations = [
        migrations.RunPython(add_communication_permissions, remove_communication_permissions),
    ]
