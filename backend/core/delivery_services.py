from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .delivery_models import DeliveryEvent, DeliveryJob
from .models import AuditEvent, JobCard, SalesOrder, StaffProfile, StoredFile, staff_has_division_access
from .permissions import has_permission, is_founder
from .qc_models import QCInspection


@transaction.atomic
def create_delivery_job(*, job_card_id, delivery_address, contact_name, contact_phone,
    installation_required, actor):
    job = JobCard.objects.select_for_update().select_related("sales_order", "division").filter(pk=job_card_id).first()
    if job is None:
        raise ValidationError({"job_card": "Select a valid production job."})
    order = SalesOrder.objects.select_for_update().get(pk=job.sales_order_id)
    if order.balance_due > 0 and not order.approved_credit:
        raise ValidationError({"sales_order": "Final payment must be received before delivery unless Founder-approved credit is recorded."})
    if not (is_founder(actor) or has_permission(
        actor, "production.delivery.manage", division_id=job.division_id,
        department_id=job.department_id,
    )):
        raise ValidationError({"permission": "You cannot create delivery records in this division."})
    latest_qc = QCInspection.objects.filter(job_card=job).order_by("-inspection_number").first()
    if latest_qc is None or latest_qc.status != QCInspection.Status.PASSED:
        raise ValidationError({"job_card": "Delivery is blocked until the latest QC inspection has passed."})
    if not job.stages.filter(stage_code="packing-installation", status="completed").exists():
        raise ValidationError({"job_card": "Delivery is blocked until packing is completed."})
    delivery = DeliveryJob.objects.create(
        division=job.division, sales_order=job.sales_order, job_card=job,
        delivery_address=delivery_address.strip(), contact_name=contact_name.strip(),
        contact_phone=contact_phone.strip(), installation_required=installation_required,
        created_by=actor,
    )
    DeliveryEvent.objects.create(delivery=delivery, from_status="", to_status=delivery.status,
        actor=actor, notes="Delivery record created after QC and packing clearance.")
    AuditEvent.objects.create(actor=actor, entity_type="DeliveryJob", entity_id=delivery.pk,
        action="created", after_data={"job_card_id": str(job.pk), "sales_order_id": str(job.sales_order_id),
        "division_id": str(job.division_id), "status": delivery.status,
        "installation_required": installation_required})
    return delivery


@transaction.atomic
def transition_delivery(*, delivery_id, new_status, actor, notes="",
    scheduled_at=None, assigned_staff_id=None, customer_confirmation="",
    evidence_file_id=None):
    delivery = DeliveryJob.objects.select_for_update().select_related("job_card").filter(pk=delivery_id).first()
    if delivery is None:
        raise ValidationError({"delivery": "Select a valid delivery record."})
    if not (is_founder(actor) or has_permission(
        actor, "production.delivery.manage", division_id=delivery.division_id,
        department_id=delivery.job_card.department_id,
    )):
        raise ValidationError({"permission": "You cannot update delivery records in this division."})
    transitions = {
        DeliveryJob.Status.READY: {DeliveryJob.Status.SCHEDULED},
        DeliveryJob.Status.SCHEDULED: {DeliveryJob.Status.OUT_FOR_DELIVERY},
        DeliveryJob.Status.OUT_FOR_DELIVERY: {DeliveryJob.Status.DELIVERED},
        # Installation is a mandatory intermediate state when required.
        # A non-installation delivery ends at DELIVERED.
        DeliveryJob.Status.DELIVERED: (
            {DeliveryJob.Status.INSTALLATION_PENDING}
            if delivery.installation_required else set()
        ),
        DeliveryJob.Status.INSTALLATION_PENDING: {DeliveryJob.Status.INSTALLATION_COMPLETED},
        DeliveryJob.Status.INSTALLATION_COMPLETED: set(),
    }
    if new_status not in transitions[delivery.status]:
        raise ValidationError({"status": f"Cannot move delivery from {delivery.status} to {new_status}."})
    if new_status == DeliveryJob.Status.SCHEDULED:
        if scheduled_at is None:
            raise ValidationError({"scheduled_at": "Set a delivery schedule."})
        delivery.scheduled_at = scheduled_at
        if not assigned_staff_id:
            raise ValidationError({"assigned_staff": "Assign a delivery staff member."})
    if assigned_staff_id:
        assigned = StaffProfile.objects.filter(pk=assigned_staff_id, employment_status="active", user__is_active=True).first()
        if assigned is None or not staff_has_division_access(assigned.pk, delivery.division_id):
            raise ValidationError({"assigned_staff": "Select an active staff member who belongs to the delivery division."})
        delivery.assigned_staff = assigned
    if new_status == DeliveryJob.Status.OUT_FOR_DELIVERY and (delivery.scheduled_at is None or delivery.assigned_staff_id is None):
        raise ValidationError({"status": "Schedule and assign delivery staff before dispatch."})
    if new_status == DeliveryJob.Status.OUT_FOR_DELIVERY:
        order = SalesOrder.objects.select_for_update().get(pk=delivery.sales_order_id)
        if order.balance_due > 0 and not order.approved_credit:
            raise ValidationError({"sales_order": "Final payment must be received before dispatch unless Founder-approved credit is recorded."})
    if new_status == DeliveryJob.Status.DELIVERED:
        if not customer_confirmation.strip():
            raise ValidationError({"customer_confirmation": "Record customer confirmation before marking the delivery as delivered."})
        delivery.delivered_at = timezone.now()
        delivery.customer_confirmation = customer_confirmation.strip()
    if new_status == DeliveryJob.Status.INSTALLATION_PENDING and not delivery.installation_required:
        raise ValidationError({"status": "This delivery does not require installation."})
    if new_status == DeliveryJob.Status.INSTALLATION_COMPLETED:
        if delivery.installation_required and delivery.delivered_at is None:
            raise ValidationError({"status": "Delivery must be confirmed before installation completion."})
        if not customer_confirmation.strip():
            raise ValidationError({"customer_confirmation": "Record customer acceptance before completing the handover or installation."})
        delivery.installation_completed_at = timezone.now()
        delivery.customer_confirmation = customer_confirmation.strip()
    evidence = None
    if new_status in {DeliveryJob.Status.DELIVERED, DeliveryJob.Status.INSTALLATION_COMPLETED} and not evidence_file_id:
        raise ValidationError({"evidence_file": "Upload delivery or installation photo/evidence before completing this handover."})
    if evidence_file_id:
        evidence = StoredFile.objects.filter(pk=evidence_file_id, uploaded_by=actor).first()
        if evidence is None:
            raise ValidationError({"evidence_file": "Select evidence uploaded by the current user."})
        delivery.evidence_file = evidence
    previous_status = delivery.status
    delivery.status = new_status
    delivery.full_clean()
    delivery.updated_at = timezone.now()
    from django.db import models
    models.Model.save(delivery, update_fields=["status","scheduled_at","assigned_staff","delivered_at",
        "installation_completed_at","customer_confirmation","evidence_file","updated_at"])
    DeliveryEvent.objects.create(delivery=delivery, from_status=previous_status,
        to_status=new_status, actor=actor, notes=notes, evidence_file=evidence)
    AuditEvent.objects.create(actor=actor, entity_type="DeliveryJob", entity_id=delivery.pk,
        action="status_changed", before_data={"status": previous_status},
        after_data={"status": new_status, "assigned_staff_id": str(delivery.assigned_staff_id) if delivery.assigned_staff_id else None,
        "scheduled_at": delivery.scheduled_at.isoformat() if delivery.scheduled_at else None,
        "evidence_file_id": str(evidence.pk) if evidence else None},
        reason=notes)
    return delivery
