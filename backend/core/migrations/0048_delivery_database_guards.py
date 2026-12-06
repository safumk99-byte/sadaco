from django.db import migrations


def install_guards(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        schema_editor.execute("""
            CREATE TRIGGER core_deliveryevent_immutable_update
            BEFORE UPDATE ON core_deliveryevent
            BEGIN SELECT RAISE(ABORT, 'Delivery event history is immutable'); END
        """)
        schema_editor.execute("""
            CREATE TRIGGER core_deliveryevent_immutable_delete
            BEFORE DELETE ON core_deliveryevent
            BEGIN SELECT RAISE(ABORT, 'Delivery event history cannot be deleted'); END
        """)
        schema_editor.execute("""
            CREATE TRIGGER core_deliveryjob_transition_guard
            BEFORE UPDATE ON core_deliveryjob
            WHEN NOT (
                (OLD.status = 'ready' AND NEW.status = 'scheduled') OR
                (OLD.status = 'scheduled' AND NEW.status = 'out_for_delivery') OR
                (OLD.status = 'out_for_delivery' AND NEW.status = 'delivered') OR
                (OLD.status = 'delivered' AND NEW.status IN ('installation_pending','installation_completed')) OR
                (OLD.status = 'installation_pending' AND NEW.status = 'installation_completed') OR
                (OLD.status = NEW.status)
            )
            BEGIN SELECT RAISE(ABORT, 'Invalid delivery status transition'); END
        """)
        schema_editor.execute("""
            CREATE TRIGGER core_deliveryjob_identity_guard
            BEFORE UPDATE ON core_deliveryjob
            WHEN OLD.status != 'ready' AND (
                OLD.division_id != NEW.division_id OR OLD.sales_order_id != NEW.sales_order_id OR
                OLD.job_card_id != NEW.job_card_id OR OLD.delivery_address != NEW.delivery_address OR
                OLD.contact_name != NEW.contact_name OR OLD.contact_phone != NEW.contact_phone OR
                OLD.installation_required != NEW.installation_required
            )
            BEGIN SELECT RAISE(ABORT, 'Delivery destination and identity are immutable after scheduling'); END
        """)
    elif schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("""
            CREATE OR REPLACE FUNCTION core_guard_delivery_job_update()
            RETURNS trigger AS $$
            BEGIN
                IF NOT (
                    (OLD.status = 'ready' AND NEW.status = 'scheduled') OR
                    (OLD.status = 'scheduled' AND NEW.status = 'out_for_delivery') OR
                    (OLD.status = 'out_for_delivery' AND NEW.status = 'delivered') OR
                    (OLD.status = 'delivered' AND NEW.status IN ('installation_pending','installation_completed')) OR
                    (OLD.status = 'installation_pending' AND NEW.status = 'installation_completed') OR
                    (OLD.status = NEW.status)
                ) THEN
                    RAISE EXCEPTION 'Invalid delivery status transition';
                END IF;
                IF OLD.status <> 'ready' AND (
                    OLD.division_id IS DISTINCT FROM NEW.division_id OR
                    OLD.sales_order_id IS DISTINCT FROM NEW.sales_order_id OR
                    OLD.job_card_id IS DISTINCT FROM NEW.job_card_id OR
                    OLD.delivery_address IS DISTINCT FROM NEW.delivery_address OR
                    OLD.contact_name IS DISTINCT FROM NEW.contact_name OR
                    OLD.contact_phone IS DISTINCT FROM NEW.contact_phone OR
                    OLD.installation_required IS DISTINCT FROM NEW.installation_required
                ) THEN
                    RAISE EXCEPTION 'Delivery destination and identity are immutable after scheduling';
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
        """)
        schema_editor.execute("""
            CREATE TRIGGER core_deliveryjob_transition_guard
            BEFORE UPDATE ON core_deliveryjob
            FOR EACH ROW EXECUTE FUNCTION core_guard_delivery_job_update()
        """)
        schema_editor.execute("""
            CREATE OR REPLACE FUNCTION core_prevent_delivery_event_mutation()
            RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'Delivery event history is immutable';
            END;
            $$ LANGUAGE plpgsql;
        """)
        schema_editor.execute("""
            CREATE TRIGGER core_deliveryevent_immutable
            BEFORE UPDATE OR DELETE ON core_deliveryevent
            FOR EACH ROW EXECUTE FUNCTION core_prevent_delivery_event_mutation()
        """)


def remove_guards(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        for name in ("core_deliveryevent_immutable_update","core_deliveryevent_immutable_delete",
            "core_deliveryjob_transition_guard","core_deliveryjob_identity_guard"):
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {name}")
    elif schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("DROP TRIGGER IF EXISTS core_deliveryjob_transition_guard ON core_deliveryjob")
        schema_editor.execute("DROP TRIGGER IF EXISTS core_deliveryevent_immutable ON core_deliveryevent")
        schema_editor.execute("DROP FUNCTION IF EXISTS core_guard_delivery_job_update()")
        schema_editor.execute("DROP FUNCTION IF EXISTS core_prevent_delivery_event_mutation()")


class Migration(migrations.Migration):
    dependencies = [("core", "0047_delivery_permission")]
    operations = [migrations.RunPython(install_guards, reverse_code=remove_guards)]
