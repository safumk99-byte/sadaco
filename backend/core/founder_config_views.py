from django.db import transaction, IntegrityError
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError

from .models import (
    AuditEvent, Division, Department, StaffProfile, Role, Permission,
    RolePermission, StaffRole, StaffDivision, StaffDepartment,
)
from .permissions import active_staff_profile, is_founder


class FounderConfigurationView(APIView):
    permission_classes = [IsAuthenticated]

    def _founder(self, request):
        profile = active_staff_profile(request.user)
        if not is_founder(profile):
            raise PermissionDenied("Founder access is required to manage system configuration.")
        return profile

    def get(self, request):
        self._founder(request)
        divisions = list(Division.objects.order_by("name").values(
            "id", "code", "name", "legal_name", "address", "phone", "email",
            "website", "gst_number", "advance_percentage", "manager_discount_limit_percentage", "manager_purchase_limit", "manager_expense_limit", "logo_url", "logo_file_id", "is_active"
        ))
        departments = list(Department.objects.select_related("division").order_by(
            "division__name", "name"
        ).values("id", "division_id", "division__name", "name", "description", "is_active"))
        roles = []
        for role in Role.objects.prefetch_related("permissions").order_by("name"):
            roles.append({
                "id": str(role.pk), "code": role.code, "name": role.name,
                "description": role.description,
                "permission_ids": [str(x) for x in role.permissions.values_list("id", flat=True)],
                "permissions": list(role.permissions.order_by("code").values("id", "code", "description")),
            })
        staff = []
        for person in StaffProfile.objects.select_related("user").prefetch_related(
            "role_assignments__role", "role_assignments__division",
            "role_assignments__department", "departments", "divisions"
        ).order_by("display_name"):
            now = timezone.now()
            assignments = person.role_assignments.filter(valid_from__lte=now).filter(
                Q(valid_until__isnull=True) | Q(valid_until__gt=now)
            ).select_related("role", "division", "department")
            staff.append({
                "id": str(person.pk), "username": person.user.get_username(),
                "display_name": person.display_name, "mobile": person.mobile,
                "employment_status": person.employment_status,
                "division_ids": [str(x) for x in person.divisions.values_list("id", flat=True)],
                "department_ids": [str(x) for x in person.departments.values_list("id", flat=True)],
                "roles": [{
                    "id": str(a.pk), "role_id": str(a.role_id), "role_name": a.role.name,
                    "division_id": str(a.division_id) if a.division_id else None,
                    "department_id": str(a.department_id) if a.department_id else None,
                    "valid_from": a.valid_from, "valid_until": a.valid_until,
                } for a in assignments],
            })
        permissions = list(Permission.objects.order_by("code").values("id", "code", "description"))
        return Response({
            "divisions": divisions, "departments": departments, "roles": roles,
            "permissions": permissions, "staff": staff,
        })

    @transaction.atomic
    def post(self, request):
        actor = self._founder(request)
        action = str(request.data.get("action", "")).strip()
        data = request.data
        if action == "save_division":
            obj = get_object_or_404(Division, pk=data["id"]) if data.get("id") else Division()
            before = {"name": obj.name, "is_active": obj.is_active} if obj.pk else None
            for field in ("code", "name", "legal_name", "address", "phone", "email", "website", "gst_number", "advance_percentage", "manager_discount_limit_percentage", "manager_purchase_limit", "manager_expense_limit", "logo_url", "is_active"):
                if field in data:
                    setattr(obj, field, data[field])
            if "logo_file_id" in data:
                from .models import StoredFile
                logo = get_object_or_404(StoredFile, pk=data["logo_file_id"], is_private=True)
                if logo.uploaded_by_id != actor.pk or not logo.mime_type.startswith("image/"):
                    raise ValidationError({"logo_file_id": "Select an image uploaded by your account."})
                obj.logo_file = logo
            self._save(obj)
            self._audit(actor, obj, "updated" if before else "created", before,
                        {"code": obj.code, "name": obj.name, "is_active": obj.is_active})
        elif action == "save_department":
            obj = get_object_or_404(Department, pk=data["id"]) if data.get("id") else Department()
            before = {"name": obj.name, "division_id": str(obj.division_id)} if obj.pk else None
            for field in ("division_id", "name", "description", "is_active"):
                if field in data:
                    setattr(obj, field, data[field])
            self._save(obj)
            self._audit(actor, obj, "updated" if before else "created", before,
                        {"name": obj.name, "division_id": str(obj.division_id), "is_active": obj.is_active})
        elif action == "save_role":
            obj = get_object_or_404(Role, pk=data["id"]) if data.get("id") else Role()
            before = {"name": obj.name, "code": obj.code} if obj.pk else None
            for field in ("code", "name", "description"):
                if field in data:
                    setattr(obj, field, data[field])
            self._save(obj)
            self._audit(actor, obj, "updated" if before else "created", before,
                        {"code": obj.code, "name": obj.name})
        elif action == "set_role_permissions":
            role = get_object_or_404(Role, pk=data.get("role_id"))
            ids = data.get("permission_ids", [])
            if not isinstance(ids, list) or len(ids) != len(set(ids)):
                raise ValidationError({"permission_ids": "Provide a unique list of permission IDs."})
            selected = list(Permission.objects.filter(pk__in=ids))
            if len(selected) != len(ids):
                raise ValidationError({"permission_ids": "One or more permissions do not exist."})
            before = list(role.permissions.order_by("code").values_list("code", flat=True))
            role.permissions.set(selected)
            after = list(role.permissions.order_by("code").values_list("code", flat=True))
            self._audit(actor, role, "permissions_updated", {"permissions": before}, {"permissions": after})
        elif action == "assign_role":
            staff = get_object_or_404(StaffProfile, pk=data.get("staff_id"))
            role = get_object_or_404(Role, pk=data.get("role_id"))
            division = get_object_or_404(Division, pk=data["division_id"]) if data.get("division_id") else None
            department = get_object_or_404(Department, pk=data["department_id"]) if data.get("department_id") else None
            if staff.employment_status != StaffProfile.EmploymentStatus.ACTIVE:
                raise ValidationError({"staff_id": "Roles can only be assigned to active staff."})
            if department and division and department.division_id != division.pk:
                raise ValidationError({"department_id": "Department must belong to the selected division."})
            if department and not division:
                division = department.division
            assignment = StaffRole(
                staff=staff, role=role, division=division, department=department, granted_by=actor
            )
            if StaffRole.objects.filter(
                staff=staff, role=role, division=division, department=department,
                valid_until__isnull=True,
            ).exists():
                raise ValidationError({"role_id": "This active role is already assigned in the selected scope."})
            self._save(assignment)
            self._audit(actor, assignment, "role_assigned", None, {
                "staff_id": str(staff.pk), "role": role.code,
                "division_id": str(division.pk) if division else None,
                "department_id": str(department.pk) if department else None,
            })
        elif action == "revoke_role":
            assignment = get_object_or_404(StaffRole.objects.select_related("staff", "role"), pk=data.get("assignment_id"))
            if assignment.staff_id == actor.pk and assignment.role.code in {"founder", "super_admin"}:
                raise ValidationError({"assignment_id": "You cannot revoke your own global administrator role."})
            if assignment.valid_until is not None:
                raise ValidationError({"assignment_id": "This role assignment is already revoked."})
            assignment.valid_until = timezone.now()
            assignment.save(update_fields=["valid_until", "updated_at"])
            self._audit(actor, assignment, "role_revoked", {"valid_until": None}, {
                "valid_until": assignment.valid_until.isoformat(), "staff": assignment.staff.display_name,
                "role": assignment.role.code,
            })
        elif action == "assign_division":
            staff = get_object_or_404(StaffProfile, pk=data.get("staff_id"))
            division = get_object_or_404(Division, pk=data.get("division_id"))
            if staff.employment_status != StaffProfile.EmploymentStatus.ACTIVE:
                raise ValidationError({"staff_id": "Only active staff can be assigned to a division."})
            link, created = StaffDivision.objects.get_or_create(staff=staff, division=division)
            if created:
                self._audit(actor, link, "division_assigned", None, {
                    "staff_id": str(staff.pk), "division_id": str(division.pk)
                })
        elif action == "assign_department":
            staff = get_object_or_404(StaffProfile, pk=data.get("staff_id"))
            department = get_object_or_404(Department, pk=data.get("department_id"))
            if staff.employment_status != StaffProfile.EmploymentStatus.ACTIVE:
                raise ValidationError({"staff_id": "Only active staff can be assigned to a department."})
            link, created = StaffDepartment.objects.get_or_create(
                staff=staff, department=department,
                defaults={"is_primary": bool(data.get("is_primary", False))}
            )
            if created:
                self._audit(actor, link, "department_assigned", None, {
                    "staff_id": str(staff.pk), "department_id": str(department.pk)
                })
            elif data.get("is_primary") and not link.is_primary:
                link.is_primary = True
                link.save(update_fields=["is_primary"])
                self._audit(actor, link, "department_primary_updated", {"is_primary": False}, {"is_primary": True})
        elif action == "set_staff_status":
            staff = get_object_or_404(StaffProfile, pk=data.get("staff_id"))
            new_status = data.get("employment_status")
            if new_status not in StaffProfile.EmploymentStatus.values:
                raise ValidationError({"employment_status": "Select a valid employment status."})
            if staff.pk == actor.pk and new_status != StaffProfile.EmploymentStatus.ACTIVE:
                raise ValidationError({"employment_status": "You cannot deactivate your own account."})
            before = staff.employment_status
            staff.employment_status = new_status
            staff.save(update_fields=["employment_status", "updated_at"])
            self._audit(actor, staff, "employment_status_updated", {"employment_status": before}, {"employment_status": new_status})
        else:
            raise ValidationError({"action": "Unsupported configuration action."})
        return Response({"saved": True}, status=status.HTTP_200_OK)

    @staticmethod
    def _save(obj):
        try:
            obj.full_clean()
            obj.save()
        except DjangoValidationError as exc:
            raise ValidationError(getattr(exc, "message_dict", exc.messages)) from exc
        except IntegrityError as exc:
            raise ValidationError("This configuration conflicts with an existing record.") from exc

    @staticmethod
    def _audit(actor, obj, action, before, after):
        AuditEvent.objects.create(
            actor=actor, entity_type=obj.__class__.__name__, entity_id=obj.pk,
            action=action, before_data=before, after_data=after,
        )
