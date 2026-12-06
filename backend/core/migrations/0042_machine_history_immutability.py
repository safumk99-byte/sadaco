from django.db import migrations


TABLES = ("core_machinerate", "core_machineoperation")


def install_guards(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        for table in TABLES:
            schema_editor.execute(
                f"CREATE TRIGGER {table}_immutable_update BEFORE UPDATE ON {table} "
                "BEGIN SELECT RAISE(ABORT, 'Machine rate and operation history is immutable'); END"
            )
            schema_editor.execute(
                f"CREATE TRIGGER {table}_immutable_delete BEFORE DELETE ON {table} "
                "BEGIN SELECT RAISE(ABORT, 'Machine rate and operation history cannot be deleted'); END"
            )
    elif schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("""
            CREATE OR REPLACE FUNCTION core_prevent_machine_history_mutation()
            RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'Machine rate and operation history is immutable';
            END;
            $$ LANGUAGE plpgsql;
        """)
        for table in TABLES:
            schema_editor.execute(
                f"CREATE TRIGGER {table}_immutable BEFORE UPDATE OR DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION core_prevent_machine_history_mutation()"
            )


def remove_guards(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        for table in TABLES:
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {table}_immutable_update")
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {table}_immutable_delete")
    elif schema_editor.connection.vendor == "postgresql":
        for table in TABLES:
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {table}_immutable ON {table}")
        schema_editor.execute("DROP FUNCTION IF EXISTS core_prevent_machine_history_mutation()")


class Migration(migrations.Migration):
    dependencies = [("core", "0041_machine_operation_permission")]
    operations = [migrations.RunPython(install_guards, reverse_code=remove_guards)]
