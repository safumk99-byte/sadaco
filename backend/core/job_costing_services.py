from decimal import Decimal

from django.db.models import Sum

from .inventory_models import StockMovement
from .machine_models import MachineOperation
from .models import JobCardMaterialLine, WorkTimeEntry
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
            material_reconciliation.append({
                "material_line_id": str(line.pk),
                "source_issue_id": None,
                "status": "awaiting_issue",
                "issued_quantity": None,
                "actual_quantity": line.actual_quantity,
                "wastage_quantity": Decimal("0"),
                "reusable_offcut_quantity": Decimal("0"),
                "unallocated_quantity": None,
            })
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
    # Every active raw-material JOB_ISSUE must be represented by exactly one
    # JobCardMaterialLine. The OneToOne relation prevents duplicate links, but
    # legacy/directly-created ledger rows can still be unlinked; never close a
    # job cost while any such issue is omitted from physical reconciliation.
    active_job_issues = list(StockMovement.objects.filter(
        job_card=job,
        movement_type=StockMovement.MovementType.JOB_ISSUE,
        reversal_of__isnull=True,
        reversed_by__isnull=True,
    ).order_by("created_at"))
    linked_issue_ids = set(JobCardMaterialLine.objects.filter(
        job_card=job,
        source_issue__in=active_job_issues,
    ).values_list("source_issue_id", flat=True))
    unlinked_job_issues = [
        issue for issue in active_job_issues if issue.pk not in linked_issue_ids
    ]
    for issue in unlinked_job_issues:
        material_reconciliation.append({
            "material_line_id": None,
            "source_issue_id": str(issue.pk),
            "status": "unlinked_issue",
            "issued_quantity": issue.quantity,
            "actual_quantity": None,
            "wastage_quantity": Decimal("0"),
            "reusable_offcut_quantity": Decimal("0"),
            "unallocated_quantity": issue.quantity,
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

    # Section 40 physical dimension comparison. Estimates are aggregated by their
    # declared basis; actuals come only from immutable stock/machine/time records.
    material_lines = list(job.material_lines.select_related("source_issue"))
    def estimate_sum(category, field):
        values = [getattr(row, field) for row in active_estimates
                  if row.cost_type == category and getattr(row, field) is not None]
        return sum(values, Decimal("0")) if values else None

    def estimate_weighted_rate(category, basis_field):
        rows = [row for row in active_estimates
                if row.cost_type == category and row.planned_rate is not None
                and getattr(row, basis_field) is not None and getattr(row, basis_field) > 0]
        basis_total = sum((getattr(row, basis_field) for row in rows), Decimal("0"))
        return (sum((row.planned_rate * getattr(row, basis_field) for row in rows), Decimal("0")) / basis_total) if basis_total else None

    # Never present a partial set of material lines as a job-wide actual.
    # An unset line means the physical reconciliation has not been completed.
    all_material_quantities_recorded = bool(material_lines) and all(
        row.actual_quantity is not None for row in material_lines
    )
    actual_material_quantity = (
        sum((row.actual_quantity for row in material_lines), Decimal("0"))
        if all_material_quantities_recorded else None
    )
    # Section 40 planned dimensions may be entered directly on job material
    # lines or supplied through a reusable costing template (JobCostEstimate).
    # Prefer explicit estimate dimensions when present; otherwise retain the
    # material-line planning values. Never add both representations together.
    estimated_material_quantity = estimate_sum("material", "planned_quantity")
    planned_material_quantity = (
        estimated_material_quantity if estimated_material_quantity is not None
        else sum((row.planned_quantity for row in material_lines), Decimal("0")) if material_lines else None
    )
    all_material_areas_recorded = bool(material_lines) and all(
        row.actual_area_sq_ft is not None for row in material_lines
    )
    actual_material_area = (
        sum((row.actual_area_sq_ft for row in material_lines), Decimal("0"))
        if all_material_areas_recorded else None
    )
    estimated_material_area = estimate_sum("material", "planned_area_sq_ft")
    planned_material_area_values = [row.estimated_area_sq_ft for row in material_lines if row.estimated_area_sq_ft is not None]
    planned_material_area = (
        estimated_material_area if estimated_material_area is not None
        else sum(planned_material_area_values, Decimal("0")) if planned_material_area_values else None
    )
    planned_material_units = [row.planned_unit for row in active_estimates
                              if row.cost_type == "material" and row.planned_quantity is not None and row.planned_unit]
    planned_material_unit = (
        planned_material_units[0] if planned_material_units
        else next((row.unit for row in material_lines if row.unit), "")
    )
    linked_material_rates = [
        (row.actual_quantity, row.source_issue.unit_rate)
        for row in material_lines
        if row.actual_quantity is not None and row.actual_quantity > 0
        and row.source_issue_id and row.source_issue.unit_rate is not None
    ]
    actual_material_rate = None
    positive_actual_lines = [row for row in material_lines if row.actual_quantity is not None and row.actual_quantity > 0]
    if all_material_quantities_recorded and positive_actual_lines and len(linked_material_rates) == len(positive_actual_lines):
        rate_quantity = sum((quantity for quantity, _ in linked_material_rates), Decimal("0"))
        if rate_quantity:
            actual_material_rate = sum((quantity * rate for quantity, rate in linked_material_rates), Decimal("0")) / rate_quantity
    actual_laser_cutting_minutes = sum((row.duration_minutes or Decimal("0") for row in machine_rows if row.operation_type == MachineOperation.OperationType.LASER_CUTTING), Decimal("0"))
    actual_laser_engraving_minutes = sum((row.duration_minutes or Decimal("0") for row in machine_rows if row.operation_type == MachineOperation.OperationType.LASER_ENGRAVING), Decimal("0"))
    actual_cnc_area = sum((row.area_sq_ft or Decimal("0") for row in machine_rows if row.operation_type == MachineOperation.OperationType.CNC), Decimal("0"))
    cnc_cost = machine_cost_by_type["cnc"]
    actual_cnc_rate = (cnc_cost / actual_cnc_area) if actual_cnc_area else None
    actual_labour_rate = (labour_cost / labour_hours) if labour_hours and not missing_labour_rates else None
    actual_wastage_quantity = sum((row.quantity for row in wastage_rows), Decimal("0"))
    actual_offcut_quantity = sum((row.quantity for row in StockMovement.objects.filter(
        job_card=job, movement_type=StockMovement.MovementType.OFFCUT_RETURN,
        reversal_of__isnull=True, reversed_by__isnull=True,
    )), Decimal("0"))
    dimension_comparison = {
        "material": {
            "planned_quantity": planned_material_quantity,
            "planned_unit": planned_material_unit,
            "actual_quantity": actual_material_quantity if material_lines else None,
            "planned_area_sq_ft": planned_material_area,
            "actual_area_sq_ft": actual_material_area if material_lines else None,
            "planned_rate": estimate_weighted_rate("material", "planned_quantity"),
            "actual_rate": actual_material_rate,
        },
        "laser_cutting": {
            "planned_minutes": estimate_sum("laser_cutting", "planned_minutes"),
            "actual_minutes": actual_laser_cutting_minutes,
            "planned_rate": estimate_weighted_rate("laser_cutting", "planned_minutes"),
            "actual_rate": (machine_cost_by_type["laser_cutting"] / actual_laser_cutting_minutes) if actual_laser_cutting_minutes else None,
        },
        "laser_engraving": {
            "planned_minutes": estimate_sum("laser_engraving", "planned_minutes"),
            "actual_minutes": actual_laser_engraving_minutes,
            "planned_rate": estimate_weighted_rate("laser_engraving", "planned_minutes"),
            "actual_rate": (machine_cost_by_type["laser_engraving"] / actual_laser_engraving_minutes) if actual_laser_engraving_minutes else None,
        },
        "cnc": {
            "planned_area_sq_ft": estimate_sum("cnc", "planned_area_sq_ft"),
            "actual_area_sq_ft": actual_cnc_area,
            "planned_rate": estimate_weighted_rate("cnc", "planned_area_sq_ft"),
            "actual_rate": actual_cnc_rate,
        },
        "labour": {
            "planned_hours": estimate_sum("labour", "planned_hours"),
            "actual_hours": labour_hours,
            "planned_rate": estimate_weighted_rate("labour", "planned_hours"),
            "actual_rate": actual_labour_rate,
            "planned_staff": [row.planned_staff.display_name for row in active_estimates if row.cost_type == "labour" and row.planned_staff_id],
            "actual_staff": sorted({row.staff.display_name for row in work_rows}),
        },
        "wastage": {
            "planned_quantity": estimate_sum("wastage", "planned_quantity"),
            "planned_layout_notes": [row.planned_layout_notes for row in active_estimates if row.cost_type == "wastage" and row.planned_layout_notes],
            "actual_unusable_waste_quantity": actual_wastage_quantity,
            "actual_reusable_offcut_quantity": actual_offcut_quantity,
        },
    }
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
        "dimension_comparison": dimension_comparison,
        "incomplete_material_reconciliation": incomplete_material_reconciliation,
        "adjustments": adjustments,
    }
