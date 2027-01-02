from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import AuditEvent, StaffProfile, StoredFile
from .permissions import has_permission, is_founder
from .site_visit_models import SiteVisit


def _require(actor, code, division_id):
    if not (is_founder(actor) or has_permission(actor, code, division_id=division_id)):
        raise ValidationError({"permission": "You do not have permission for this site visit action."})


@transaction.atomic
def complete_site_visit(*, visit_id, actor, visited_at, measurements, visit_report,
                        wall_space_condition="", lighting_conditions="", viewing_angle="",
                        design_notes="", evidence_file_ids=None):
    visit = SiteVisit.objects.select_for_update().get(pk=visit_id)
    _require(actor, "interior.sitevisit.record", visit.division_id)
    if visit.status != SiteVisit.Status.SCHEDULED:
        raise ValidationError({"status": "Only scheduled visits can be completed."})
    if not isinstance(measurements, dict) or not measurements:
        raise ValidationError({"measurements": "Capture measurements as a non-empty structured object."})
    parsed_visited_at = parse_datetime(str(visited_at)) if visited_at else None
    if parsed_visited_at is None:
        raise ValidationError({"visited_at": "Enter a valid visit date and time."})
    if timezone.is_naive(parsed_visited_at):
        parsed_visited_at = timezone.make_aware(parsed_visited_at)
    if not str(visit_report).strip():
        raise ValidationError({"visit_report": "A site visit report is required."})
    file_ids = list(evidence_file_ids or [])
    if len(file_ids) != len(set(file_ids)):
        raise ValidationError({"evidence_files": "Duplicate evidence files are not allowed."})
    files = list(StoredFile.objects.filter(pk__in=file_ids, uploaded_by=actor))
    if len(files) != len(file_ids):
        raise ValidationError({"evidence_files": "Every evidence file must have been uploaded by the current user."})
    before = visit.status
    visit.visited_at = parsed_visited_at
    visit.measurements = measurements
    visit.visit_report = str(visit_report).strip()
    visit.wall_space_condition = str(wall_space_condition).strip()
    visit.lighting_conditions = str(lighting_conditions).strip()
    visit.viewing_angle = str(viewing_angle).strip()
    visit.design_notes = str(design_notes).strip()
    visit.status = SiteVisit.Status.COMPLETED
    visit.save()
    if files:
        visit.evidence_files.set(files)
    AuditEvent.objects.create(actor=actor, entity_type="SiteVisit", entity_id=visit.pk,
        action="completed", before_data={"status": before},
        after_data={"status": visit.status, "measurements": visit.measurements,
                    "evidence_file_ids": [str(f.pk) for f in files]})
    return visit


@transaction.atomic
def submit_site_visit_for_approval(*, visit_id, actor):
    visit = SiteVisit.objects.select_for_update().get(pk=visit_id)
    _require(actor, "interior.sitevisit.record", visit.division_id)
    if visit.status != SiteVisit.Status.COMPLETED:
        raise ValidationError({"status": "Only completed site visits can be submitted for Manager approval."})
    visit.status = SiteVisit.Status.PENDING_APPROVAL
    visit.save()
    AuditEvent.objects.create(actor=actor, entity_type="SiteVisit", entity_id=visit.pk,
        action="submitted_for_approval", before_data={"status": SiteVisit.Status.COMPLETED},
        after_data={"status": visit.status})
    return visit


@transaction.atomic
def decide_site_visit(*, visit_id, actor, approve, note=""):
    visit = SiteVisit.objects.select_for_update().get(pk=visit_id)
    _require(actor, "interior.sitevisit.approve", visit.division_id)
    if visit.status != SiteVisit.Status.PENDING_APPROVAL:
        raise ValidationError({"status": "Only visits awaiting approval can be decided."})
    if not approve and not str(note).strip():
        raise ValidationError({"approval_note": "A reason is required when rejecting a site visit."})
    before = visit.status
    visit.status = SiteVisit.Status.APPROVED if approve else SiteVisit.Status.REJECTED
    visit.decided_by = actor
    visit.decided_at = timezone.now()
    visit.approved_by = actor if approve else None
    visit.approved_at = visit.decided_at if approve else None
    visit.approval_note = str(note).strip()
    visit.save()
    AuditEvent.objects.create(actor=actor, entity_type="SiteVisit", entity_id=visit.pk,
        action="approved" if approve else "rejected",
        before_data={"status": before},
        after_data={"status": visit.status, "approval_note": visit.approval_note})
    return visit
