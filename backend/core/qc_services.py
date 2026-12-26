from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import AuditEvent, JobCard, ProductionStage, StaffProfile, StoredFile, staff_has_division_access
from .permissions import has_permission, is_founder
from .qc_models import QC_CHECKLIST_CODES, QCInspection


@transaction.atomic
def record_qc_inspection(*, job_card_id, checklist_results, defects, actor,
    remarks="", evidence_file_id=None, reinspection_of_id=None, inspected_at=None):
    job = JobCard.objects.select_for_update().filter(pk=job_card_id).first()
    if job is None:
        raise ValidationError({"job_card": "Select a valid job card."})
    if not (is_founder(actor) or has_permission(
        actor, "production.qc.inspect", division_id=job.division_id,
        department_id=job.department_id,
    )):
        raise ValidationError({"permission": "You cannot inspect jobs in this division."})
    if not isinstance(checklist_results, dict) or set(checklist_results) != QC_CHECKLIST_CODES:
        raise ValidationError({"checklist_results": "Complete every QC checklist item."})
    for code, item in checklist_results.items():
        if not isinstance(item, dict) or item.get("result") not in {"passed", "failed", "not_applicable"}:
            raise ValidationError({"checklist_results": f"Choose a valid result for {code}."})
        if item.get("result") == "not_applicable" and not str(item.get("reason", "")).strip():
            raise ValidationError({"checklist_results": f"Enter a reason for not applying {code}."})
    if not isinstance(defects, list):
        raise ValidationError({"defects": "Defects must be a list."})

    normalized_defects = []
    for index, defect in enumerate(defects):
        if not isinstance(defect, dict):
            raise ValidationError({"defects": f"Defect {index + 1} is invalid."})
        if defect.get("checklist_item") not in QC_CHECKLIST_CODES:
            raise ValidationError({"defects": f"Defect {index + 1} must reference a checklist item."})
        if defect.get("severity") not in {"minor", "major", "critical"}:
            raise ValidationError({"defects": f"Defect {index + 1} must have a valid severity."})
        if not str(defect.get("defect_type", "")).strip() or not str(defect.get("description", "")).strip():
            raise ValidationError({"defects": f"Defect {index + 1} needs a type and description."})
        stage_id = defect.get("rework_stage")
        stage = ProductionStage.objects.filter(pk=stage_id, job_card=job).first() if stage_id else None
        if stage is None:
            raise ValidationError({"defects": f"Defect {index + 1} must be assigned to a stage in this job."})
        assigned_id = defect.get("assigned_to")
        assigned = StaffProfile.objects.filter(pk=assigned_id).first() if assigned_id else None
        if assigned_id and (assigned is None or not staff_has_division_access(assigned.pk, job.division_id)):
            raise ValidationError({"defects": f"Defect {index + 1} assignee must belong to the job division."})
        normalized_defects.append({
            "checklist_item": defect["checklist_item"],
            "defect_type": str(defect["defect_type"]).strip(),
            "severity": defect["severity"],
            "description": str(defect["description"]).strip(),
            "rework_stage": str(stage.pk),
            "rework_stage_name": stage.stage_name,
            "assigned_to": str(assigned.pk) if assigned else None,
            "assigned_to_name": assigned.display_name if assigned else None,
        })

    if not evidence_file_id:
        raise ValidationError({"evidence_file": "Upload inspection photo or evidence before saving the QC inspection."})
    evidence = StoredFile.objects.filter(pk=evidence_file_id, uploaded_by=actor).first()
    if evidence is None:
        raise ValidationError({"evidence_file": "Select a file uploaded by the current inspector."})

    latest_inspection = QCInspection.objects.select_for_update().filter(job_card=job).order_by("-inspection_number").first()
    previous = None
    if latest_inspection is None and reinspection_of_id:
        raise ValidationError({"reinspection_of": "The first inspection cannot reference an earlier inspection."})
    if latest_inspection and latest_inspection.status == QCInspection.Status.PASSED:
        raise ValidationError({"job_card": "This job has already passed its latest QC inspection."})
    if latest_inspection and not reinspection_of_id:
        raise ValidationError({"reinspection_of": "Re-inspection must reference the latest failed or rework-required inspection."})
    if reinspection_of_id:
        previous = QCInspection.objects.select_for_update().filter(pk=reinspection_of_id, job_card=job).first()
        if previous is None or previous.status == QCInspection.Status.PASSED:
            raise ValidationError({"reinspection_of": "Select a previous failed or rework-required inspection for this job."})
        if latest_inspection is None or latest_inspection.pk != previous.pk:
            raise ValidationError({"reinspection_of": "Only the latest failed inspection can be re-inspected."})
        pending_stage_ids = {
            defect.get("rework_stage")
            for defect in previous.defects
            if defect.get("rework_stage")
        }
        pending_stages = ProductionStage.objects.select_for_update().filter(
            job_card=job, pk__in=pending_stage_ids
        ).exclude(status=ProductionStage.Status.COMPLETED)
        if pending_stages.exists():
            raise ValidationError({
                "reinspection_of": "Complete every assigned production rework stage before re-inspection."
            })

    latest_number = latest_inspection.inspection_number if latest_inspection else 0
    failed_items = [code for code, result in checklist_results.items() if result["result"] == "failed"]
    defect_items = {defect.get("checklist_item") for defect in normalized_defects}
    missing_defects = sorted(set(failed_items) - defect_items)
    unrelated_defects = sorted(defect_items - set(failed_items))
    if missing_defects:
        raise ValidationError({
            "defects": f"Record a production rework defect for every failed checklist item: {', '.join(missing_defects)}."
        })
    if unrelated_defects:
        raise ValidationError({
            "defects": f"Defects must reference checklist items marked failed: {', '.join(unrelated_defects)}."
        })
    if normalized_defects:
        status = QCInspection.Status.REWORK_REQUIRED
    elif failed_items:
        status = QCInspection.Status.FAILED
    else:
        status = QCInspection.Status.PASSED

    inspection = QCInspection.objects.create(
        division=job.division, job_card=job, inspection_number=latest_number + 1,
        status=status, checklist_results=checklist_results, defects=normalized_defects,
        inspector=actor, inspected_at=inspected_at or timezone.now(), remarks=remarks,
        evidence_file=evidence, reinspection_of=previous,
    )

    qc_stage = ProductionStage.objects.select_for_update().filter(job_card=job, stage_code="final-assembly-qc").first()
    if qc_stage:
        if status == QCInspection.Status.PASSED:
            qc_stage.status = ProductionStage.Status.COMPLETED
            qc_stage.actual_completion = inspection.inspected_at
            qc_stage.remarks = f"QC passed at inspection {inspection.inspection_number}."
            qc_stage.save()
        else:
            qc_stage.status = ProductionStage.Status.REWORK
            qc_stage.remarks = f"QC {status}: inspection {inspection.inspection_number}. {remarks}".strip()
            qc_stage.save()

    for defect in normalized_defects:
        stage = ProductionStage.objects.select_for_update().get(pk=defect["rework_stage"])
        stage.status = ProductionStage.Status.REWORK
        if defect["assigned_to"]:
            stage.assigned_to_id = defect["assigned_to"]
        stage.remarks = f"QC rework: {defect['defect_type']} ({defect['severity']}). {defect['description']}"
        stage.save()
        AuditEvent.objects.create(actor=actor, entity_type="ProductionStage", entity_id=stage.pk,
            action="qc_rework_assigned", after_data={"job_card_id": str(job.pk),
            "inspection_id": str(inspection.pk), "defect": defect})

    AuditEvent.objects.create(actor=actor, entity_type="QCInspection", entity_id=inspection.pk,
        action="inspection_recorded", after_data={"division_id": str(job.division_id),
        "job_card_id": str(job.pk), "inspection_number": inspection.inspection_number,
        "status": inspection.status, "failed_items": failed_items,
        "defect_count": len(normalized_defects), "reinspection_of": str(previous.pk) if previous else None})
    return inspection
