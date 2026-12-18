from django.db import migrations


def install_guards(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        schema_editor.execute("""
            CREATE TRIGGER core_expenseapproval_immutable_update
            BEFORE UPDATE ON core_expenseapproval
            BEGIN SELECT RAISE(ABORT, 'Expense approval history is immutable'); END
        """)
        schema_editor.execute("""
            CREATE TRIGGER core_expenseapproval_immutable_delete
            BEFORE DELETE ON core_expenseapproval
            BEGIN SELECT RAISE(ABORT, 'Expense approval history cannot be deleted'); END
        """)
    elif schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("""
            CREATE OR REPLACE FUNCTION core_prevent_expense_approval_mutation()
            RETURNS trigger AS $$
            BEGIN RAISE EXCEPTION 'Expense approval history is immutable'; END;
            $$ LANGUAGE plpgsql;
        """)
        schema_editor.execute("""
            CREATE TRIGGER core_expenseapproval_immutable
            BEFORE UPDATE OR DELETE ON core_expenseapproval
            FOR EACH ROW EXECUTE FUNCTION core_prevent_expense_approval_mutation()
        """)


def remove_guards(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        schema_editor.execute("DROP TRIGGER IF EXISTS core_expenseapproval_immutable_update")
        schema_editor.execute("DROP TRIGGER IF EXISTS core_expenseapproval_immutable_delete")
    elif schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("DROP TRIGGER IF EXISTS core_expenseapproval_immutable ON core_expenseapproval")
        schema_editor.execute("DROP FUNCTION IF EXISTS core_prevent_expense_approval_mutation()")


class Migration(migrations.Migration):
    dependencies=[("core","0052_expense_approval")]
    operations=[migrations.RunPython(install_guards,reverse_code=remove_guards)]
