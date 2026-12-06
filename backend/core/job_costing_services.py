from decimal import Decimal

from .inventory_models import StockMovement
from .machine_models import MachineOperation
from .models import WorkTimeEntry
from .job_costing_models import JobCostAdjustment


def calculate_job_cost(job):
    movement_types = [
        StockMovement.MovementType.JOB_ISSUE, StockMovement.MovementType.RETURN,
        StockMovement.MovementType.OFFCUT_RETURN, StockMovement.MovementType.OFFCUT_ISSUE,
        StockMovement.MovementType.WASTAGE, StockMovement.MovementType.REVERSAL,
    ]
    movements = list(StockMovement.objects.filter(job_card=job, movement_type__in=movement_types))
    material_cost = Decimal("0")
    missing_material_rates = []
    for movement in movements:
        if movement.unit_rate is None:
            missing_material_rates.append(str(movement.pk))
            continue
        value = movement.quantity * movement.unit_rate
        material_cost += value if movement.direction == StockMovement.Direction.OUT else -value

    machine_rows = list(MachineOperation.objects.filter(job_card=job))
    machine_cost = sum((row.total_cost for row in machine_rows), Decimal("0"))
    work_rows = list(WorkTimeEntry.objects.filter(job_card=job, ended_at__isnull=False))
    open_timers = WorkTimeEntry.objects.filter(job_card=job, ended_at__isnull=True).count()
    labour_hours = sum(
        (Decimal(str(row.duration_seconds or 0)) / Decimal("3600") for row in work_rows),
        Decimal("0"),
    )
    labour_cost = Decimal("0")
    missing_labour_rates = []
    for row in work_rows:
        if row.labour_cost_snapshot is None:
            missing_labour_rates.append(str(row.pk))
        else:
            labour_cost += row.labour_cost_snapshot

    adjustments = list(JobCostAdjustment.objects.filter(job_card=job).select_related("created_by"))
    adjustment_total = sum((row.amount for row in adjustments), Decimal("0"))
    complete = not missing_material_rates and not missing_labour_rates and open_timers == 0
    known_total = material_cost + machine_cost + labour_cost + adjustment_total
    return {
        "material_cost": material_cost,
        "machine_cost": machine_cost,
        "labour_cost": labour_cost if not missing_labour_rates else None,
        "labour_hours": labour_hours,
        "additional_cost": adjustment_total,
        "known_cost_subtotal": known_total,
        "actual_cost": known_total if complete else None,
        "complete": complete,
        "movement_count": len(movements),
        "machine_operation_count": len(machine_rows),
        "work_time_entry_count": len(work_rows),
        "open_timers": open_timers,
        "missing_material_rate_count": len(missing_material_rates),
        "missing_labour_rate_count": len(missing_labour_rates),
        "adjustments": adjustments,
    }
