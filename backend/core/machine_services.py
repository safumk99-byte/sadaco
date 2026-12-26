from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .machine_models import MachineOperation, MachineRate
from .models import AuditEvent, Division
from .permissions import is_founder, has_permission


SUPPLIED_MACHINE_RATES = [
    ("LASER-CUTTING-MIN", MachineRate.MachineType.LASER_CUTTING, "", "", "minute", "20"),
    ("LASER-ENGRAVING-MIN", MachineRate.MachineType.LASER_ENGRAVING, "", "", "minute", "25"),
    ("CNC-MULTY-WOOD-5MM", MachineRate.MachineType.CNC, "Multy Wood", "5 mm", "sq_ft", "50"),
    ("CNC-MULTY-WOOD-6MM", MachineRate.MachineType.CNC, "Multy Wood", "6 mm", "sq_ft", "50"),
    ("CNC-MULTY-WOOD-8MM", MachineRate.MachineType.CNC, "Multy Wood", "8 mm", "sq_ft", "60"),
]


@transaction.atomic
def seed_supplied_machine_rates(*, division_id, actor):
    if not is_founder(actor):
        raise ValidationError({"permission": "Only the Founder can load the supplied machine rates."})
    division = Division.objects.select_for_update().filter(pk=division_id, is_active=True).first()
    if division is None:
        raise ValidationError({"division": "Select an active division."})
    effective_date = timezone.localdate()
    created, existing = 0, 0
    for code, machine_type, material, thickness, unit, amount in SUPPLIED_MACHINE_RATES:
        rate, was_created = MachineRate.objects.get_or_create(
            division=division, rate_code=code, effective_from=effective_date,
            defaults={
                "machine_type": machine_type, "material_name": material,
                "thickness_specification": thickness, "unit": unit,
                "rate": Decimal(amount), "source_reference": "SADACO Final Requirements v2",
                "notes": "Founder-seeded supplied rate. Future changes require a new effective-dated entry.",
                "created_by": actor,
            },
        )
        if was_created:
            created += 1
            AuditEvent.objects.create(actor=actor, entity_type="MachineRate", entity_id=rate.pk,
                action="seeded_from_srs", after_data={"division_id": str(division.pk),
                "rate_code": code, "machine_type": machine_type, "rate": amount,
                "unit": unit, "effective_from": effective_date.isoformat(),
                "source": "SADACO Final Requirements v2"})
        else:
            existing += 1
    return {"division_id": str(division.pk), "created_rates": created,
        "existing_rates": existing, "effective_from": effective_date.isoformat()}


@transaction.atomic
def record_machine_operation(*, job_card_id, operation_type, duration_minutes=None,
    area_sq_ft=None, quantity=Decimal("1"), material_name="", thickness_specification="", description="", performed_by=None,
    performed_at=None, notes="", actor):
    from .models import JobCard

    job = JobCard.objects.select_for_update().filter(pk=job_card_id).first()
    if job is None:
        raise ValidationError({"job_card": "Select a valid job card."})
    if not (is_founder(actor) or has_permission(
        actor, "production.machine.record", division_id=job.division_id,
        department_id=job.department_id,
    )):
        raise ValidationError({"permission": "You cannot record machine operations for this division."})
    for field, value in (
        ("duration_minutes", duration_minutes),
        ("area_sq_ft", area_sq_ft),
        ("quantity", quantity),
    ):
        if value is not None:
            try:
                numeric_value = Decimal(str(value))
            except Exception:
                raise ValidationError({field: "Enter a valid number."})
            if not numeric_value.is_finite():
                raise ValidationError({field: "Value must be a finite number."})
            if numeric_value < 0 or (field in {"duration_minutes", "area_sq_ft"} and numeric_value == 0):
                raise ValidationError({field: "Enter a value greater than zero where required; negative values are not allowed."})
    occurred = performed_at or timezone.now()
    effective_date = timezone.localtime(occurred).date()
    rate_query = MachineRate.objects.filter(
        division=job.division, machine_type=operation_type,
        effective_from__lte=effective_date,
    )
    if operation_type == MachineOperation.OperationType.CNC:
        if not material_name or not thickness_specification:
            raise ValidationError({"material_name": "Select the CNC material and thickness before recording cost."})
        rate_query = rate_query.filter(material_name__iexact=material_name.strip(),
            thickness_specification__iexact=thickness_specification.strip())
    rate = rate_query.order_by("-effective_from", "-created_at").first()
    if rate is None:
        raise ValidationError({"rate": "No configured effective machine rate exists for this operation and division."})
    if operation_type in {MachineOperation.OperationType.LASER_CUTTING, MachineOperation.OperationType.LASER_ENGRAVING}:
        basis = duration_minutes
        if basis is None:
            raise ValidationError({"duration_minutes": "Enter actual machine minutes."})
        if area_sq_ft is not None:
            raise ValidationError({"area_sq_ft": "Laser operations are costed by minutes, not area."})
    elif operation_type == MachineOperation.OperationType.CNC:
        basis = area_sq_ft
        if basis is None:
            raise ValidationError({"area_sq_ft": "Enter actual CNC processed area in square feet."})
        if duration_minutes is not None:
            raise ValidationError({"duration_minutes": "CNC rate is based on area, not laser minutes."})
    else:
        basis = quantity
    operation = MachineOperation.objects.create(
        division=job.division, job_card=job, rate=rate, operation_type=operation_type,
        description=description, duration_minutes=duration_minutes, area_sq_ft=area_sq_ft,
        quantity=quantity, material_name_snapshot=rate.material_name, thickness_snapshot=rate.thickness_specification,
        rate_snapshot=Decimal("0"), rate_unit_snapshot=rate.unit,
        total_cost=Decimal("0"), performed_by=performed_by, performed_at=occurred, notes=notes,
    )
    AuditEvent.objects.create(actor=actor, entity_type="MachineOperation", entity_id=operation.pk,
        action="recorded", after_data={"job_card_id": str(job.pk), "job_number": job.job_number,
        "operation_type": operation.operation_type, "rate_code": rate.rate_code,
        "rate_snapshot": str(operation.rate_snapshot), "rate_unit": operation.rate_unit_snapshot,
        "duration_minutes": str(operation.duration_minutes) if operation.duration_minutes is not None else None,
        "area_sq_ft": str(operation.area_sq_ft) if operation.area_sq_ft is not None else None,
        "total_cost": str(operation.total_cost), "performed_at": operation.performed_at.isoformat()})
    return operation
