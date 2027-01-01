from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from .models import Division, JobCard, SalesOrder, StaffProfile, StoredFile, UUIDModel, staff_has_division_access


class DeliveryJobQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Delivery status must be changed through the audited delivery workflow.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Delivery status must be changed through the audited delivery workflow.")

    def delete(self):
        raise ValidationError("Delivery records cannot be deleted.")


class DeliveryJobManager(models.Manager.from_queryset(DeliveryJobQuerySet)):
    pass


class DeliveryJob(UUIDModel):
    class Status(models.TextChoices):
        READY = "ready", "Ready"
        SCHEDULED = "scheduled", "Scheduled"
        OUT_FOR_DELIVERY = "out_for_delivery", "Out for Delivery"
        DELIVERED = "delivered", "Delivered"
        INSTALLATION_PENDING = "installation_pending", "Installation Pending"
        INSTALLATION_COMPLETED = "installation_completed", "Installation Completed"

    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="delivery_jobs")
    sales_order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, related_name="delivery_jobs")
    job_card = models.ForeignKey(JobCard, on_delete=models.PROTECT, related_name="delivery_jobs")
    status = models.CharField(max_length=28, choices=Status.choices, default=Status.READY)
    delivery_address = models.TextField()
    contact_name = models.CharField(max_length=160)
    contact_phone = models.CharField(max_length=40)
    installation_required = models.BooleanField(default=False)
    scheduled_at = models.DateTimeField(null=True, blank=True)
    assigned_staff = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, null=True, blank=True, related_name="delivery_assignments")
    delivered_at = models.DateTimeField(null=True, blank=True)
    installation_completed_at = models.DateTimeField(null=True, blank=True)
    customer_confirmation = models.TextField(blank=True)
    evidence_file = models.ForeignKey(StoredFile, on_delete=models.PROTECT, null=True, blank=True, related_name="delivery_jobs")
    created_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="created_delivery_jobs")
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)

    objects = DeliveryJobManager()

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["job_card"], name="uq_delivery_job_card"),
        ]
        indexes = [models.Index(fields=["division", "status", "scheduled_at"], name="ix_delivery_div_status")]

    def clean(self):
        errors = {}
        if self.sales_order_id and self.division_id != self.sales_order.division_id:
            errors["division"] = "Delivery division must match the sales order."
        if self.job_card_id and (self.job_card.division_id != self.division_id or self.job_card.sales_order_id != self.sales_order_id):
            errors["job_card"] = "Delivery job card must belong to the selected sales order and division."
        if self.created_by_id and self.division_id:
            from .permissions import has_permission
            if not has_permission(
                self.created_by, "production.delivery.manage", division_id=self.division_id,
                department_id=self.job_card.department_id if self.job_card_id else None,
            ):
                errors["created_by"] = "Delivery creator must have delivery management permission in this division."
        if self.assigned_staff_id and self.division_id:
            if self.assigned_staff.employment_status != "active" or not self.assigned_staff.user.is_active:
                errors["assigned_staff"] = "Delivery assignee must be an active staff member."
            elif not staff_has_division_access(self.assigned_staff_id, self.division_id):
                errors["assigned_staff"] = "Delivery assignee must belong to the delivery division."
        if self._state.adding and self.sales_order_id:
            if self.sales_order.balance_due > 0 and not self.sales_order.approved_credit:
                errors["sales_order"] = "Final payment must be received before delivery unless Founder-approved credit is recorded."
        if self._state.adding and self.job_card_id:
            from .qc_models import QCInspection
            latest = QCInspection.objects.filter(job_card_id=self.job_card_id).order_by("-inspection_number").first()
            if latest is None or latest.status != QCInspection.Status.PASSED:
                errors["job_card"] = "Delivery cannot be created until the latest QC inspection has passed."
            if not self.job_card.stages.filter(stage_code="packing-installation", status="completed").exists():
                errors["job_card"] = "Delivery cannot be created until the packing stage is completed."
        if not self._state.adding:
            previous = type(self).objects.get(pk=self.pk)
            allowed = {
                self.Status.READY: {self.Status.SCHEDULED},
                self.Status.SCHEDULED: {self.Status.OUT_FOR_DELIVERY},
                self.Status.OUT_FOR_DELIVERY: {self.Status.DELIVERED},
                self.Status.DELIVERED: {self.Status.INSTALLATION_PENDING, self.Status.INSTALLATION_COMPLETED},
                self.Status.INSTALLATION_PENDING: {self.Status.INSTALLATION_COMPLETED},
                self.Status.INSTALLATION_COMPLETED: set(),
            }
            if previous.status == self.status:
                errors["status"] = "Delivery updates require a valid status transition."
            elif self.status not in allowed[previous.status]:
                errors["status"] = "Invalid delivery status transition."
            if previous.status != self.Status.READY and (
                previous.sales_order_id != self.sales_order_id or previous.job_card_id != self.job_card_id
                or previous.division_id != self.division_id or previous.delivery_address != self.delivery_address
                or previous.contact_name != self.contact_name or previous.contact_phone != self.contact_phone
                or previous.installation_required != self.installation_required
            ):
                errors["job_card"] = "Delivery identity and customer destination cannot be changed after scheduling."
        if self.status == self.Status.INSTALLATION_PENDING and not self.installation_required:
            errors["status"] = "Installation pending is only valid when installation is required."
        if self.status == self.Status.INSTALLATION_COMPLETED and self.installation_required and self.delivered_at is None:
            errors["delivered_at"] = "Delivery must be marked delivered before installation completion."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Delivery records can only change through the audited delivery transition service.")
        self.full_clean()
        self.updated_at = timezone.now()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Delivery records cannot be deleted.")


class DeliveryEventQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Delivery event history is immutable.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Delivery event history is immutable.")

    def bulk_create(self, objs, **kwargs):
        raise ValidationError("Delivery events must be recorded through the delivery workflow.")

    def delete(self):
        raise ValidationError("Delivery event history cannot be deleted.")


class DeliveryEventManager(models.Manager.from_queryset(DeliveryEventQuerySet)):
    pass


class DeliveryEvent(UUIDModel):
    delivery = models.ForeignKey(DeliveryJob, on_delete=models.PROTECT, related_name="events")
    from_status = models.CharField(max_length=28, blank=True)
    to_status = models.CharField(max_length=28)
    actor = models.ForeignKey(StaffProfile, on_delete=models.PROTECT)
    occurred_at = models.DateTimeField(default=timezone.now)
    notes = models.TextField(blank=True)
    evidence_file = models.ForeignKey(StoredFile, on_delete=models.PROTECT, null=True, blank=True)

    objects = DeliveryEventManager()

    class Meta:
        ordering = ["occurred_at", "id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Delivery event history is immutable.")
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Delivery event history cannot be deleted.")
