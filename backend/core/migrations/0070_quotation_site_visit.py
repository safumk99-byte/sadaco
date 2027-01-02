import django.db.models.deletion
from django.db import migrations, models


def drop_commercial_guards(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        for name in (
            "core_quotation_scope_insert", "core_quotation_scope_update",
            "core_salesorder_scope_insert", "core_salesorder_scope_update",
        ):
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {name}")
    elif schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("DROP TRIGGER IF EXISTS core_quotation_scope_guard ON core_quotation")
        schema_editor.execute("DROP TRIGGER IF EXISTS core_salesorder_scope_guard ON core_salesorder")


def restore_commercial_guards(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        guards = [
            ("core_quotation", "core_quotation_scope_insert", "core_quotation_scope_update",
             """(NEW.enquiry_id IS NOT NULL AND NOT EXISTS (
                    SELECT 1 FROM core_enquiry e WHERE e.id=NEW.enquiry_id
                    AND e.division_id=NEW.division_id AND e.customer_id=NEW.customer_id))
                OR (
                    NOT EXISTS (SELECT 1 FROM core_staffdivision sd
                        WHERE sd.staff_id=NEW.prepared_by_id AND sd.division_id=NEW.division_id)
                    AND NOT EXISTS (SELECT 1 FROM core_staffrole sr
                        JOIN core_role r ON r.id=sr.role_id
                        WHERE sr.staff_id=NEW.prepared_by_id
                          AND r.code IN ('founder','super_admin')
                          AND sr.division_id IS NULL AND sr.department_id IS NULL
                          AND datetime(sr.valid_from)<=CURRENT_TIMESTAMP
                          AND (sr.valid_until IS NULL OR datetime(sr.valid_until)>CURRENT_TIMESTAMP))
                )
                OR (NEW.approved_by_id IS NOT NULL AND
                    NOT EXISTS (SELECT 1 FROM core_staffdivision sd
                        WHERE sd.staff_id=NEW.approved_by_id AND sd.division_id=NEW.division_id)
                    AND NOT EXISTS (SELECT 1 FROM core_staffrole sr
                        JOIN core_role r ON r.id=sr.role_id
                        WHERE sr.staff_id=NEW.approved_by_id
                          AND r.code IN ('founder','super_admin')
                          AND sr.division_id IS NULL AND sr.department_id IS NULL
                          AND datetime(sr.valid_from)<=CURRENT_TIMESTAMP
                          AND (sr.valid_until IS NULL OR datetime(sr.valid_until)>CURRENT_TIMESTAMP))
                )""",
             "division_id, customer_id, enquiry_id, prepared_by_id, approved_by_id"),
            ("core_salesorder", "core_salesorder_scope_insert", "core_salesorder_scope_update",
             """(NEW.quotation_id IS NOT NULL AND NOT EXISTS (
                    SELECT 1 FROM core_quotation q WHERE q.id=NEW.quotation_id
                    AND q.division_id=NEW.division_id AND q.customer_id=NEW.customer_id))
                OR (
                    NOT EXISTS (SELECT 1 FROM core_staffdivision sd
                        WHERE sd.staff_id=NEW.created_by_id AND sd.division_id=NEW.division_id)
                    AND NOT EXISTS (SELECT 1 FROM core_staffrole sr
                        JOIN core_role r ON r.id=sr.role_id
                        WHERE sr.staff_id=NEW.created_by_id
                          AND r.code IN ('founder','super_admin')
                          AND sr.division_id IS NULL AND sr.department_id IS NULL
                          AND datetime(sr.valid_from)<=CURRENT_TIMESTAMP
                          AND (sr.valid_until IS NULL OR datetime(sr.valid_until)>CURRENT_TIMESTAMP))
                )""",
             "division_id, customer_id, quotation_id, created_by_id"),
        ]
        for table, insert_name, update_name, invalid, columns in guards:
            schema_editor.execute(
                f"CREATE TRIGGER {insert_name} BEFORE INSERT ON {table} "
                f"WHEN {invalid} BEGIN SELECT RAISE(ABORT, 'Quotation or sales order division relationship is invalid'); END"
            )
            schema_editor.execute(
                f"CREATE TRIGGER {update_name} BEFORE UPDATE OF {columns} ON {table} "
                f"WHEN {invalid} BEGIN SELECT RAISE(ABORT, 'Quotation or sales order division relationship is invalid'); END"
            )
    elif schema_editor.connection.vendor == "postgresql":
        for table, trigger, columns in (
            ("core_quotation", "core_quotation_scope_guard", "division_id, customer_id, enquiry_id, prepared_by_id, approved_by_id"),
            ("core_salesorder", "core_salesorder_scope_guard", "division_id, customer_id, quotation_id, created_by_id"),
        ):
            schema_editor.execute(
                f"CREATE TRIGGER {trigger} BEFORE INSERT OR UPDATE OF {columns} ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION core_guard_commercial_scope()"
            )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0069_sitevisit_decided_at_sitevisit_decided_by"),
    ]

    operations = [
        migrations.RunPython(drop_commercial_guards, reverse_code=restore_commercial_guards),
        migrations.AddField(
            model_name="quotation",
            name="site_visit",
            field=models.OneToOneField(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="quotation", to="core.sitevisit",
            ),
        ),
        migrations.RunPython(restore_commercial_guards, reverse_code=drop_commercial_guards),
    ]
