from django.db import migrations


def install_guards(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        schema_editor.execute("""
            CREATE TRIGGER core_qcinspection_immutable_update
            BEFORE UPDATE ON core_qcinspection
            BEGIN SELECT RAISE(ABORT, 'QC inspection history is immutable'); END
        """)
        schema_editor.execute("""
            CREATE TRIGGER core_qcinspection_immutable_delete
            BEFORE DELETE ON core_qcinspection
            BEGIN SELECT RAISE(ABORT, 'QC inspection history cannot be deleted'); END
        """)
    elif schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("""
            CREATE OR REPLACE FUNCTION core_prevent_qc_history_mutation()
            RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'QC inspection history is immutable';
            END;
            $$ LANGUAGE plpgsql;
        """)
        schema_editor.execute("""
            CREATE TRIGGER core_qcinspection_immutable
            BEFORE UPDATE OR DELETE ON core_qcinspection
            FOR EACH ROW EXECUTE FUNCTION core_prevent_qc_history_mutation()
        """)


def remove_guards(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        schema_editor.execute("DROP TRIGGER IF EXISTS core_qcinspection_immutable_update")
        schema_editor.execute("DROP TRIGGER IF EXISTS core_qcinspection_immutable_delete")
    elif schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("DROP TRIGGER IF EXISTS core_qcinspection_immutable ON core_qcinspection")
        schema_editor.execute("DROP FUNCTION IF EXISTS core_prevent_qc_history_mutation()")


class Migration(migrations.Migration):
    dependencies = [("core", "0044_qc_permission")]
    operations = [migrations.RunPython(install_guards, reverse_code=remove_guards)]
