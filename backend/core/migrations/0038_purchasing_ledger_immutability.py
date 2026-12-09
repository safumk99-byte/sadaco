from django.db import migrations


TABLES = (
    "core_purchaseorderline",
    "core_supplierinvoice",
    "core_supplierpayment",
)


def install_guards(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    if vendor == "sqlite":
        for table in TABLES:
            schema_editor.execute(
                f"CREATE TRIGGER {table}_immutable_update BEFORE UPDATE ON {table} "
                "BEGIN SELECT RAISE(ABORT, 'Purchasing financial history is immutable'); END"
            )
            schema_editor.execute(
                f"CREATE TRIGGER {table}_immutable_delete BEFORE DELETE ON {table} "
                "BEGIN SELECT RAISE(ABORT, 'Purchasing financial history cannot be deleted'); END"
            )
        schema_editor.execute("""
            CREATE TRIGGER core_goodsreceiptnote_posted_update
            BEFORE UPDATE ON core_goodsreceiptnote WHEN OLD.status = 'posted'
            BEGIN SELECT RAISE(ABORT, 'Posted goods receipt notes are immutable'); END
        """)
        schema_editor.execute("""
            CREATE TRIGGER core_goodsreceiptnote_posted_delete
            BEFORE DELETE ON core_goodsreceiptnote WHEN OLD.status = 'posted'
            BEGIN SELECT RAISE(ABORT, 'Posted goods receipt notes cannot be deleted'); END
        """)
        for operation in ("UPDATE", "DELETE"):
            schema_editor.execute(f"""
                CREATE TRIGGER core_goodsreceiptline_posted_{operation.lower()}
                BEFORE {operation} ON core_goodsreceiptline
                WHEN (SELECT status FROM core_goodsreceiptnote WHERE id = OLD.goods_receipt_id) = 'posted'
                BEGIN SELECT RAISE(ABORT, 'Lines of posted goods receipts are immutable'); END
            """)
            schema_editor.execute(f"""
                CREATE TRIGGER core_purchaserequestline_submitted_{operation.lower()}
                BEFORE {operation} ON core_purchaserequestline
                WHEN (SELECT status FROM core_purchaserequest WHERE id = OLD.purchase_request_id) != 'draft'
                BEGIN SELECT RAISE(ABORT, 'Submitted purchase request lines are immutable'); END
            """)
    elif vendor == "postgresql":
        schema_editor.execute("""
            CREATE OR REPLACE FUNCTION core_prevent_purchasing_financial_mutation()
            RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'Purchasing financial history is immutable';
            END;
            $$ LANGUAGE plpgsql;
        """)
        for table in TABLES:
            schema_editor.execute(
                f"CREATE TRIGGER {table}_immutable BEFORE UPDATE OR DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION core_prevent_purchasing_financial_mutation()"
            )
        schema_editor.execute("""
            CREATE OR REPLACE FUNCTION core_guard_posted_grn()
            RETURNS trigger AS $$
            BEGIN
                IF OLD.status = 'posted' THEN
                    RAISE EXCEPTION 'Posted goods receipt notes are immutable';
                END IF;
                IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
        """)
        schema_editor.execute("""
            CREATE TRIGGER core_goodsreceiptnote_posted_immutable
            BEFORE UPDATE OR DELETE ON core_goodsreceiptnote
            FOR EACH ROW EXECUTE FUNCTION core_guard_posted_grn()
        """)
        schema_editor.execute("""
            CREATE OR REPLACE FUNCTION core_guard_posted_grn_line()
            RETURNS trigger AS $$
            DECLARE parent_status varchar(12);
            BEGIN
                SELECT status INTO parent_status FROM core_goodsreceiptnote WHERE id = OLD.goods_receipt_id;
                IF parent_status = 'posted' THEN
                    RAISE EXCEPTION 'Lines of posted goods receipts are immutable';
                END IF;
                IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
        """)
        schema_editor.execute("""
            CREATE TRIGGER core_goodsreceiptline_posted_immutable
            BEFORE UPDATE OR DELETE ON core_goodsreceiptline
            FOR EACH ROW EXECUTE FUNCTION core_guard_posted_grn_line()
        """)
        schema_editor.execute("""
            CREATE OR REPLACE FUNCTION core_guard_submitted_purchase_request_line()
            RETURNS trigger AS $$
            DECLARE parent_status varchar(24);
            BEGIN
                SELECT status INTO parent_status FROM core_purchaserequest WHERE id = OLD.purchase_request_id;
                IF parent_status <> 'draft' THEN
                    RAISE EXCEPTION 'Submitted purchase request lines are immutable';
                END IF;
                IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
        """)
        schema_editor.execute("""
            CREATE TRIGGER core_purchaserequestline_submitted_immutable
            BEFORE UPDATE OR DELETE ON core_purchaserequestline
            FOR EACH ROW EXECUTE FUNCTION core_guard_submitted_purchase_request_line()
        """)


def remove_guards(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    if vendor == "sqlite":
        for table in TABLES:
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {table}_immutable_update")
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {table}_immutable_delete")
        for name in (
            "core_goodsreceiptnote_posted_update", "core_goodsreceiptnote_posted_delete",
            "core_goodsreceiptline_posted_update", "core_goodsreceiptline_posted_delete",
            "core_purchaserequestline_submitted_update", "core_purchaserequestline_submitted_delete",
        ):
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {name}")
    elif vendor == "postgresql":
        for table in TABLES:
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {table}_immutable ON {table}")
        schema_editor.execute("DROP TRIGGER IF EXISTS core_goodsreceiptnote_posted_immutable ON core_goodsreceiptnote")
        schema_editor.execute("DROP TRIGGER IF EXISTS core_goodsreceiptline_posted_immutable ON core_goodsreceiptline")
        schema_editor.execute("DROP TRIGGER IF EXISTS core_purchaserequestline_submitted_immutable ON core_purchaserequestline")
        for fn in (
            "core_prevent_purchasing_financial_mutation",
            "core_guard_posted_grn",
            "core_guard_posted_grn_line",
            "core_guard_submitted_purchase_request_line",
        ):
            schema_editor.execute(f"DROP FUNCTION IF EXISTS {fn}()")


class Migration(migrations.Migration):
    dependencies = [("core", "0037_purchasing_permissions")]
    operations = [migrations.RunPython(install_guards, reverse_code=remove_guards)]
