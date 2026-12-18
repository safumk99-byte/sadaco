from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from .models import Customer, Division, Enquiry, StaffProfile, StoredFile, UUIDModel, TimeStampedModel, staff_has_division_access


class SiteVisit(UUIDModel, TimeStampedModel):
    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        COMPLETED = "completed", "Completed"
        PENDING_APPROVAL = "pending_approval", "Pending Approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="site_visits")
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="site_visits")
    enquiry = models.ForeignKey(Enquiry, on_delete=models.PROTECT, null=True, blank=True, related_name="site_visits")
    visit_reference = models.CharField(max_length=60)
    scheduled_at = models.DateTimeField()
    visited_at = models.DateTimeField(null=True, blank=True)
    site_address = models.TextField()
    measurements = models.JSONField(default=dict, blank=True)
    wall_space_condition = models.TextField(blank=True)
    lighting_conditions = models.TextField(blank=True)
    viewing_angle = models.TextField(blank=True)
    design_notes = models.TextField(blank=True)
    visit_report = models.TextField(blank=True)
    evidence_files = models.ManyToManyField(StoredFile, blank=True, related_name="site_visit_evidence")
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.SCHEDULED)
    created_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="site_visits_created")
    decided_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, null=True, blank=True, related_name="site_visits_decided")
    decided_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, null=True, blank=True, related_name="site_visits_approved")
    approved_at = models.DateTimeField(null=True, blank=True)
    approval_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-scheduled_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["division", "visit_reference"], name="uq_sitevisit_div_reference"),
        ]
        indexes = [models.Index(fields=["division", "status", "scheduled_at"], name="ix_sitevisit_div_status")]

    def clean(self):
        errors = {}
        if self.customer_id and self.division_id and not self._state.adding:
            # Customer records are global; the visit's enquiry, when present, anchors division ownership.
            pass
        if self.enquiry_id and (self.enquiry.division_id != self.division_id or self.enquiry.customer_id != self.customer_id):
            errors["enquiry"] = "Enquiry must belong to the same customer and division."
        for field in ("created_by", "approved_by", "decided_by"):
            staff_id = getattr(self, f"{field}_id")
            if staff_id and self.division_id and not staff_has_division_access(staff_id, self.division_id):
                errors[field] = "Staff member must belong to the visit division or hold a global Founder/Super Admin role."
        if not isinstance(self.measurements, dict):
            errors["measurements"] = "Measurements must be a structured object."
        if self.status in {self.Status.COMPLETED, self.Status.PENDING_APPROVAL, self.Status.APPROVED, self.Status.REJECTED}:
            if not self.visited_at:
                errors["visited_at"] = "Record the actual visit date and time."
            if not self.measurements:
                errors["measurements"] = "Capture site measurements before completing the visit."
        if self.status in {self.Status.PENDING_APPROVAL, self.Status.APPROVED} and not self.visit_report.strip():
            errors["visit_report"] = "A site visit report is required before approval."
        if self.status == self.Status.APPROVED and (not self.approved_by_id or not self.approved_at or not self.decided_by_id or not self.decided_at):
            errors["approved_by"] = "Approved visits must retain the approving manager and decision timestamp."
        if self.status == self.Status.REJECTED and (not self.decided_by_id or not self.decided_at):
            errors["decided_by"] = "Rejected visits must retain the deciding manager and timestamp."
        if not self._state.adding:
            previous = type(self).objects.get(pk=self.pk)
            if previous.status in {self.Status.APPROVED, self.Status.REJECTED}:
                errors["status"] = "A decided site visit is immutable; create a new visit record for corrections."
            if previous.status == self.Status.PENDING_APPROVAL and self.status == self.Status.COMPLETED:
                errors["status"] = "A submitted site visit cannot be moved back to completed."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)
