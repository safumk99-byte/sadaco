from django.db import migrations


def install_ledger_guards(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    if vendor == "sqlite":
        for table, prefix, label in (
            ("core_stockmovement", "core_stockmovement", "Stock movements"),
            ("core_materialrate", "core_materialrate", "Material rate history"),
        ):
            schema_editor.execute(
                f"CREATE TRIGGER {prefix}_no_update BEFORE UPDATE ON {table} "
                f"BEGIN SELECT RAISE(ABORT, '{label} are immutable'); END"
            )
            schema_editor.execute(
                f"CREATE TRIGGER {prefix}_no_delete BEFORE DELETE ON {table} "
                f"BEGIN SELECT RAISE(ABORT, '{label} cannot be deleted'); END"
            )
    elif vendor == "postgresql":
        schema_editor.execute("""
            CREATE OR REPLACE FUNCTION core_prevent_inventory_ledger_mutation()
            RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'Inventory ledger rows are immutable; use a reversal or new effective-dated rate';
            END;
            $$ LANGUAGE plpgsql;
        """)
        for table, trigger in (
            ("core_stockmovement", "core_stockmovement_immutable"),
            ("core_materialrate", "core_materialrate_immutable"),
        ):
            schema_editor.execute(
                f"CREATE TRIGGER {trigger} BEFORE UPDATE OR DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION core_prevent_inventory_ledger_mutation()"
            )


def remove_ledger_guards(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    if vendor == "sqlite":
        for prefix in ("core_stockmovement", "core_materialrate"):
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {prefix}_no_update")
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {prefix}_no_delete")
    elif vendor == "postgresql":
        for table, trigger in (
            ("core_stockmovement", "core_stockmovement_immutable"),
            ("core_materialrate", "core_materialrate_immutable"),
        ):
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
        schema_editor.execute("DROP FUNCTION IF EXISTS core_prevent_inventory_ledger_mutation()")


class Migration(migrations.Migration):
    dependencies = [("core", "0032_inventory_foundation")]
    operations = [
        migrations.RunPython(install_ledger_guards, reverse_code=remove_ledger_guards),
    ]
