from django.core.exceptions import ValidationError
from django.db import migrations


def install_guards(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        schema_editor.execute("""
            CREATE TRIGGER core_expenserecord_immutable_update
            BEFORE UPDATE ON core_expenserecord
            BEGIN SELECT RAISE(ABORT, 'Expense records are immutable'); END
        """)
        schema_editor.execute("""
            CREATE TRIGGER core_expenserecord_immutable_delete
            BEFORE DELETE ON core_expenserecord
            BEGIN SELECT RAISE(ABORT, 'Expense records cannot be deleted'); END
        """)
        schema_editor.execute("""
            CREATE TRIGGER core_paymentrecord_immutable_update
            BEFORE UPDATE ON core_paymentrecord
            BEGIN SELECT RAISE(ABORT, 'Payment records are immutable'); END
        """)
        schema_editor.execute("""
            CREATE TRIGGER core_paymentrecord_immutable_delete
            BEFORE DELETE ON core_paymentrecord
            BEGIN SELECT RAISE(ABORT, 'Payment records cannot be deleted'); END
        """)
    elif schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("""
            CREATE OR REPLACE FUNCTION core_prevent_finance_record_mutation()
            RETURNS trigger AS $$
            BEGIN RAISE EXCEPTION 'Finance records are immutable'; END;
            $$ LANGUAGE plpgsql;
        """)
        for table, trigger in (
            ("core_expenserecord","core_expenserecord_immutable"),
            ("core_paymentrecord","core_paymentrecord_immutable"),
        ):
            schema_editor.execute(f"""
                CREATE TRIGGER {trigger}
                BEFORE UPDATE OR DELETE ON {table}
                FOR EACH ROW EXECUTE FUNCTION core_prevent_finance_record_mutation()
            """)


def remove_guards(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        for name in ("core_expenserecord_immutable_update","core_expenserecord_immutable_delete",
            "core_paymentrecord_immutable_update","core_paymentrecord_immutable_delete"):
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {name}")
    elif schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("DROP TRIGGER IF EXISTS core_expenserecord_immutable ON core_expenserecord")
        schema_editor.execute("DROP TRIGGER IF EXISTS core_paymentrecord_immutable ON core_paymentrecord")
        schema_editor.execute("DROP FUNCTION IF EXISTS core_prevent_finance_record_mutation()")


class Migration(migrations.Migration):
    dependencies = [("core","0049_finance_cashbook")]
    operations = [migrations.RunPython(install_guards, reverse_code=remove_guards)]
