from django.db import migrations


def install_insert_guards(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        schema_editor.execute("""
            CREATE TRIGGER core_goodsreceiptline_posted_insert
            BEFORE INSERT ON core_goodsreceiptline
            WHEN (SELECT status FROM core_goodsreceiptnote WHERE id = NEW.goods_receipt_id) = 'posted'
            BEGIN SELECT RAISE(ABORT, 'Cannot add lines to a posted goods receipt'); END
        """)
        schema_editor.execute("""
            CREATE TRIGGER core_purchaserequestline_submitted_insert
            BEFORE INSERT ON core_purchaserequestline
            WHEN (SELECT status FROM core_purchaserequest WHERE id = NEW.purchase_request_id) != 'draft'
            BEGIN SELECT RAISE(ABORT, 'Cannot add lines to a submitted purchase request'); END
        """)
    elif schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("""
            CREATE OR REPLACE FUNCTION core_guard_grn_line_insert()
            RETURNS trigger AS $$
            DECLARE parent_status varchar(12);
            BEGIN
                SELECT status INTO parent_status FROM core_goodsreceiptnote WHERE id = NEW.goods_receipt_id;
                IF parent_status = 'posted' THEN
                    RAISE EXCEPTION 'Cannot add lines to a posted goods receipt';
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
        """)
        schema_editor.execute("""
            CREATE TRIGGER core_goodsreceiptline_posted_insert
            BEFORE INSERT ON core_goodsreceiptline
            FOR EACH ROW EXECUTE FUNCTION core_guard_grn_line_insert()
        """)
        schema_editor.execute("""
            CREATE OR REPLACE FUNCTION core_guard_purchase_request_line_insert()
            RETURNS trigger AS $$
            DECLARE parent_status varchar(24);
            BEGIN
                SELECT status INTO parent_status FROM core_purchaserequest WHERE id = NEW.purchase_request_id;
                IF parent_status <> 'draft' THEN
                    RAISE EXCEPTION 'Cannot add lines to a submitted purchase request';
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
        """)
        schema_editor.execute("""
            CREATE TRIGGER core_purchaserequestline_submitted_insert
            BEFORE INSERT ON core_purchaserequestline
            FOR EACH ROW EXECUTE FUNCTION core_guard_purchase_request_line_insert()
        """)


def remove_insert_guards(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        schema_editor.execute("DROP TRIGGER IF EXISTS core_goodsreceiptline_posted_insert")
        schema_editor.execute("DROP TRIGGER IF EXISTS core_purchaserequestline_submitted_insert")
    elif schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("DROP TRIGGER IF EXISTS core_goodsreceiptline_posted_insert ON core_goodsreceiptline")
        schema_editor.execute("DROP TRIGGER IF EXISTS core_purchaserequestline_submitted_insert ON core_purchaserequestline")
        schema_editor.execute("DROP FUNCTION IF EXISTS core_guard_grn_line_insert()")
        schema_editor.execute("DROP FUNCTION IF EXISTS core_guard_purchase_request_line_insert()")


class Migration(migrations.Migration):
    dependencies = [("core", "0038_purchasing_ledger_immutability")]
    operations = [migrations.RunPython(install_insert_guards, reverse_code=remove_insert_guards)]
