from decimal import Decimal

from django.db.models import Sum

from .inventory_models import StockMovement
from .machine_models import MachineOperation
from .models import WorkTimeEntry
from .job_costing_models import JobCostAdjustment, JobCostEstimate, JobCostClosure


def calculate_job_cost(job):
    movement_types = [
        StockMovement.MovementType.JOB_ISSUE, StockMovement.MovementType.RETURN,
        StockMovement.MovementType.OFFCUT_RETURN, StockMovement.MovementType.OFFCUT_ISSUE,
        StockMovement.MovementType.REVERSAL,
    ]
    movements = list(StockMovement.objects.filter(job_card=job, movement_type__in=movement_types).exclude(reversal_of__movement_type=StockMovement.MovementType.WASTAGE))
    wastage_rows = list(StockMovement.objects.filter(
        job_card=job,
        movement_type=StockMovement.MovementType.WASTAGE,
        reversal_of__isnull=True,
        reversed_by__isnull=True,
    ).select_related("source_issue"))
    material_cost = Decimal("0")
    wastage_cost = Decimal("0")
    missing_material_rates = []
    for movement in movements:
        if movement.unit_rate is None:
            missing_material_rates.append(str(movement.pk))
            continue
        value = movement.quantity * movement.unit_rate
        material_cost += value if movement.direction == StockMovement.Direction.OUT else -value
    for movement in wastage_rows:
        if movement.unit_rate is None or movement.source_issue_id is None:
            missing_material_rates.append(str(movement.pk))
            continue
        wastage_cost += movement.quantity * movement.unit_rate
    # Wastage is a cost allocation within issued material, not a second material issue.
    material_cost -= wastage_cost


    machine_rows = list(MachineOperation.objects.filter(job_card=job))
    machine_cost = sum((row.total_cost for row in machine_rows), Decimal("0"))
    machine_cost_by_type = {"laser_cutting": Decimal("0"), "laser_engraving": Decimal("0"), "cnc": Decimal("0"), "machine": Decimal("0")}
    for row in machine_rows:
        category = {
            MachineOperation.OperationType.LASER_CUTTING: "laser_cutting",
            MachineOperation.OperationType.LASER_ENGRAVING: "laser_engraving",
            MachineOperation.OperationType.CNC: "cnc",
        }.get(row.operation_type, "machine")
        machine_cost_by_type[category] += row.total_cost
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
    estimates = list(JobCostEstimate.objects.filter(job_card=job).select_related("created_by"))
    latest_revision = max((row.revision for row in estimates), default=0)
    active_estimates = [row for row in estimates if row.revision == latest_revision]
    estimate_total = sum((row.amount for row in active_estimates), Decimal("0"))
    estimate_by_type = {}
    for row in active_estimates:
        estimate_by_type[row.cost_type] = estimate_by_type.get(row.cost_type, Decimal("0")) + row.amount
    adjustment_total = sum((row.amount for row in adjustments), Decimal("0"))
    closure = JobCostClosure.objects.filter(job_card=job).select_related("closed_by").first()
    material_reconciliation = []
    for line in job.material_lines.select_related("source_issue").all():
        issue = line.source_issue if line.source_issue_id else None
        if issue is None:
            continue
        wastage_qty = StockMovement.objects.filter(
            source_issue=issue, movement_type=StockMovement.MovementType.WASTAGE,
            reversal_of__isnull=True, reversed_by__isnull=True,
        ).aggregate(total=Sum("quantity"))["total"] or Decimal("0")
        offcut_qty = StockMovement.objects.filter(
            source_issue=issue, movement_type=StockMovement.MovementType.OFFCUT_RETURN,
            reversal_of__isnull=True, reversed_by__isnull=True,
        ).aggregate(total=Sum("quantity"))["total"] or Decimal("0")
        if line.actual_quantity is None:
            status = "awaiting_actual"
            remaining = None
        else:
            remaining = issue.quantity - line.actual_quantity - wastage_qty - offcut_qty
            status = "over_allocated" if remaining < 0 else ("balanced" if remaining == 0 else "remaining")
        material_reconciliation.append({
            "material_line_id": str(line.pk),
            "source_issue_id": str(issue.pk),
            "status": status,
            "issued_quantity": issue.quantity,
            "actual_quantity": line.actual_quantity,
            "wastage_quantity": wastage_qty,
            "reusable_offcut_quantity": offcut_qty,
            "unallocated_quantity": remaining,
        })
    incomplete_material_reconciliation = [
        row for row in material_reconciliation if row["status"] != "balanced"
    ]
    source_timestamps = [row.created_at for row in movements]
    source_timestamps += [row.created_at for row in wastage_rows]
    source_timestamps += [row.performed_at for row in machine_rows]
    source_timestamps += [row.updated_at for row in work_rows]
    source_timestamps += [row.created_at for row in adjustments]
    source_timestamps += [row.updated_at for row in job.material_lines.all()]
    latest_source_change = max(source_timestamps, default=None)
    closure_current = bool(closure and (latest_source_change is None or closure.created_at >= latest_source_change))
    complete = closure_current and not missing_material_rates and not missing_labour_rates and open_timers == 0 and not incomplete_material_reconciliation
    known_total = material_cost + wastage_cost + machine_cost + labour_cost + adjustment_total
    actual_by_type = {"material": material_cost, "wastage": wastage_cost, "labour": labour_cost, **machine_cost_by_type}
    for row in adjustments:
        actual_by_type[row.cost_type] = actual_by_type.get(row.cost_type, Decimal("0")) + row.amount
    variance = known_total - estimate_total if complete and active_estimates else None
    variance_by_type = None
    if complete and active_estimates:
        variance_categories = set(estimate_by_type) | set(actual_by_type)
        variance_by_type = {
            key: actual_by_type.get(key, Decimal("0")) - estimate_by_type.get(key, Decimal("0"))
            for key in sorted(variance_categories)
        }
    over_estimate = bool(variance is not None and variance > 0)
    return {
        "material_cost": material_cost,
        "wastage_cost": wastage_cost,
        "machine_cost": machine_cost,
        "labour_cost": labour_cost if not missing_labour_rates else None,
        "labour_hours": labour_hours,
        "additional_cost": adjustment_total,
        "estimate_revision": latest_revision or None,
        "estimated_cost": estimate_total if active_estimates else None,
        "estimated_cost_by_type": estimate_by_type,
        "actual_cost_by_type": actual_by_type if complete else None,
        "cost_variance": variance,
        "cost_variance_by_type": variance_by_type,
        "over_estimate": over_estimate,
        "cost_variance_status": "available" if variance is not None else ("estimate_missing" if not active_estimates else "actual_cost_incomplete"),
        "estimates": active_estimates,
        "known_cost_subtotal": known_total,
        "actual_cost": known_total if complete else None,
        "complete": complete,
        "closure": closure,
        "closure_current": closure_current,
        "movement_count": len(movements) + len(wastage_rows),
        "wastage_movement_count": len(wastage_rows),
        "machine_operation_count": len(machine_rows),
        "work_time_entry_count": len(work_rows),
        "open_timers": open_timers,
        "missing_material_rate_count": len(missing_material_rates),
        "missing_labour_rate_count": len(missing_labour_rates),
        "material_reconciliation": material_reconciliation,
        "incomplete_material_reconciliation": incomplete_material_reconciliation,
        "adjustments": adjustments,
    }
