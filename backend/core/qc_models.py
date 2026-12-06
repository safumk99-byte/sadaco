from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from .models import Division, JobCard, ProductionStage, StaffProfile, StoredFile, UUIDModel, staff_has_division_access


QC_CHECKLIST = (
    ("design", "Design conformity"),
    ("measurements", "Measurements"),
    ("cutting", "Cutting quality"),
    ("assembly", "Assembly"),
    ("sticking", "Sticking / bonding"),
    ("polishing", "Polishing"),
    ("finishing", "Finishing"),
    ("colour", "Colour consistency"),
    ("electrical_led", "Electrical / LED"),
    ("appearance", "Overall appearance"),
    ("packing", "Packing readiness"),
)
QC_CHECKLIST_CODES = {code for code, _ in QC_CHECKLIST}


class QCInspectionQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("QC inspection history is immutable; create a re-inspection record.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("QC inspection history is immutable.")

    def bulk_create(self, objs, **kwargs):
        raise ValidationError("QC inspections must be recorded through the validated service.")

    def delete(self):
        raise ValidationError("QC inspection history cannot be deleted.")


class QCInspectionManager(models.Manager.from_queryset(QCInspectionQuerySet)):
    pass


class QCInspection(UUIDModel):
    class Status(models.TextChoices):
        PASSED = "passed", "Passed"
        FAILED = "failed", "Failed"
        REWORK_REQUIRED = "rework_required", "Rework Required"

    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="qc_inspections")
    job_card = models.ForeignKey(JobCard, on_delete=models.PROTECT, related_name="qc_inspections")
    inspection_number = models.PositiveIntegerField()
    status = models.CharField(max_length=20, choices=Status.choices)
    checklist_results = models.JSONField(default=dict)
    defects = models.JSONField(default=list, blank=True)
    inspector = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="qc_inspections")
    inspected_at = models.DateTimeField(default=timezone.now)
    remarks = models.TextField(blank=True)
    evidence_file = models.ForeignKey(StoredFile, on_delete=models.PROTECT, null=True, blank=True, related_name="qc_inspections")
    reinspection_of = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="reinspections")
    created_at = models.DateTimeField(default=timezone.now)

    objects = QCInspectionManager()

    class Meta:
        ordering = ["-inspected_at", "-inspection_number"]
        constraints = [
            models.UniqueConstraint(fields=["job_card", "inspection_number"], name="uq_qc_job_inspection_no"),
            models.CheckConstraint(condition=Q(inspection_number__gt=0), name="ck_qc_inspection_number_positive"),
        ]
        indexes = [models.Index(fields=["division", "job_card", "status"], name="ix_qc_div_job_status")]

    def clean(self):
        errors = {}
        if self.job_card_id and self.division_id != self.job_card.division_id:
            errors["division"] = "QC inspection division must match the job card."
        if self.inspector_id and self.division_id and not staff_has_division_access(self.inspector_id, self.division_id):
            errors["inspector"] = "Inspector must belong to the job division or hold a global Founder role."
        if not isinstance(self.checklist_results, dict) or set(self.checklist_results) != QC_CHECKLIST_CODES:
            errors["checklist_results"] = "Record every required QC checklist item exactly once."
        else:
            for code, result in self.checklist_results.items():
                if not isinstance(result, dict) or result.get("result") not in {"passed", "failed", "not_applicable"}:
                    errors["checklist_results"] = f"Invalid result for checklist item: {code}."
                    break
                if result.get("result") == "not_applicable" and not str(result.get("reason", "")).strip():
                    errors["checklist_results"] = f"Explain why {code} is not applicable."
                    break
        if not isinstance(self.defects, list):
            errors["defects"] = "Defects must be a list."
        if self.evidence_file_id and self.evidence_file.context_type not in {"qc_inspection", "production_stage", "job_card"}:
            errors["evidence_file"] = "Evidence file must be uploaded for QC, production stage or job card."
        if self.reinspection_of_id:
            previous = self.reinspection_of
            if previous.job_card_id != self.job_card_id:
                errors["reinspection_of"] = "Re-inspection must refer to the same job card."
            if previous.status == self.Status.PASSED:
                errors["reinspection_of"] = "A passed inspection cannot be re-inspected."
            if previous.inspection_number >= self.inspection_number:
                errors["inspection_number"] = "Re-inspection number must increase."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("QC inspection history is immutable; create a new re-inspection.")
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("QC inspection history cannot be deleted.")
