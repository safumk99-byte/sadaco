from django.db import migrations


PERMISSIONS = [
    ("purchasing.supplier.view", "View division-scoped suppliers."),
    ("purchasing.supplier.manage", "Create and maintain suppliers."),
    ("purchasing.request.view", "View purchase requests."),
    ("purchasing.order.view", "View issued purchase orders."),
    ("purchasing.receipt.view", "View goods receipt notes."),
    ("purchasing.request.create", "Create purchase requests."),
    ("purchasing.request.submit", "Submit purchase requests for approval."),
    ("purchasing.request.approve", "Approve or reject purchase requests within configured authority."),
    ("purchasing.order.create", "Convert approved purchase requests into purchase orders."),
    ("purchasing.invoice.create", "Record supplier invoices against purchase orders."),
    ("purchasing.receipt.create", "Create draft goods receipt notes."),
    ("purchasing.receipt.post", "Post accepted goods into stock ledger."),
    ("purchasing.payment.record", "Record supplier invoice payments."),
    ("purchasing.finance.view", "View supplier invoices and payment balances."),
]


def add_permissions(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    for code, description in PERMISSIONS:
        Permission.objects.get_or_create(code=code, defaults={"description": description})


def remove_permissions(apps, schema_editor):
    Permission = apps.get_model("core", "Permission")
    Permission.objects.filter(code__in=[code for code, _ in PERMISSIONS]).delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0036_purchasing_foundation")]
    operations = [migrations.RunPython(add_permissions, remove_permissions)]
