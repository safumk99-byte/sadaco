from decimal import Decimal
from uuid import UUID
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from core.inventory_models import InventoryMaterial
from core.models import Division, Permission, Role, RolePermission, StaffDivision, StaffProfile, StaffRole
from core.purchasing_models import Supplier

PERMISSIONS = (
    "purchasing.supplier.view", "purchasing.supplier.manage",
    "purchasing.request.view", "purchasing.request.create",
    "purchasing.request.submit", "purchasing.request.approve",
    "purchasing.order.view", "purchasing.order.create",
    "purchasing.invoice.create", "purchasing.receipt.view",
    "purchasing.receipt.create", "purchasing.receipt.post",
    "purchasing.payment.record", "purchasing.finance.view",
    "inventory.material.view", "inventory.material.manage",
    "inventory.stock.view", "inventory.stock.post",
)

class Command(BaseCommand):
    help = "Create isolated fixtures for authenticated live API E2E tests."

    def handle(self, *args, **options):
        User = get_user_model()
        for suffix, division_id in (
            ("a", UUID("00000000-0000-4000-8000-00000000000a")),
            ("b", UUID("00000000-0000-4000-8000-00000000000b")),
        ):
            division, _ = Division.objects.update_or_create(
                id=division_id,
                code=f"live-e2e-{suffix}",
                defaults={
                    "name": f"Live E2E Division {suffix.upper()}",
                    "manager_purchase_limit": Decimal("500.00"),
                    "is_active": True,
                },
            )
            username = f"live-e2e-{suffix}"
            user, _ = User.objects.get_or_create(username=username)
            user.is_active = True
            user.set_password("test-password-123")
            user.save()
            profile, _ = StaffProfile.objects.get_or_create(
                user=user, defaults={"display_name": f"Live E2E Manager {suffix.upper()}"},
            )
            profile.employment_status = StaffProfile.EmploymentStatus.ACTIVE
            profile.save()
            StaffDivision.objects.get_or_create(staff=profile, division=division)
            role, _ = Role.objects.get_or_create(
                code=f"live-e2e-manager-{suffix}",
                defaults={"name": f"Live E2E Manager {suffix.upper()}"},
            )
            StaffRole.objects.get_or_create(staff=profile, role=role, division=division)
            for code in PERMISSIONS:
                permission, _ = Permission.objects.get_or_create(
                    code=code, defaults={"description": code},
                )
                RolePermission.objects.get_or_create(role=role, permission=permission)
            Supplier.objects.get_or_create(
                division=division, supplier_code=f"E2E-SUP-{suffix.upper()}",
                defaults={"name": f"Live E2E Supplier {suffix.upper()}"},
            )
            InventoryMaterial.objects.get_or_create(
                division=division, material_code=f"E2E-MAT-{suffix.upper()}",
                defaults={
                    "name": f"Live E2E Material {suffix.upper()}",
                    "category": "E2E Test", "unit": "piece",
                },
            )
        self.stdout.write(self.style.SUCCESS("Created two division-scoped live E2E fixtures."))
