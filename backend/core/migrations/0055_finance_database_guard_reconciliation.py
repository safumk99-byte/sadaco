from django.db import migrations


TABLES=("core_expenserecord","core_paymentrecord","core_expenseapproval")


def install_guards(apps,schema_editor):
    vendor=schema_editor.connection.vendor
    if vendor=="sqlite":
        for table in TABLES:
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {table}_immutable_update")
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {table}_immutable_delete")
            schema_editor.execute(f"""
                CREATE TRIGGER {table}_immutable_update
                BEFORE UPDATE ON {table}
                BEGIN SELECT RAISE(ABORT, 'Financial history is immutable'); END
            """)
            schema_editor.execute(f"""
                CREATE TRIGGER {table}_immutable_delete
                BEFORE DELETE ON {table}
                BEGIN SELECT RAISE(ABORT, 'Financial history cannot be deleted'); END
            """)
    elif vendor=="postgresql":
        schema_editor.execute("DROP FUNCTION IF EXISTS core_prevent_phase2_finance_mutation() CASCADE")
        schema_editor.execute("""
            CREATE FUNCTION core_prevent_phase2_finance_mutation()
            RETURNS trigger AS $$
            BEGIN RAISE EXCEPTION 'Financial history is immutable'; END;
            $$ LANGUAGE plpgsql;
        """)
        for table in TABLES:
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {table}_immutable_update ON {table}")
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {table}_immutable_delete ON {table}")
            schema_editor.execute(f"""
                CREATE TRIGGER {table}_immutable_update BEFORE UPDATE ON {table}
                FOR EACH ROW EXECUTE FUNCTION core_prevent_phase2_finance_mutation()
            """)
            schema_editor.execute(f"""
                CREATE TRIGGER {table}_immutable_delete BEFORE DELETE ON {table}
                FOR EACH ROW EXECUTE FUNCTION core_prevent_phase2_finance_mutation()
            """)


def remove_guards(apps,schema_editor):
    vendor=schema_editor.connection.vendor
    if vendor=="sqlite":
        for table in TABLES:
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {table}_immutable_update")
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {table}_immutable_delete")
    elif vendor=="postgresql":
        for table in TABLES:
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {table}_immutable_update ON {table}")
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {table}_immutable_delete ON {table}")
        schema_editor.execute("DROP FUNCTION IF EXISTS core_prevent_phase2_finance_mutation()")


class Migration(migrations.Migration):
    dependencies=[("core","0054_expense_approval_permission")]
    operations=[migrations.RunPython(install_guards,reverse_code=remove_guards)]
