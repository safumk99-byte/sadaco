from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .machine_schedule_models import MachineAsset, MachineSchedule
from .models import AuditEvent, DesignRevision, Division, JobCard, ProductionStage, StaffProfile, StoredFile
from .permissions import has_permission, is_founder


def _require_machine_access(actor, division_id):
    if not (is_founder(actor) or has_permission(actor, "production.machine.record", division_id=division_id)):
        raise ValidationError({"permission": "You do not have machine access for this division."})


@transaction.atomic
def create_machine_asset(*, division_id, asset_code, name, machine_type, actor, location="", notes=""):
    if not is_founder(actor):
        raise ValidationError({"permission": "Only the Founder can register machines."})
    division = Division.objects.select_for_update().filter(pk=division_id, is_active=True).first()
    if division is None:
        raise ValidationError({"division": "Select an active division."})
    asset = MachineAsset.objects.create(
        division=division, asset_code=asset_code, name=name,
        machine_type=machine_type, location=location, notes=notes,
    )
    AuditEvent.objects.create(
        actor=actor, entity_type="MachineAsset", entity_id=asset.pk, action="registered",
        after_data={"division_id": str(division.pk), "asset_code": asset.asset_code,
                    "name": asset.name, "machine_type": asset.machine_type},
    )
    return asset


@transaction.atomic
def create_machine_schedule(*, machine_id, job_card_id, production_stage_id,
    cutting_file_id, assigned_to_id, scheduled_start, scheduled_end, actor, notes=""):
    machine = MachineAsset.objects.select_for_update().filter(pk=machine_id).first()
    if machine is None or not machine.is_active:
        raise ValidationError({"machine": "Select an active registered machine."})
    _require_machine_access(actor, machine.division_id)
    if machine.status != MachineAsset.Status.ACTIVE:
        raise ValidationError({"machine": "Machine is not available for scheduling."})
    job = JobCard.objects.select_for_update().filter(pk=job_card_id, division_id=machine.division_id).first()
    if job is None:
        raise ValidationError({"job_card": "Select a job card in the machine division."})
    stage = ProductionStage.objects.filter(pk=production_stage_id, job_card=job).first()
    if stage is None:
        raise ValidationError({"production_stage": "Select a production stage belonging to this job."})
    if stage.stage_code not in {"acrylic-laser-cutting", "wood-cnc-cutting"}:
        raise ValidationError({"production_stage": "Machine schedules can only target Laser or CNC production stages."})
    revision = DesignRevision.objects.filter(pk=job.approved_design_revision_id, status="approved").first()
    if revision is None or revision.locked_at is None:
        raise ValidationError({"approved_design_revision": "Job must have a locked, approved design."})
    cutting_file = StoredFile.objects.filter(pk=cutting_file_id, design_revisions=revision).first()
    if cutting_file is None:
        raise ValidationError({"cutting_file": "Select a file attached to the job's approved design revision."})
    operator = StaffProfile.objects.filter(pk=assigned_to_id, employment_status="active").first()
    if operator is None:
        raise ValidationError({"assigned_to": "Select an active machine operator."})
    from .models import staff_has_division_access
    if not staff_has_division_access(operator.pk, machine.division_id):
        raise ValidationError({"assigned_to": "Operator must belong to the machine division or be a global Founder."})
    if scheduled_end <= scheduled_start:
        raise ValidationError({"scheduled_end": "Scheduled end must be later than scheduled start."})
    conflict = MachineSchedule.objects.select_for_update().filter(
        machine=machine,
        status__in=[MachineSchedule.Status.SCHEDULED, MachineSchedule.Status.IN_PROGRESS, MachineSchedule.Status.ON_HOLD],
        scheduled_start__lt=scheduled_end,
        scheduled_end__gt=scheduled_start,
    ).exists()
    if conflict:
        raise ValidationError({"scheduled_start": "This machine already has an overlapping active schedule."})
    schedule = MachineSchedule.objects.create(
        machine=machine, job_card=job, production_stage=stage,
        approved_design_revision=revision, cutting_file=cutting_file,
        assigned_to=operator, scheduled_start=scheduled_start,
        scheduled_end=scheduled_end, notes=notes,
    )
    AuditEvent.objects.create(
        actor=actor, entity_type="MachineSchedule", entity_id=schedule.pk, action="scheduled",
        after_data={"machine_id": str(machine.pk), "job_card_id": str(job.pk),
                    "stage_id": str(stage.pk), "operator_id": str(operator.pk),
                    "scheduled_start": scheduled_start.isoformat(),
                    "scheduled_end": scheduled_end.isoformat(),
                    "approved_design_revision_id": str(revision.pk),
                    "cutting_file_id": str(cutting_file.pk)},
    )
    return schedule


@transaction.atomic
def transition_machine_schedule(*, schedule_id, action, actor, downtime_minutes=0,
    downtime_reason="", waste_quantity=None, waste_unit="", waste_reason="",
    completion_evidence_id=None, notes=""):
    schedule = MachineSchedule.objects.select_for_update().select_related("machine", "job_card").filter(pk=schedule_id).first()
    if schedule is None:
        raise ValidationError({"schedule": "Machine schedule not found."})
    _require_machine_access(actor, schedule.machine.division_id)
    before = {"status": schedule.status, "actual_start": schedule.actual_start.isoformat() if schedule.actual_start else None,
              "actual_end": schedule.actual_end.isoformat() if schedule.actual_end else None}
    if action != "complete" and (
        downtime_minutes or downtime_reason.strip() or waste_quantity is not None
        or waste_unit.strip() or waste_reason.strip() or completion_evidence_id
    ):
        raise ValidationError({"action": "Downtime, waste, and completion evidence are only accepted with the complete action."})
    now = timezone.now()
    if action == "start":
        if schedule.status != MachineSchedule.Status.SCHEDULED:
            raise ValidationError({"status": "Only a scheduled machine job can be started."})
        schedule.status = MachineSchedule.Status.IN_PROGRESS
        schedule.actual_start = now
    elif action == "hold":
        if schedule.status != MachineSchedule.Status.IN_PROGRESS:
            raise ValidationError({"status": "Only an in-progress machine job can be put on hold."})
        schedule.status = MachineSchedule.Status.ON_HOLD
    elif action == "resume":
        if schedule.status != MachineSchedule.Status.ON_HOLD:
            raise ValidationError({"status": "Only a held machine job can be resumed."})
        schedule.status = MachineSchedule.Status.IN_PROGRESS
    elif action == "complete":
        if schedule.status not in {MachineSchedule.Status.IN_PROGRESS, MachineSchedule.Status.ON_HOLD}:
            raise ValidationError({"status": "Only an active machine job can be completed."})
        schedule.actual_end = now
        schedule.status = MachineSchedule.Status.COMPLETED
        schedule.downtime_minutes = downtime_minutes
        schedule.downtime_reason = downtime_reason
        schedule.waste_quantity = waste_quantity
        schedule.waste_unit = waste_unit
        schedule.waste_reason = waste_reason
        schedule.notes = notes or schedule.notes
        if completion_evidence_id:
            evidence = StoredFile.objects.filter(pk=completion_evidence_id).select_related("uploaded_by").first()
            if evidence is None:
                raise ValidationError({"completion_evidence": "Select a valid evidence file."})
            from .models import staff_has_division_access
            if not staff_has_division_access(evidence.uploaded_by_id, schedule.machine.division_id):
                raise ValidationError({"completion_evidence": "Evidence must be uploaded by staff with access to the machine division."})
            schedule.completion_evidence = evidence
    elif action == "cancel":
        if schedule.status != MachineSchedule.Status.SCHEDULED:
            raise ValidationError({"status": "Only a scheduled machine job can be cancelled."})
        schedule.status = MachineSchedule.Status.CANCELLED
    else:
        raise ValidationError({"action": "Unsupported machine schedule action."})
    schedule.full_clean()
    schedule.save()
    AuditEvent.objects.create(
        actor=actor, entity_type="MachineSchedule", entity_id=schedule.pk, action=action,
        before_data=before,
        after_data={"status": schedule.status,
                    "actual_start": schedule.actual_start.isoformat() if schedule.actual_start else None,
                    "actual_end": schedule.actual_end.isoformat() if schedule.actual_end else None,
                    "downtime_minutes": schedule.downtime_minutes,
                    "downtime_reason": schedule.downtime_reason,
                    "waste_quantity": str(schedule.waste_quantity) if schedule.waste_quantity is not None else None,
                    "waste_unit": schedule.waste_unit, "waste_reason": schedule.waste_reason,
                    "completion_evidence_id": str(schedule.completion_evidence_id) if schedule.completion_evidence_id else None},
    )
    return schedule
