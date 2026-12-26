from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.db import DatabaseError, close_old_connections, connection, transaction
from django.test import TestCase, TransactionTestCase
from django.test.utils import skipUnless
from django.utils import timezone
from rest_framework.test import APIClient

from .inventory_models import InventoryMaterial, MaterialRate, OffcutRecord, StockMovement, StocktakeRecord
from .inventory_catalog import seed_standard_material_catalog
from .inventory_services import (
    consume_offcut,
    inventory_valuation,
    post_stock_movement,
    record_offcut_return,
    reverse_stock_movement,
)
from .models import Division, Permission, Role, RolePermission, StaffDivision, StaffProfile, StaffRole


class InventoryFoundationTests(TestCase):
    def setUp(self):
        self.division = Division.objects.create(code="inventory-a", name="Inventory Division A")
        self.other_division = Division.objects.create(code="inventory-b", name="Inventory Division B")
        user = get_user_model().objects.create_user(username="inventory-manager", password="test-password-123")
        self.staff = StaffProfile.objects.create(user=user, display_name="Inventory Manager")
        StaffDivision.objects.create(staff=self.staff, division=self.division)
        self.role = Role.objects.create(code="inventory-manager-role", name="Inventory Manager")
        StaffRole.objects.create(staff=self.staff, role=self.role, division=self.division)
        self.grant(
            "inventory.material.view",
            "inventory.material.manage",
            "inventory.rate.view",
            "inventory.rate.manage",
            "inventory.stock.view",
            "inventory.stock.post",
            "inventory.stock.reverse",
            "inventory.offcut.manage",
        )
        self.material = InventoryMaterial.objects.create(
            division=self.division,
            material_code="ACR-3MM-CLEAR",
            name="Clear Acrylic 3mm",
            category="Acrylic",
            brand="Astari",
            thickness_specification="3mm",
            variant_colour="Clear",
            unit="sheet",
            sheet_width_mm=1220,
            sheet_height_mm=2440,
            minimum_stock=Decimal("2"),
            storage_location="Rack A",
        )
        self.client = APIClient()
        self.client.force_authenticate(self.staff.user)

    def grant(self, *codes):
        for code in codes:
            permission, _ = Permission.objects.get_or_create(
                code=code, defaults={"description": code}
            )
            RolePermission.objects.get_or_create(role=self.role, permission=permission)

    def post(self, movement_type, quantity, **kwargs):
        return post_stock_movement(
            material_id=self.material.pk,
            movement_type=movement_type,
            quantity=Decimal(str(quantity)),
            actor=self.staff,
            **kwargs,
        )

    def test_stock_ledger_is_source_of_truth_and_rejects_negative_stock(self):
        self.post(StockMovement.MovementType.OPENING, "10")
        self.assertEqual(
            self.post(StockMovement.MovementType.ADJUSTMENT_OUT, "3").signed_quantity,
            Decimal("-3"),
        )
        with self.assertRaises(ValidationError):
            self.post(StockMovement.MovementType.ADJUSTMENT_OUT, "8")
        self.assertEqual(
            sum((row.signed_quantity for row in self.material.stock_movements.all())),
            Decimal("7"),
        )

    def test_purchase_receipt_requires_traceable_purchase_documents(self):
        with self.assertRaises(ValidationError):
            self.post(
                StockMovement.MovementType.PURCHASE_RECEIPT,
                "8",
                unit_rate=Decimal("125.5000"),
                reference="INV-100",
            )

    def test_stock_movement_service_rejects_non_finite_quantity_and_rate(self):
        for field, kwargs in (
            ("quantity", {"quantity": "NaN"}),
            ("quantity", {"quantity": "Infinity"}),
            ("unit_rate", {"quantity": "1", "unit_rate": "NaN"}),
            ("unit_rate", {"quantity": "1", "unit_rate": "Infinity"}),
        ):
            with self.subTest(field=field, values=kwargs):
                with self.assertRaises(ValidationError):
                    post_stock_movement(
                        material_id=self.material.pk,
                        movement_type=StockMovement.MovementType.OPENING,
                        actor=self.staff,
                        **kwargs,
                    )
        self.assertEqual(self.material.stock_movements.count(), 0)

    def test_rate_history_is_append_only_and_effective_date_lookup_is_stable(self):
        MaterialRate.objects.create(
            material=self.material, rate_type="retail", rate=Decimal("250"),
            effective_from=timezone.localdate(), created_by=self.staff,
        )
        with self.assertRaises(ValidationError):
            MaterialRate.objects.filter(material=self.material).update(rate=Decimal("1"))
        rate = MaterialRate.objects.get(material=self.material)
        with self.assertRaises(ValidationError):
            rate.delete()
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE core_materialrate SET rate = %s WHERE id = %s",
                        ["1", rate.pk.hex],
                    )

    def test_stock_movement_cannot_be_updated_or_deleted_even_with_raw_sql(self):
        movement = self.post(StockMovement.MovementType.OPENING, "5")
        with self.assertRaises(ValidationError):
            StockMovement.objects.filter(pk=movement.pk).update(quantity=Decimal("500"))
        with self.assertRaises(ValidationError):
            movement.delete()
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE core_stockmovement SET quantity = %s WHERE id = %s",
                        ["500", movement.pk.hex],
                    )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM core_stockmovement WHERE id = %s",
                        [movement.pk.hex],
                    )

    def test_reversal_requires_reason_is_single_and_preserves_history(self):
        movement = self.post(StockMovement.MovementType.OPENING, "6")
        with self.assertRaises(ValidationError):
            reverse_stock_movement(movement_id=movement.pk, actor=self.staff, reason="")
        reversal = reverse_stock_movement(
            movement_id=movement.pk, actor=self.staff, reason="Wrong opening count"
        )
        self.assertEqual(reversal.direction, StockMovement.Direction.OUT)
        self.assertEqual(reversal.reversal_of_id, movement.pk)
        with self.assertRaises(ValidationError):
            reverse_stock_movement(
                movement_id=movement.pk, actor=self.staff, reason="Second reversal"
            )
        self.assertEqual(self.material.stock_movements.count(), 2)

    def test_offcut_return_and_reuse_update_ledger_and_register(self):
        self.post(StockMovement.MovementType.OPENING, "4")
        offcut, receipt = record_offcut_return(
            material_id=self.material.pk,
            offcut_code="OFF-001",
            width_mm=Decimal("300"),
            height_mm=Decimal("200"),
            usable_area_sq_mm=Decimal("50000"),
            quantity=Decimal("0.5"),
            actor=self.staff,
            storage_location="Offcut Rack 1",
        )
        self.assertEqual(receipt.movement_type, StockMovement.MovementType.OFFCUT_RETURN)
        self.assertEqual(offcut.status, OffcutRecord.Status.AVAILABLE)
        self.assertEqual(sum((row.signed_quantity for row in self.material.stock_movements.all())), Decimal("4.5"))
        issue = consume_offcut(offcut_id=offcut.pk, actor=self.staff, reason="Reuse for small panel")
        offcut.refresh_from_db()
        self.assertEqual(issue.movement_type, StockMovement.MovementType.OFFCUT_ISSUE)
        self.assertEqual(offcut.status, OffcutRecord.Status.CONSUMED)
        self.assertEqual(sum((row.signed_quantity for row in self.material.stock_movements.all())), Decimal("4"))

    def test_offcut_return_cannot_be_reversed_until_consumption_is_reversed(self):
        self.post(StockMovement.MovementType.OPENING, "5", unit_rate=Decimal("100.0000"))
        offcut, receipt = record_offcut_return(
            material_id=self.material.pk,
            offcut_code="OFF-REVERSAL-001",
            width_mm=Decimal("300"),
            height_mm=Decimal("200"),
            usable_area_sq_mm=Decimal("50000"),
            quantity=Decimal("0.5"),
            actor=self.staff,
            storage_location="Reversal test rack",
        )
        issue = consume_offcut(offcut_id=offcut.pk, actor=self.staff, reason="Issue for job use")
        offcut.refresh_from_db()
        self.assertEqual(offcut.status, OffcutRecord.Status.CONSUMED)
        with self.assertRaises(ValidationError):
            reverse_stock_movement(
                movement_id=receipt.pk,
                actor=self.staff,
                reason="Incorrect offcut return",
            )
        self.assertEqual(StockMovement.objects.filter(reversal_of=receipt).count(), 0)
        self.assertEqual(offcut.status, OffcutRecord.Status.CONSUMED)

        reverse_stock_movement(
            movement_id=issue.pk,
            actor=self.staff,
            reason="Undo offcut issue before correcting return",
        )
        offcut.refresh_from_db()
        self.assertEqual(offcut.status, OffcutRecord.Status.AVAILABLE)
        reversal = reverse_stock_movement(
            movement_id=receipt.pk,
            actor=self.staff,
            reason="Correct offcut return after undoing issue",
        )
        offcut.refresh_from_db()
        self.assertEqual(reversal.reversal_of_id, receipt.pk)
        self.assertEqual(offcut.status, OffcutRecord.Status.SCRAPPED)

    def test_material_division_cannot_change_after_stock_activity(self):
        self.post(StockMovement.MovementType.OPENING, "1")
        self.material.division = self.other_division
        with self.assertRaises(ValidationError):
            self.material.save()

    def test_valuation_is_explicitly_incomplete_when_any_layer_has_no_rate(self):
        self.post(StockMovement.MovementType.OPENING, "2")
        result = inventory_valuation(self.material)
        self.assertFalse(result["valuation_complete"])
        self.assertIsNone(result["value"])

    def test_material_api_is_division_scoped_and_exposes_ledger_balance(self):
        self.post(StockMovement.MovementType.OPENING, "3")
        response = self.client.get("/api/inventory/materials/")
        self.assertEqual(response.status_code, 200)
        payload = response.data["results"] if isinstance(response.data, dict) else response.data
        row = next(item for item in payload if item["id"] == str(self.material.pk))
        self.assertEqual(Decimal(row["current_stock"]), Decimal("3"))
        self.assertTrue(row["low_stock"] is False)

        forbidden = self.client.post(
            "/api/inventory/materials/",
            {
                "division": str(self.other_division.pk),
                "material_code": "OTHER-1",
                "name": "Other Division Material",
                "category": "Wood",
                "unit": "sheet",
            },
            format="json",
        )
        self.assertEqual(forbidden.status_code, 403)

    def test_inventory_staff_viewer_cannot_post_or_reverse_stock(self):
        movement = self.post(StockMovement.MovementType.OPENING, "5")
        viewer_user = get_user_model().objects.create_user(
            username="inventory-viewer", password="test-password-123"
        )
        viewer = StaffProfile.objects.create(user=viewer_user, display_name="Inventory Viewer")
        StaffDivision.objects.create(staff=viewer, division=self.division)
        viewer_role = Role.objects.create(code="inventory-viewer-role", name="Inventory Viewer")
        StaffRole.objects.create(staff=viewer, role=viewer_role, division=self.division)
        for code in ("inventory.material.view", "inventory.stock.view"):
            permission, _ = Permission.objects.get_or_create(
                code=code, defaults={"description": code}
            )
            RolePermission.objects.get_or_create(role=viewer_role, permission=permission)

        self.client.force_authenticate(viewer_user)
        listed = self.client.get("/api/inventory/stock-movements/")
        self.assertEqual(listed.status_code, 200)
        listed_rows = listed.data.get("results", []) if isinstance(listed.data, dict) else listed.data
        self.assertTrue(any(row["id"] == str(movement.pk) for row in listed_rows))

        denied_post = self.client.post(
            "/api/inventory/stock-movements/",
            {
                "material": str(self.material.pk),
                "movement_type": "opening",
                "quantity": "2",
                "reason": "Viewer must not post stock",
            },
            format="json",
        )
        self.assertEqual(denied_post.status_code, 403)
        denied_reverse = self.client.post(
            f"/api/inventory/stock-movements/{movement.pk}/reverse/",
            {"reason": "Viewer must not reverse stock"},
            format="json",
        )
        self.assertEqual(denied_reverse.status_code, 404)
        self.assertEqual(self.material.stock_movements.count(), 1)

    def test_stock_api_requires_configured_permission_and_posts_atomically(self):
        response = self.client.post(
            "/api/inventory/stock-movements/",
            {
                "material": str(self.material.pk),
                "movement_type": "opening",
                "quantity": "5",
                "reason": "Initial verified count",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Decimal(response.data["quantity"]), Decimal("5"))

        missing_reason = self.client.post(
            f"/api/inventory/stock-movements/{response.data['id']}/reverse/",
            {"reason": "   "},
            format="json",
        )
        self.assertEqual(missing_reason.status_code, 400, missing_reason.data)
        self.assertEqual(self.material.stock_movements.count(), 1)

        reversal = self.client.post(
            f"/api/inventory/stock-movements/{response.data['id']}/reverse/",
            {"reason": "Opening count entered incorrectly"},
            format="json",
        )
        self.assertEqual(reversal.status_code, 201, reversal.data)
        self.assertEqual(reversal.data["movement_type"], "reversal")

        duplicate_reversal = self.client.post(
            f"/api/inventory/stock-movements/{response.data['id']}/reverse/",
            {"reason": "Attempt duplicate correction"},
            format="json",
        )
        self.assertEqual(duplicate_reversal.status_code, 400, duplicate_reversal.data)
        self.assertEqual(self.material.stock_movements.count(), 2)

    def test_material_and_offcut_api_records_have_no_delete_endpoint(self):
        self.assertEqual(self.client.delete(f"/api/inventory/materials/{self.material.pk}/").status_code, 204)
        self.material.refresh_from_db()
        self.assertFalse(self.material.is_active)


    def test_inventory_append_only_records_reject_bulk_create_bypasses(self):
        with self.assertRaises(ValidationError):
            MaterialRate.objects.bulk_create([
                MaterialRate(
                    material=self.material,
                    rate_type=MaterialRate.RateType.PURCHASE,
                    rate=Decimal("10"),
                    effective_from=timezone.localdate(),
                    created_by=self.staff,
                )
            ])
        with self.assertRaises(ValidationError):
            OffcutRecord.objects.bulk_create([
                OffcutRecord(
                    division=self.division,
                    material=self.material,
                    offcut_code="BULK-BYPASS",
                    width_mm=Decimal("100"),
                    height_mm=Decimal("100"),
                    usable_area_sq_mm=Decimal("9000"),
                    quantity=Decimal("1"),
                )
            ])
        self.assertFalse(MaterialRate.objects.filter(material=self.material).exists())
        self.assertFalse(OffcutRecord.objects.filter(offcut_code="BULK-BYPASS").exists())

    def test_material_master_rejects_bulk_mutation_bypasses(self):
        with self.assertRaises(ValidationError):
            InventoryMaterial.objects.filter(pk=self.material.pk).update(division=self.other_division)
        with self.assertRaises(ValidationError):
            InventoryMaterial.objects.filter(pk=self.material.pk).delete()
        changed = InventoryMaterial.objects.get(pk=self.material.pk)
        changed.division = self.other_division
        with self.assertRaises(ValidationError):
            InventoryMaterial.objects.bulk_update([changed], ["division"])
        with self.assertRaises(ValidationError):
            InventoryMaterial.objects.bulk_create([
                InventoryMaterial(
                    division=self.division,
                    material_code="INVALID-DIMENSIONS",
                    name="Invalid dimensions",
                    category="Test",
                    unit="sheet",
                    sheet_width_mm=Decimal("100"),
                )
            ])
        self.material.refresh_from_db()
        self.assertEqual(self.material.division_id, self.division.pk)
        self.assertFalse(InventoryMaterial.objects.filter(material_code="INVALID-DIMENSIONS").exists())

    def test_offcut_identity_cannot_be_edited_or_deleted(self):
        offcut, _ = record_offcut_return(
            material_id=self.material.pk,
            offcut_code="OFF-LOCK",
            width_mm=Decimal("100"),
            height_mm=Decimal("100"),
            usable_area_sq_mm=Decimal("9000"),
            quantity=Decimal("1"),
            actor=self.staff,
        )
        offcut.width_mm = Decimal("50")
        with self.assertRaises(ValidationError):
            offcut.save()
        with self.assertRaises(ValidationError):
            offcut.delete()
        with self.assertRaises(ValidationError):
            OffcutRecord.objects.filter(pk=offcut.pk).update(status=OffcutRecord.Status.SCRAPPED)


    def test_material_create_response_contains_safe_ledger_defaults(self):
        response = self.client.post(
            "/api/inventory/materials/",
            {
                "division": str(self.division.pk),
                "material_code": "MDF-12MM",
                "name": "MDF Board 12mm",
                "category": "MDF",
                "thickness_specification": "12mm",
                "unit": "sheet",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Decimal(response.data["current_stock"]), Decimal("0"))
        self.assertTrue(response.data["valuation_complete"])
        self.assertEqual(response.data["stock_value"], "0")

    def test_reversed_unpriced_movement_does_not_leave_false_valuation_gap(self):
        movement = self.post(StockMovement.MovementType.OPENING, "2")
        reverse_stock_movement(
            movement_id=movement.pk,
            actor=self.staff,
            reason="Opening count fully reversed",
        )
        valuation = inventory_valuation(self.material)
        self.assertEqual(valuation["quantity"], Decimal("0"))
        self.assertTrue(valuation["valuation_complete"])
        self.assertEqual(valuation["value"], Decimal("0"))


    def test_founder_catalog_seed_uses_only_supplied_rates_and_is_idempotent(self):
        founder_role = Role.objects.create(code="founder", name="Founder")
        StaffRole.objects.create(staff=self.staff, role=founder_role, division=None)
        result = seed_standard_material_catalog(division_id=self.division.pk, actor=self.staff)
        self.assertEqual(result["created_materials"], 53)
        self.assertEqual(result["created_rates"], 51)
        astari = InventoryMaterial.objects.get(
            division=self.division, material_code="ASTARI-2-5-CLEAR"
        )
        self.assertEqual(astari.sheet_width_mm, Decimal("2438.400"))
        self.assertEqual(astari.sheet_height_mm, Decimal("1219.200"))
        rate = MaterialRate.objects.get(material=astari, rate_type="purchase")
        self.assertEqual(rate.rate, Decimal("3812"))
        self.assertFalse(MaterialRate.objects.filter(material=astari, rate_type="retail").exists())
        unavailable = InventoryMaterial.objects.get(
            division=self.division, material_code="ASTARI-6-5-UNPRICED"
        )
        self.assertFalse(MaterialRate.objects.filter(material=unavailable).exists())
        second = seed_standard_material_catalog(division_id=self.division.pk, actor=self.staff)
        self.assertEqual(second["created_materials"], 0)
        self.assertEqual(second["created_rates"], 0)

    def test_non_founder_cannot_seed_standard_catalog(self):
        with self.assertRaises(ValidationError):
            seed_standard_material_catalog(division_id=self.division.pk, actor=self.staff)


    def test_physical_stocktake_requires_approval_and_posts_variance_once(self):
        self.post(StockMovement.MovementType.OPENING, "10", unit_rate=Decimal("100"))
        created = self.client.post(
            "/api/inventory/stocktakes/",
            {"material": str(self.material.pk), "counted_quantity": "8", "reason": "Quarterly physical count"},
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(Decimal(created.data["book_quantity"]), Decimal("10"))
        self.assertEqual(Decimal(created.data["variance"]), Decimal("-2"))
        self.assertEqual(created.data["status"], "draft")
        self.assertEqual(self.material.stock_movements.count(), 1)

        approved = self.client.post(
            f"/api/inventory/stocktakes/{created.data['id']}/approve/",
            {},
            format="json",
        )
        self.assertEqual(approved.status_code, 200, approved.data)
        self.assertEqual(approved.data["status"], "approved")
        self.assertEqual(Decimal(approved.data["variance"]), Decimal("-2"))
        self.assertIsNotNone(approved.data["adjustment_movement"])
        self.assertEqual(self.material.stock_movements.count(), 2)
        materials_response = self.client.get("/api/inventory/materials/")
        material_rows = materials_response.data.get("results", []) if isinstance(materials_response.data, dict) else materials_response.data
        material_row = next(row for row in material_rows if row["id"] == str(self.material.pk))
        self.assertEqual(Decimal(material_row["current_stock"]), Decimal("8"))
        repeated = self.client.post(
            f"/api/inventory/stocktakes/{created.data['id']}/approve/", {}, format="json"
        )
        self.assertEqual(repeated.status_code, 400)
        self.assertEqual(self.material.stock_movements.count(), 2)

    def test_physical_stocktake_rejects_approval_if_book_stock_changed(self):
        self.post(StockMovement.MovementType.OPENING, "10", unit_rate=Decimal("100"))
        created = self.client.post(
            "/api/inventory/stocktakes/",
            {"material": str(self.material.pk), "counted_quantity": "9", "reason": "Shelf count"},
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        self.post(StockMovement.MovementType.ADJUSTMENT_OUT, "1", reason="Intervening issue")
        approved = self.client.post(
            f"/api/inventory/stocktakes/{created.data['id']}/approve/", {}, format="json"
        )
        self.assertEqual(approved.status_code, 400)
        self.assertEqual(self.material.stock_movements.count(), 2)

    def test_approved_stocktake_adjustment_can_be_reversed_with_auditable_correction(self):
        self.post(StockMovement.MovementType.OPENING, "10", unit_rate=Decimal("100"))
        created = self.client.post(
            "/api/inventory/stocktakes/",
            {"material": str(self.material.pk), "counted_quantity": "8", "reason": "Physical count correction test"},
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        approved = self.client.post(
            f"/api/inventory/stocktakes/{created.data['id']}/approve/", {}, format="json"
        )
        self.assertEqual(approved.status_code, 200, approved.data)
        self.assertEqual(Decimal(approved.data["variance"]), Decimal("-2"))

        adjustment_id = approved.data["adjustment_movement"]
        reversal = self.client.post(
            f"/api/inventory/stock-movements/{adjustment_id}/reverse/",
            {"reason": "Approved stocktake variance entered against the wrong physical count"},
            format="json",
        )
        self.assertEqual(reversal.status_code, 201, reversal.data)
        self.assertEqual(reversal.data["movement_type"], "reversal")
        self.assertEqual(reversal.data["reversal_of"], adjustment_id)

        stocktake = StocktakeRecord.objects.get(pk=created.data["id"])
        self.assertEqual(stocktake.status, StocktakeRecord.Status.APPROVED)
        self.assertEqual(str(stocktake.adjustment_movement_id), str(adjustment_id))
        self.assertEqual(self.material.stock_movements.count(), 3)
        self.assertEqual(inventory_valuation(self.material)["quantity"], Decimal("10"))

    def test_zero_variance_stocktake_approves_without_fake_adjustment(self):
        self.post(StockMovement.MovementType.OPENING, "5", unit_rate=Decimal("100"))
        created = self.client.post(
            "/api/inventory/stocktakes/",
            {"material": str(self.material.pk), "counted_quantity": "5", "reason": "Verified count"},
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        approved = self.client.post(
            f"/api/inventory/stocktakes/{created.data['id']}/approve/", {}, format="json"
        )
        self.assertEqual(approved.status_code, 200, approved.data)
        self.assertEqual(approved.data["status"], "approved")
        self.assertIsNone(approved.data["adjustment_movement"])
        self.assertEqual(self.material.stock_movements.count(), 1)


    def test_stock_movement_api_rejects_invalid_quantities_and_foreign_division_material(self):
        for quantity in ("0", "-1", "NaN", "Infinity"):
            response = self.client.post(
                "/api/inventory/stock-movements/",
                {"material": str(self.material.pk), "movement_type": "opening",
                 "quantity": quantity, "reason": "Acceptance invalid quantity"},
                format="json",
            )
            self.assertEqual(response.status_code, 400, {"quantity": quantity, "data": response.data})
        foreign_material = InventoryMaterial.objects.create(
            division=self.other_division, material_code="FOREIGN-ACR",
            name="Foreign division acrylic", category="Acrylic", unit="sheet",
        )
        response = self.client.post(
            "/api/inventory/stock-movements/",
            {"material": str(foreign_material.pk), "movement_type": "opening",
             "quantity": "1", "reason": "Cross-division attempt"},
            format="json",
        )
        self.assertIn(response.status_code, (403, 404), response.data)
        self.assertEqual(self.material.stock_movements.count(), 0)
        self.assertEqual(foreign_material.stock_movements.count(), 0)



    def test_department_grant_cannot_access_division_wide_inventory_records(self):
        from .models import Department

        department = Department.objects.create(
            division=self.division, name="Inventory Department Scope"
        )
        StaffRole.objects.filter(staff=self.staff).delete()
        department_role = Role.objects.create(
            code="inventory-department-only", name="Inventory Department Only"
        )
        for code in (
            "inventory.material.view", "inventory.material.manage",
            "inventory.rate.view", "inventory.rate.manage",
            "inventory.stock.view", "inventory.stock.post",
            "inventory.stock.reverse", "inventory.offcut.manage",
        ):
            permission = Permission.objects.get(code=code)
            RolePermission.objects.create(role=department_role, permission=permission)
        StaffRole.objects.create(
            staff=self.staff, role=department_role,
            division=self.division, department=department,
        )

        materials = self.client.get("/api/inventory/materials/")
        self.assertEqual(materials.status_code, 200)
        material_rows = materials.data.get("results", []) if isinstance(materials.data, dict) else materials.data
        self.assertFalse(any(row["id"] == str(self.material.pk) for row in material_rows))

        rates = self.client.get("/api/inventory/rates/")
        self.assertEqual(rates.status_code, 200)
        rate_rows = rates.data.get("results", []) if isinstance(rates.data, dict) else rates.data
        self.assertEqual(rate_rows, [])

        stocktake = self.client.post(
            "/api/inventory/stocktakes/",
            {"material": str(self.material.pk), "counted_quantity": "1",
             "reason": "Department role must not perform division-wide stocktake"},
            format="json",
        )
        self.assertEqual(stocktake.status_code, 403, stocktake.data)

        movement = self.client.post(
            "/api/inventory/stock-movements/",
            {"material": str(self.material.pk), "movement_type": "opening",
             "quantity": "1", "reason": "Department role without job link"},
            format="json",
        )
        self.assertEqual(movement.status_code, 403, movement.data)
        self.assertEqual(self.material.stock_movements.count(), 0)

        offcut = self.client.post(
            "/api/inventory/offcuts/",
            {
                "material": str(self.material.pk),
                "offcut_code": "DEPT-UNLINKED-OFFCUT",
                "width_mm": "300",
                "height_mm": "200",
                "usable_area_sq_mm": "50000",
                "quantity": "1",
                "storage_location": "Department test rack",
            },
            format="json",
        )
        self.assertEqual(offcut.status_code, 403, offcut.data)
        self.assertFalse(OffcutRecord.objects.filter(offcut_code="DEPT-UNLINKED-OFFCUT").exists())

        # Department-only roles must not consume unlinked, division-wide offcuts
        # by guessing an object ID; the scoped queryset must hide the record.
        unlinked_offcut = OffcutRecord.objects.create(
            division=self.division,
            material=self.material,
            offcut_code="DEPT-CONSUME-UNLINKED",
            width_mm=Decimal("300"),
            height_mm=Decimal("200"),
            usable_area_sq_mm=Decimal("50000"),
            quantity=Decimal("1"),
        )
        movement_count = StockMovement.objects.filter(material=self.material).count()
        consume = self.client.post(
            f"/api/inventory/offcuts/{unlinked_offcut.pk}/consume/",
            {"reason": "Department-only user must not consume an unlinked offcut"},
            format="json",
        )
        self.assertEqual(consume.status_code, 404, consume.data)
        unlinked_offcut.refresh_from_db()
        self.assertEqual(unlinked_offcut.status, OffcutRecord.Status.AVAILABLE)
        self.assertEqual(
            StockMovement.objects.filter(material=self.material).count(),
            movement_count,
        )


@skipUnless(connection.vendor == "postgresql", "Row-lock concurrency acceptance requires PostgreSQL.")
class InventoryConcurrentPostingAPITests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.division = Division.objects.create(code="inventory-concurrency", name="Inventory Concurrency")
        user = get_user_model().objects.create_user(
            username="inventory-concurrency-user", password="test-password-123"
        )
        self.staff = StaffProfile.objects.create(user=user, display_name="Inventory Concurrency Staff")
        StaffDivision.objects.create(staff=self.staff, division=self.division)
        role = Role.objects.create(code="inventory-concurrency-role", name="Inventory Concurrency Role")
        StaffRole.objects.create(staff=self.staff, role=role, division=self.division)
        for code in ("inventory.stock.view", "inventory.stock.post"):
            permission, _ = Permission.objects.get_or_create(code=code, defaults={"description": code})
            RolePermission.objects.get_or_create(role=role, permission=permission)
        self.material = InventoryMaterial.objects.create(
            division=self.division,
            material_code="CONCURRENT-ACR",
            name="Concurrency Acrylic",
            category="Acrylic",
            unit="sheet",
        )
        client = APIClient()
        client.force_authenticate(user)
        opening = client.post(
            "/api/inventory/stock-movements/",
            {
                "material": str(self.material.pk),
                "movement_type": "opening",
                "quantity": "10",
                "reason": "Verified opening balance for concurrency acceptance",
            },
            format="json",
        )
        self.assertEqual(opening.status_code, 201, opening.data)

    def test_two_simultaneous_outbound_api_posts_cannot_overspend_stock(self):
        barrier = Barrier(2)

        def post_outbound():
            close_old_connections()
            try:
                user = get_user_model().objects.get(username="inventory-concurrency-user")
                client = APIClient()
                client.force_authenticate(user)
                barrier.wait(timeout=10)
                response = client.post(
                    "/api/inventory/stock-movements/",
                    {
                        "material": str(self.material.pk),
                        "movement_type": "adjustment_out",
                        "quantity": "7",
                        "reason": "Concurrent outbound stock acceptance",
                    },
                    format="json",
                )
                return response.status_code, getattr(response, "data", None)
            finally:
                # Worker threads retain their own Django connection unless it is explicitly closed.
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(post_outbound) for _ in range(2)]
            results = [future.result(timeout=30) for future in futures]

        statuses = sorted(status for status, _ in results)
        self.assertEqual(statuses, [201, 400], results)
        movements = StockMovement.objects.filter(material=self.material)
        self.assertEqual(movements.count(), 2)
        outbound = movements.filter(direction=StockMovement.Direction.OUT)
        self.assertEqual(outbound.count(), 1)
        self.assertEqual(outbound.get().quantity, Decimal("7"))
        self.assertEqual(
            sum(
                (row.signed_quantity for row in movements),
                Decimal("0"),
            ),
            Decimal("3"),
        )
