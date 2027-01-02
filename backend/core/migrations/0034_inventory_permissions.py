from django.db import migrations


PERMISSIONS = [
    ("inventory.material.view", "View materials and division-scoped inventory balances."),
    ("inventory.material.manage", "Create and maintain division-scoped material master records."),
    ("inventory.rate.view", "View effective-dated material purchase and retail rates."),
    ("inventory.rate.manage", "Create effective-dated material rate history."),
    ("inventory.stock.view", "View immutable stock movements and stock valuation."),
    ("inventory.stock.post", "Post authorized stock receipts, issues, returns and adjustments."),
    ("inventory.stock.reverse", "Reverse an incorrect stock movement with a mandatory reason."),
    ("inventory.offcut.manage", "Register, view and issue reusable material offcuts."),
]


def add_permissions(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    for code, description in PERMISSIONS:
        Permission.objects.get_or_create(code=code, defaults={"description": description})


def remove_permissions(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    Permission.objects.filter(code__in=[code for code, _ in PERMISSIONS]).delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0033_inventory_ledger_immutability")]
    operations = [migrations.RunPython(add_permissions, remove_permissions)]
