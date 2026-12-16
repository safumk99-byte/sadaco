from decimal import Decimal
from uuid import UUID
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone
from core.inventory_models import InventoryMaterial
from core.models import (Customer, Department, DesignRecord, DesignRevision, Division, Permission, Role, RolePermission, SalesOrder, StaffDivision, StaffProfile, StaffRole)
from core.services import record_design_approval
from core.purchasing_models import Supplier
from core.machine_models import MachineRate

PERMISSIONS = (
    "purchasing.supplier.view", "purchasing.supplier.manage",
    "purchasing.request.view", "purchasing.request.create",
    "purchasing.request.submit", "purchasing.request.approve",
    "purchasing.order.view", "purchasing.order.create",
    "purchasing.invoice.create", "purchasing.receipt.view",
    "purchasing.receipt.create", "purchasing.receipt.post",
    "purchasing.payment.record", "purchasing.finance.view",
    "inventory.material.view", "inventory.material.manage",
    "inventory.stock.view", "inventory.stock.post", "inventory.rate.manage",
    "design.manage", "production.jobcard.create", "production.jobcard.view",
    "production.stage.view", "production.stage.assign", "production.stage.manage",
    "production.qc.inspect", "production.delivery.manage", "production.machine.record",
    "finance.cashbook.view", "finance.expense.record", "sales_order.view",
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
            # The database-level design approval guard deliberately accepts only
            # the configured manager role (or global Founder/Super Admin) as an
            # approval actor. Keep that production invariant intact in this fixture.
            manager_role, _ = Role.objects.get_or_create(
                code="manager", defaults={"name": "Manager"},
            )
            StaffRole.objects.get_or_create(
                staff=profile, role=manager_role, division=division,
            )
            for code in PERMISSIONS:
                permission, _ = Permission.objects.get_or_create(
                    code=code, defaults={"description": code},
                )
                RolePermission.objects.get_or_create(role=role, permission=permission)
                RolePermission.objects.get_or_create(role=manager_role, permission=permission)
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
            if suffix == "a":
                # These are the exact machine rates supplied in SADACO's final
                # requirements; the fixtures do not introduce assumed pricing.
                MachineRate.objects.get_or_create(
                    division=division, rate_code="LASER-CUTTING-MIN",
                    effective_from=timezone.localdate(),
                    defaults={
                        "machine_type": MachineRate.MachineType.LASER_CUTTING,
                        "unit": "minute", "rate": Decimal("20.0000"),
                        "source_reference": "SADACO Final Requirements v2",
                        "created_by": profile,
                    },
                )
                MachineRate.objects.get_or_create(
                    division=division, rate_code="CNC-MULTY-WOOD-5MM",
                    effective_from=timezone.localdate(),
                    defaults={
                        "machine_type": MachineRate.MachineType.CNC,
                        "material_name": "Multy Wood",
                        "thickness_specification": "5 mm",
                        "unit": "sq_ft", "rate": Decimal("50.0000"),
                        "source_reference": "SADACO Final Requirements v2",
                        "created_by": profile,
                    },
                )
                department, _ = Department.objects.get_or_create(
                    division=division, name="Live E2E Production",
                )
                customer, _ = Customer.objects.get_or_create(
                    customer_code="LIVE-E2E-CUSTOMER",
                    defaults={"display_name": "Live E2E Customer"},
                )
                order, _ = SalesOrder.objects.get_or_create(
                    order_number="LIVE-E2E-SALES-ORDER",
                    defaults={
                        "customer": customer, "division": division, "created_by": profile,
                        "subtotal": Decimal("100.00"), "grand_total": Decimal("100.00"),
                        "balance_due": Decimal("0.00"),
                    },
                )
                design, _ = DesignRecord.objects.get_or_create(
                    sales_order=order, title="Live E2E Approved Design",
                )
                revision, _ = DesignRevision.objects.get_or_create(
                    design_record=design, revision_number=1,
                    defaults={"status": "submitted", "created_by": profile},
                )
                if revision.locked_at is None:
                    record_design_approval(
                        revision_id=revision.pk, reviewer_type="customer",
                        decision="approved", actor=profile,
                    )
                    record_design_approval(
                        revision_id=revision.pk, reviewer_type="manager",
                        decision="approved", actor=profile,
                    )
        self.stdout.write(self.style.SUCCESS("Created two division-scoped live E2E fixtures."))
