from django.db import migrations


def add_permissions(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    for code, description in [
        ("sales_order.view", "View sales orders within authorized divisions."),
        ("sales_order.manage", "Create and manage sales orders within authorized divisions."),
        ("sales_order.transition", "Advance sales orders through controlled lifecycle transitions."),
    ]:
        Permission.objects.get_or_create(code=code, defaults={"description": description})


def remove_permissions(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    Permission.objects.filter(code__in=[
        "sales_order.view", "sales_order.manage", "sales_order.transition"
    ]).delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0024_division_business_details")]
    operations = [migrations.RunPython(add_permissions, remove_permissions)]
