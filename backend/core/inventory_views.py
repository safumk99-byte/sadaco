from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Case, DecimalField, Exists, F, OuterRef, Q, Subquery, Sum, Value, When
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from .inventory_models import InventoryMaterial, MaterialRate, OffcutRecord, StockMovement, StocktakeRecord
from .inventory_serializers import (
    InventoryMaterialSerializer,
    MaterialRateSerializer,
    OffcutCreateSerializer,
    OffcutConsumeSerializer,
    OffcutRecordSerializer,
    StockMovementCreateSerializer,
    StockMovementReadSerializer,
    StocktakeRecordSerializer,
)
from .inventory_catalog import seed_standard_material_catalog
from .inventory_services import (
    consume_offcut,
    post_stock_movement,
    record_offcut_return,
    reverse_stock_movement,
    stock_balance,
)
from .models import AuditEvent
from .permissions import IsActiveStaff, active_staff_profile, has_permission, is_founder, permission_scope_dimensions


def _scope_queryset(queryset, profile, permission_code, field="division_id"):
    # These records are division-level configuration/stocktake data. A
    # department grant must not be promoted to visibility of the whole division.
    scope = permission_scope_dimensions(profile, permission_code)
    if scope is None:
        return queryset
    division_ids = scope["division_ids"]
    if not division_ids:
        return queryset.none()
    return queryset.filter(**{f"{field}__in": division_ids})


def _has_division_permission(profile, permission_code, division_id):
    # A department-scoped role is not sufficient for division-wide resources
    # unless the operation is explicitly linked to a job in that department.
    scope = permission_scope_dimensions(profile, permission_code)
    return scope is None or division_id in scope["division_ids"]


def _api_validation_error(exc):
    detail = getattr(exc, "message_dict", None)
    if detail is None:
        detail = getattr(exc, "messages", [str(exc)])
    raise ValidationError(detail)


class InventoryMaterialViewSet(viewsets.ModelViewSet):
    serializer_class = InventoryMaterialSerializer
    permission_classes = [IsActiveStaff]

    permission_codes = {
        "list": "inventory.material.view",
        "retrieve": "inventory.material.view",
        "create": "inventory.material.manage",
        "update": "inventory.material.manage",
        "partial_update": "inventory.material.manage",
        "destroy": "inventory.material.manage",
    }

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return InventoryMaterial.objects.none()
        queryset = InventoryMaterial.objects.select_related("division").annotate(
            ledger_balance=Coalesce(
                Sum(Case(
                    When(
                        Q(stock_movements__direction=StockMovement.Direction.IN)
                        & ~Q(stock_movements__movement_type=StockMovement.MovementType.WASTAGE)
                        & ~Q(stock_movements__reversal_of__movement_type=StockMovement.MovementType.WASTAGE),
                        then=F("stock_movements__quantity"),
                    ),
                    When(
                        Q(stock_movements__direction=StockMovement.Direction.OUT)
                        & ~Q(stock_movements__movement_type=StockMovement.MovementType.WASTAGE)
                        & ~Q(stock_movements__reversal_of__movement_type=StockMovement.MovementType.WASTAGE),
                        then=-F("stock_movements__quantity"),
                    ),
                    default=Value(Decimal("0")),
                    output_field=DecimalField(max_digits=18, decimal_places=3),
                )),
                Value(Decimal("0")),
                output_field=DecimalField(max_digits=18, decimal_places=3),
            ),
            ledger_value=Coalesce(
                Sum(Case(
                    When(
                        Q(stock_movements__direction=StockMovement.Direction.IN)
                        & Q(stock_movements__unit_rate__isnull=False)
                        & ~Q(stock_movements__movement_type=StockMovement.MovementType.WASTAGE)
                        & ~Q(stock_movements__reversal_of__movement_type=StockMovement.MovementType.WASTAGE),
                        then=F("stock_movements__quantity") * F("stock_movements__unit_rate"),
                    ),
                    When(
                        Q(stock_movements__direction=StockMovement.Direction.OUT)
                        & Q(stock_movements__unit_rate__isnull=False)
                        & ~Q(stock_movements__movement_type=StockMovement.MovementType.WASTAGE)
                        & ~Q(stock_movements__reversal_of__movement_type=StockMovement.MovementType.WASTAGE),
                        then=-(F("stock_movements__quantity") * F("stock_movements__unit_rate")),
                    ),
                    default=Value(Decimal("0")),
                    output_field=DecimalField(max_digits=24, decimal_places=4),
                )),
                Value(Decimal("0")),
                output_field=DecimalField(max_digits=24, decimal_places=4),
            ),
            has_unpriced_movements=Exists(
                StockMovement.objects.filter(
                    material_id=OuterRef("pk"),
                    unit_rate__isnull=True,
                    reversal_of__isnull=True,
                    reversed_by__isnull=True,
                ).exclude(movement_type=StockMovement.MovementType.WASTAGE)
                 .exclude(reversal_of__movement_type=StockMovement.MovementType.WASTAGE)
            ),
            effective_purchase_rate=Subquery(
                MaterialRate.objects.filter(
                    material_id=OuterRef("pk"),
                    rate_type=MaterialRate.RateType.PURCHASE,
                    effective_from__lte=timezone.localdate(),
                ).order_by("-effective_from", "-created_at").values("rate")[:1]
            ),
            effective_retail_rate=Subquery(
                MaterialRate.objects.filter(
                    material_id=OuterRef("pk"),
                    rate_type=MaterialRate.RateType.RETAIL,
                    effective_from__lte=timezone.localdate(),
                ).order_by("-effective_from", "-created_at").values("rate")[:1]
            ),
        )
        queryset = _scope_queryset(queryset, profile, self.permission_codes.get(self.action, "inventory.material.view"))
        params = self.request.query_params
        for key, field in (
            ("division", "division_id"), ("category", "category"),
            ("is_active", "is_active"),
        ):
            if params.get(key) not in (None, ""):
                queryset = queryset.filter(**{field: params.get(key)})
        if params.get("low_stock") == "true":
            queryset = queryset.filter(minimum_stock__isnull=False, ledger_balance__lte=F("minimum_stock"))
        search = params.get("search", "").strip()
        if search:
            queryset = queryset.filter(
                Q(material_code__icontains=search)
                | Q(name__icontains=search)
                | Q(category__icontains=search)
                | Q(brand__icontains=search)
                | Q(thickness_specification__icontains=search)
                | Q(variant_colour__icontains=search)
            )
        return queryset.distinct()

    @action(detail=False, methods=["post"], url_path="seed-standard-catalog")
    @transaction.atomic
    def seed_standard_catalog(self, request):
        profile = active_staff_profile(request.user)
        if not is_founder(profile):
            raise PermissionDenied("Only the Founder can load the SADACO standard material catalogue.")
        division_id = request.data.get("division")
        if not division_id:
            raise ValidationError({"division": "Select a division."})
        try:
            result = seed_standard_material_catalog(division_id=division_id, actor=profile)
        except DjangoValidationError as exc:
            _api_validation_error(exc)
        return Response(result, status=status.HTTP_200_OK)

    @transaction.atomic
    def perform_create(self, serializer):
        profile = active_staff_profile(self.request.user)
        division = serializer.validated_data["division"]
        if not _has_division_permission(profile, "inventory.material.manage", division.pk):
            raise PermissionDenied("Material management permission is required for this division.")
        material = serializer.save()
        AuditEvent.objects.create(
            actor=profile,
            entity_type="InventoryMaterial",
            entity_id=material.pk,
            action="created",
            after_data={
                "division_id": str(material.division_id),
                "material_code": material.material_code,
                "name": material.name,
                "category": material.category,
                "unit": material.unit,
            },
        )

    @transaction.atomic
    def perform_update(self, serializer):
        profile = active_staff_profile(self.request.user)
        instance = self.get_object()
        if not _has_division_permission(profile, "inventory.material.manage", instance.division_id):
            raise PermissionDenied("Material management permission is required for this division.")
        fields = [
            "material_code", "name", "category", "brand", "thickness_specification",
            "variant_colour", "unit", "sheet_width_mm", "sheet_height_mm",
            "minimum_stock", "storage_location", "is_active", "notes",
        ]
        before = {field: str(getattr(instance, field)) if getattr(instance, field) is not None else None for field in fields}
        material = serializer.save()
        after = {field: str(getattr(material, field)) if getattr(material, field) is not None else None for field in fields}
        AuditEvent.objects.create(
            actor=profile, entity_type="InventoryMaterial", entity_id=material.pk,
            action="updated", before_data=before, after_data=after,
        )

    @transaction.atomic
    def perform_destroy(self, instance):
        profile = active_staff_profile(self.request.user)
        if not _has_division_permission(profile, "inventory.material.manage", instance.division_id):
            raise PermissionDenied("Material management permission is required for this division.")
        if not instance.is_active:
            raise ValidationError({"detail": "Material is already inactive."})
        instance.is_active = False
        instance.save(update_fields=["is_active", "updated_at"])
        AuditEvent.objects.create(
            actor=profile, entity_type="InventoryMaterial", entity_id=instance.pk,
            action="deactivated", before_data={"is_active": True},
            after_data={"is_active": False, "material_code": instance.material_code},
        )


class MaterialRateViewSet(viewsets.ModelViewSet):
    serializer_class = MaterialRateSerializer
    permission_classes = [IsActiveStaff]
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return MaterialRate.objects.none()
        queryset = MaterialRate.objects.select_related("material", "material__division", "created_by")
        scope = permission_scope_dimensions(
            profile, "inventory.rate.view" if self.action in {"list", "retrieve"} else "inventory.rate.manage"
        )
        if scope is not None:
            queryset = queryset.filter(material__division_id__in=scope["division_ids"])
        params = self.request.query_params
        if params.get("material"):
            queryset = queryset.filter(material_id=params["material"])
        if params.get("rate_type"):
            queryset = queryset.filter(rate_type=params["rate_type"])
        return queryset

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        profile = active_staff_profile(request.user)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        material = serializer.validated_data["material"]
        if not _has_division_permission(profile, "inventory.rate.manage", material.division_id):
            raise PermissionDenied("Material rate management permission is required for this division.")
        try:
            rate = serializer.save(created_by=profile)
        except DjangoValidationError as exc:
            _api_validation_error(exc)
        AuditEvent.objects.create(
            actor=profile, entity_type="MaterialRate", entity_id=rate.pk,
            action="created",
            after_data={
                "material_id": str(material.pk), "rate_type": rate.rate_type,
                "rate": str(rate.rate), "effective_from": rate.effective_from.isoformat(),
                "source_reference": rate.source_reference,
            },
        )
        return Response(self.get_serializer(rate).data, status=status.HTTP_201_CREATED)


class StockMovementViewSet(viewsets.ModelViewSet):
    permission_classes = [IsActiveStaff]
    serializer_class = StockMovementReadSerializer
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return StockMovement.objects.none()
        queryset = StockMovement.objects.select_related(
            "division", "material", "job_card", "sales_order", "employee",
            "created_by", "offcut",
        )
        scope_code = "inventory.stock.reverse" if self.action == "reverse" else "inventory.stock.view"
        scope = permission_scope_dimensions(profile, scope_code)
        if scope is not None:
            queryset = queryset.filter(
                Q(division_id__in=scope["division_ids"])
                | Q(job_card__department_id__in=scope["department_ids"])
            )
        params = self.request.query_params
        for key, field in (
            ("division", "division_id"), ("material", "material_id"),
            ("movement_type", "movement_type"), ("direction", "direction"),
            ("job_card", "job_card_id"), ("sales_order", "sales_order_id"),
        ):
            if params.get(key):
                queryset = queryset.filter(**{field: params.get(key)})
        if params.get("date_from"):
            queryset = queryset.filter(movement_date__gte=params["date_from"])
        if params.get("date_to"):
            queryset = queryset.filter(movement_date__lte=params["date_to"])
        return queryset

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        profile = active_staff_profile(request.user)
        serializer = StockMovementCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        material = data["material"]
        job_card = data.get("job_card")
        allowed = (
            has_permission(
                profile, "inventory.stock.post", division_id=material.division_id,
                department_id=job_card.department_id,
            )
            if job_card else _has_division_permission(
                profile, "inventory.stock.post", material.division_id
            )
        )
        if not allowed:
            raise PermissionDenied("Stock posting permission is required for this division.")
        try:
            movement = post_stock_movement(
                material_id=material.pk,
                movement_type=data["movement_type"],
                quantity=data["quantity"],
                actor=profile,
                movement_date=data.get("movement_date"),
                job_card_id=data["job_card"].pk if data.get("job_card") else None,
                sales_order_id=data["sales_order"].pk if data.get("sales_order") else None,
                employee_id=data["employee"].pk if data.get("employee") else None,
                source_issue_id=data["source_issue"].pk if data.get("source_issue") else None,
                unit_rate=data.get("unit_rate"),
                reference=data.get("reference", ""),
                reason=data.get("reason", ""),
            )
        except DjangoValidationError as exc:
            _api_validation_error(exc)
        return Response(StockMovementReadSerializer(movement).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="reverse")
    @transaction.atomic
    def reverse(self, request, pk=None):
        profile = active_staff_profile(request.user)
        movement = self.get_object()
        allowed = (
            has_permission(
                profile, "inventory.stock.reverse", division_id=movement.division_id,
                department_id=movement.job_card.department_id,
            )
            if movement.job_card_id else _has_division_permission(
                profile, "inventory.stock.reverse", movement.division_id
            )
        )
        if not allowed:
            raise PermissionDenied("Stock reversal permission is required for this division.")
        reason = str(request.data.get("reason", "")).strip()
        try:
            reversal = reverse_stock_movement(movement_id=movement.pk, actor=profile, reason=reason)
        except DjangoValidationError as exc:
            _api_validation_error(exc)
        return Response(StockMovementReadSerializer(reversal).data, status=status.HTTP_201_CREATED)


class OffcutRecordViewSet(viewsets.ModelViewSet):
    permission_classes = [IsActiveStaff]
    serializer_class = OffcutRecordSerializer
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return OffcutRecord.objects.none()
        queryset = OffcutRecord.objects.select_related(
            "division", "material", "source_job_card"
        )
        scope = permission_scope_dimensions(profile, "inventory.offcut.manage")
        if scope is not None:
            queryset = queryset.filter(
                Q(division_id__in=scope["division_ids"])
                | Q(source_job_card__department_id__in=scope["department_ids"])
            )
        params = self.request.query_params
        if params.get("material"):
            queryset = queryset.filter(material_id=params["material"])
        if params.get("status"):
            queryset = queryset.filter(status=params["status"])
        return queryset

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        profile = active_staff_profile(request.user)
        serializer = OffcutCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        material = data["material"]
        source_job = data.get("source_job_card")
        allowed = (
            has_permission(
                profile, "inventory.offcut.manage", division_id=material.division_id,
                department_id=source_job.department_id,
            )
            if source_job else _has_division_permission(
                profile, "inventory.offcut.manage", material.division_id
            )
        )
        if not allowed:
            raise PermissionDenied("Offcut management permission is required for this division.")
        try:
            offcut, _movement = record_offcut_return(
                material_id=material.pk,
                offcut_code=data["offcut_code"],
                width_mm=data["width_mm"],
                height_mm=data["height_mm"],
                usable_area_sq_mm=data["usable_area_sq_mm"],
                quantity=data["quantity"],
                actor=profile,
                source_job_card_id=data["source_job_card"].pk if data.get("source_job_card") else None,
                source_issue_id=data["source_issue"].pk if data.get("source_issue") else None,
                storage_location=data.get("storage_location", ""),
                notes=data.get("notes", ""),
            )
        except DjangoValidationError as exc:
            _api_validation_error(exc)
        return Response(OffcutRecordSerializer(offcut).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="consume")
    @transaction.atomic
    def consume(self, request, pk=None):
        profile = active_staff_profile(request.user)
        offcut = self.get_object()
        allowed = (
            has_permission(
                profile, "inventory.offcut.manage", division_id=offcut.division_id,
                department_id=offcut.source_job_card.department_id,
            )
            if offcut.source_job_card_id else _has_division_permission(
                profile, "inventory.offcut.manage", offcut.division_id
            )
        )
        if not allowed:
            raise PermissionDenied("Offcut management permission is required for this division.")
        serializer = OffcutConsumeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        target_job = data.get("job_card")
        if target_job and not has_permission(
            profile, "inventory.offcut.manage",
            division_id=target_job.division_id,
            department_id=target_job.department_id,
        ):
            raise PermissionDenied("Offcut consumption permission is required for the target job department.")
        try:
            movement = consume_offcut(
                offcut_id=offcut.pk,
                actor=profile,
                job_card_id=data["job_card"].pk if data.get("job_card") else None,
                reason=data.get("reason", "").strip(),
            )
        except DjangoValidationError as exc:
            _api_validation_error(exc)
        return Response(StockMovementReadSerializer(movement).data, status=status.HTTP_201_CREATED)



class StocktakeRecordViewSet(viewsets.ModelViewSet):
    permission_classes = [IsActiveStaff]
    http_method_names = ["get", "post", "head", "options"]
    serializer_class = StocktakeRecordSerializer

    def get_queryset(self):
        profile = active_staff_profile(self.request.user)
        if profile is None:
            return StocktakeRecord.objects.none()
        queryset = StocktakeRecord.objects.select_related(
            "division", "material", "counted_by", "approved_by", "adjustment_movement"
        )
        queryset = _scope_queryset(queryset, profile, "inventory.stock.view")
        params = self.request.query_params
        if params.get("division"):
            queryset = queryset.filter(division_id=params["division"])
        if params.get("material"):
            queryset = queryset.filter(material_id=params["material"])
        if params.get("status"):
            queryset = queryset.filter(status=params["status"])
        return queryset

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        profile = active_staff_profile(request.user)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        material = serializer.validated_data["material"]
        if not _has_division_permission(profile, "inventory.stock.post", material.division_id):
            raise PermissionDenied("Stock posting permission is required to record a physical count.")
        locked_material = InventoryMaterial.objects.select_for_update().get(pk=material.pk)
        record = StocktakeRecord.objects.create(
            division=locked_material.division,
            material=locked_material,
            counted_on=serializer.validated_data.get("counted_on") or timezone.localdate(),
            book_quantity=stock_balance(locked_material),
            counted_quantity=serializer.validated_data["counted_quantity"],
            reason=serializer.validated_data["reason"].strip(),
            counted_by=profile,
        )
        AuditEvent.objects.create(
            actor=profile, entity_type="StocktakeRecord", entity_id=record.pk,
            action="counted",
            after_data={
                "material_id": str(record.material_id),
                "counted_on": record.counted_on.isoformat(),
                "book_quantity": str(record.book_quantity),
                "counted_quantity": str(record.counted_quantity),
                "variance": str(record.variance),
                "reason": record.reason,
            },
        )
        return Response(self.get_serializer(record).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="approve")
    @transaction.atomic
    def approve(self, request, pk=None):
        profile = active_staff_profile(request.user)
        record = self.get_object()
        if not _has_division_permission(profile, "inventory.stock.post", record.division_id):
            raise PermissionDenied("Stock posting permission is required to approve a physical count.")
        record = StocktakeRecord.objects.select_for_update().select_related("material").get(pk=record.pk)
        if record.status != StocktakeRecord.Status.DRAFT:
            raise ValidationError({"status": "Only draft stocktakes can be approved."})
        material = InventoryMaterial.objects.select_for_update().get(pk=record.material_id)
        current_book = stock_balance(material)
        if current_book != record.book_quantity:
            raise ValidationError({
                "book_quantity": "Stock changed after this count was recorded. Create a fresh physical count before approval."
            })
        variance = record.variance
        movement = None
        if variance:
            movement = StockMovement.objects.create(
                division=record.division,
                material=material,
                movement_type=(
                    StockMovement.MovementType.ADJUSTMENT_IN
                    if variance > 0 else StockMovement.MovementType.ADJUSTMENT_OUT
                ),
                direction=(
                    StockMovement.Direction.IN if variance > 0 else StockMovement.Direction.OUT
                ),
                quantity=abs(variance),
                unit_rate=None,
                movement_date=record.counted_on,
                reason=f"Physical stocktake {record.pk}: {record.reason}",
                reference=f"STOCKTAKE-{str(record.pk)[:8]}",
                created_by=profile,
            )
        record.status = StocktakeRecord.Status.APPROVED
        record.approved_by = profile
        record.adjustment_movement = movement
        record.save(update_fields=["status", "approved_by", "adjustment_movement", "updated_at"])
        AuditEvent.objects.create(
            actor=profile, entity_type="StocktakeRecord", entity_id=record.pk,
            action="approved",
            before_data={"status": StocktakeRecord.Status.DRAFT},
            after_data={
                "status": record.status,
                "variance": str(variance),
                "adjustment_movement_id": str(movement.pk) if movement else None,
            },
            reason=record.reason,
        )
        return Response(self.get_serializer(record).data, status=status.HTTP_200_OK)
