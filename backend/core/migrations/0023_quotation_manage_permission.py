from django.db import migrations


def add_quotation_permissions(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    for code, description in [
        ("quotation.view", "View quotations within authorized divisions."),
        ("quotation.manage", "Create and manage quotations within authorized divisions."),
    ]:
        Permission.objects.get_or_create(code=code, defaults={"description": description})


def remove_quotation_permissions(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    Permission.objects.filter(code__in=["quotation.view", "quotation.manage"]).delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0022_design_manage_permission")]
    operations = [migrations.RunPython(add_quotation_permissions, remove_quotation_permissions)]
