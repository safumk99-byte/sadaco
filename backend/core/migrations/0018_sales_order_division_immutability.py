from django.db import migrations


def install_sales_order_division_guard(apps, schema_editor):
    connection = schema_editor.connection
    vendor = connection.vendor
    table = connection.ops.quote_name("core_salesorder")

    if vendor == "sqlite":
        schema_editor.execute(
            f"CREATE TRIGGER IF NOT EXISTS core_salesorder_division_immutable "
            f"BEFORE UPDATE OF division_id ON {table} "
            "WHEN OLD.division_id <> NEW.division_id AND ("
            "EXISTS (SELECT 1 FROM core_designrecord d WHERE d.sales_order_id = OLD.id) "
            "OR EXISTS (SELECT 1 FROM core_jobcard j WHERE j.sales_order_id = OLD.id)"
            ") BEGIN SELECT RAISE(ABORT, "
            "'Sales order division cannot change after design or production work exists'); END"
        )
    elif vendor == "postgresql":
        schema_editor.execute(
            """
            CREATE OR REPLACE FUNCTION core_guard_salesorder_division()
            RETURNS trigger AS $$
            BEGIN
                IF OLD.division_id IS DISTINCT FROM NEW.division_id
                   AND (
                       EXISTS (
                           SELECT 1 FROM core_designrecord d
                           WHERE d.sales_order_id = OLD.id
                       )
                       OR EXISTS (
                           SELECT 1 FROM core_jobcard j
                           WHERE j.sales_order_id = OLD.id
                       )
                   ) THEN
                    RAISE EXCEPTION
                        'Sales order division cannot change after design or production work exists';
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
            """
        )
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS core_salesorder_division_immutable ON {table}"
        )
        schema_editor.execute(
            f"CREATE TRIGGER core_salesorder_division_immutable "
            f"BEFORE UPDATE OF division_id ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION core_guard_salesorder_division()"
        )


def remove_sales_order_division_guard(apps, schema_editor):
    connection = schema_editor.connection
    table = connection.ops.quote_name("core_salesorder")
    if connection.vendor == "sqlite":
        schema_editor.execute(
            "DROP TRIGGER IF EXISTS core_salesorder_division_immutable"
        )
    elif connection.vendor == "postgresql":
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS core_salesorder_division_immutable ON {table}"
        )
        schema_editor.execute(
            "DROP FUNCTION IF EXISTS core_guard_salesorder_division()"
        )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0017_active_staff_reference_guards"),
    ]

    operations = [
        migrations.RunPython(
            install_sales_order_division_guard,
            reverse_code=remove_sales_order_division_guard,
        ),
    ]
