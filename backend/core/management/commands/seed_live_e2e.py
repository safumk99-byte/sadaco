from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from uuid import UUID

from django.utils import timezone

from core.inventory_models import InventoryMaterial
from core.models import Customer, Department, Division, Permission, Role, RolePermission, SalesOrder, StaffDivision, StaffProfile, StaffRole
from core.purchasing_models import Supplier


class Command(BaseCommand):
    help = "Create deterministic identities and inventory fixtures for non-mocked live Playwright tests."

    def handle(self, *args, **options):
        division_a, _ = Division.objects.get_or_create(
            code="LIVE-E2E-A", defaults={"name": "Live E2E Division A"}
        )
        # Deterministic CI-only limit for the live purchasing workflow fixture.
        division_a.manager_purchase_limit = "500.00"
        division_a.save(update_fields=["manager_purchase_limit"])
        division_b, _ = Division.objects.get_or_create(
            code="LIVE-E2E-B", defaults={"name": "Live E2E Division B"}
        )
        # Isolate gross-profit acceptance from other live tests in division A.
        division_costing, _ = Division.objects.get_or_create(
            code="LIVE-E2E-COSTING",
            defaults={"name": "Live E2E Costing Division"},
        )
        manager_role, _ = Role.objects.get_or_create(
            code="live-e2e-inventory-manager",
            defaults={"name": "Live E2E Inventory Manager"},
        )
        for code in (
            "inventory.material.view",
            "inventory.stock.view",
            "inventory.stock.post",
            "inventory.stock.reverse",
            "purchasing.supplier.view",
            "purchasing.request.view",
            "purchasing.order.view",
            "purchasing.receipt.view",
            "purchasing.request.create",
            "purchasing.request.submit",
            "purchasing.request.approve",
            "purchasing.order.create",
            "purchasing.invoice.create",
            "purchasing.receipt.create",
            "purchasing.receipt.post",
            "purchasing.payment.record",
            "purchasing.finance.view",
            "finance.expense.record",
            "finance.cashbook.view",
        ):
            permission, _ = Permission.objects.get_or_create(
                code=code, defaults={"description": code}
            )
            RolePermission.objects.get_or_create(role=manager_role, permission=permission)

        User = get_user_model()
        manager_user, _ = User.objects.get_or_create(username="live-e2e-manager")
        manager_user.is_active = True
        manager_user.set_password("Live-E2E-Manager-2026!")
        manager_user.save()
        manager, _ = StaffProfile.objects.get_or_create(
            user=manager_user, defaults={"display_name": "Live E2E Manager"}
        )
        StaffDivision.objects.get_or_create(staff=manager, division=division_a)
        StaffRole.objects.get_or_create(
            staff=manager, role=manager_role, division=division_a,
            defaults={"valid_from": timezone.now()},
        )
        # The costing acceptance order belongs to a separate division. Give
        # the same manager an explicit division assignment there so the
        # purchase request is valid without weakening division isolation.
        division_costing.manager_purchase_limit = "500.00"
        division_costing.save(update_fields=["manager_purchase_limit"])
        StaffDivision.objects.get_or_create(staff=manager, division=division_costing)
        StaffRole.objects.get_or_create(
            staff=manager, role=manager_role, division=division_costing,
            defaults={"valid_from": timezone.now()},
        )

        founder_role, _ = Role.objects.get_or_create(code="founder", defaults={"name": "Founder"})
        founder_user, _ = User.objects.get_or_create(username="live-e2e-founder")
        founder_user.is_active = True
        founder_user.set_password("Live-E2E-Founder-2026!")
        founder_user.save()
        founder, _ = StaffProfile.objects.get_or_create(user=founder_user, defaults={"display_name": "Live E2E Founder"})
        StaffDivision.objects.get_or_create(staff=founder, division=division_a)
        # Founder must be an eligible production assignee in the costing division too.
        StaffDivision.objects.get_or_create(staff=founder, division=division_costing)
        StaffRole.objects.get_or_create(staff=founder, role=founder_role, division=None, department=None)

        denied_user, _ = User.objects.get_or_create(username="live-e2e-no-permission")
        denied_user.is_active = True
        denied_user.set_password("Live-E2E-Denied-2026!")
        denied_user.save()
        denied_staff, _ = StaffProfile.objects.get_or_create(
            user=denied_user, defaults={"display_name": "Live E2E No Permission"}
        )
        StaffDivision.objects.get_or_create(staff=denied_staff, division=division_a)

        material_a, _ = InventoryMaterial.objects.get_or_create(
            division=division_a, material_code="LIVE-E2E-MAT-A",
            defaults={
                "id": UUID("11111111-1111-4111-8111-111111111111"),
                "name": "Live E2E Material A",
                "category": "Test",
                "unit": "sheet",
                "minimum_stock": "1",
            },
        )
        material_b, _ = InventoryMaterial.objects.get_or_create(
            division=division_b, material_code="LIVE-E2E-MAT-B",
            defaults={
                "id": UUID("22222222-2222-4222-8222-222222222222"),
                "name": "Live E2E Material B",
                "category": "Test",
                "unit": "sheet",
                "minimum_stock": "1",
            },
        )
        creatives, _ = Department.objects.get_or_create(
            division=division_a, name="Live E2E Creatives"
        )
        cnc, _ = Department.objects.get_or_create(
            division=division_a, name="Live E2E CNC"
        )
        Department.objects.get_or_create(
            division=division_costing, name="Live E2E Costing CNC"
        )
        InventoryMaterial.objects.get_or_create(
            division=division_costing, material_code="LIVE-E2E-COST-MAT",
            defaults={
                "name": "Live E2E Costing Material",
                "category": "Test",
                "unit": "sheet",
                "minimum_stock": "1",
            },
        )
        customer, _ = Customer.objects.get_or_create(
            customer_code="LIVE-E2E-DEPT-CUSTOMER",
            defaults={"display_name": "Live E2E Department Allocation Customer"},
        )
        sales_order, _ = SalesOrder.objects.get_or_create(
            order_number="LIVE-E2E-DEPT-ALLOC",
            defaults={
                "customer": customer,
                "division": division_a,
                "order_date": timezone.localdate(),
                "grand_total": "1000.00",
                "balance_due": "1000.00",
                "created_by": founder,
            },
        )
        costing_order, _ = SalesOrder.objects.get_or_create(
            order_number="LIVE-E2E-COSTING-GP",
            defaults={
                "customer": customer,
                "division": division_costing,
                "order_date": timezone.localdate(),
                "grand_total": "1000.00",
                "balance_due": "1000.00",
                "created_by": founder,
            },
        )

        # Keep the live delivery fixture unpaid and without a credit exception.
        # The authenticated delivery E2E test must prove the Founder approval gate.
        if sales_order.approved_credit:
            sales_order.approved_credit = False
            sales_order.save(update_fields=["approved_credit"])

        Supplier.objects.get_or_create(
            division=division_a,
            supplier_code="LIVE-E2E-SUP",
            defaults={"name": "Live E2E Supplier"},
        )
        supplier, _ = Supplier.objects.get_or_create(
            division=division_costing,
            supplier_code="LIVE-E2E-COST-SUP",
            defaults={"name": "Live E2E Costing Supplier"},
        )
        self.stdout.write(self.style.SUCCESS(
            f"Live E2E fixtures ready: division_a={division_a.pk}, "
            f"division_b={division_b.pk}, material_a={material_a.pk}, material_b={material_b.pk}, "
            f"supplier={supplier.pk}, sales_order={sales_order.pk}, " f"departments={creatives.pk}/{cnc.pk}"
        ))
