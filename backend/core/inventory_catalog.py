from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .inventory_models import InventoryMaterial, MaterialRate
from .models import AuditEvent, Division
from .permissions import is_founder


FT_MM = Decimal("304.8")
SHEET_8X4 = (FT_MM * 8, FT_MM * 4)
SHEET_4X3 = (FT_MM * 4, FT_MM * 3)

# Rates below are copied from SADACO ERP Final Requirements & Functional Specification,
# version 1.0, Part B, sections 28-31. Missing rates intentionally remain absent.
ASTARI = [
    ("1.8", "402", None, "3085"),
    ("1.8", "434", None, "3085"),
    ("1.8", "441", None, "3160"),
    ("1.8", "136", None, "3085"),
    ("1.8", "502", None, "3085"),
    ("1.8", "Others", "2950", "3050"),
    ("2.5", "", "3812", "3864"),
    ("2.7", "", "4368", "4440"),
    ("3.5", "", "4960", "5152"),
    ("3.7", "", "5529", "5920"),
    ("4.5", "", "6200", "6340"),
    ("4.8", "", "7040", "7400"),
    ("5.5", "", "7622", "7728"),
    ("5.8", "", "8448", "8880"),
    ("6.5", "", None, None),
    ("6.8", "", "9856", "10360"),
    ("7.5", "", None, None),
    ("7.8", "", "11264", "11840"),
]
OTHERBRAND = [
    ("2", "2550", "2650"), ("3", "3552", "3648"),
    ("4", "4736", "4864"), ("5", "5920", "6080"),
    ("6", "7104", "7296"), ("7", "8288", "8512"),
    ("8", "9472", "9728"),
]
INDIAN = [("2", "455"), ("3", "560"), ("4", "796"), ("5", "1060"), ("6", "1200")]
MIRROR = [
    ("GOLD-SILVER-GUM", "Gold / Silver Gum", "1980"),
    ("ROSE-COPPER-GUM", "Rose / Copper Gum", "2100"),
    ("2MM-GOLD-SILVER", "2 mm Gold / Silver", "2200"),
    ("3MM-GOLD-SILVER", "3 mm Gold / Silver", "2900"),
    ("BRUSH-GOLD-SILVER", "Brush Gold / Silver", "640"),
]


def _catalog_row(code, name, category, brand, thickness, variant, dimensions, purchase, retail=None):
    return {
        "code": code, "name": name, "category": category, "brand": brand,
        "thickness": thickness, "variant": variant, "dimensions": dimensions,
        "purchase": purchase, "retail": retail,
    }


def standard_material_catalog():
    rows = []
    for thickness, variant, clear_rate, colour_rate in ASTARI:
        variants = [("CLEAR", "Clear", clear_rate)] if clear_rate is not None else []
        if colour_rate is not None:
            if variant in {"402", "434", "441", "136", "502"}:
                label = f"Code {variant}"
                suffix = f"CODE-{variant}"
            else:
                label = f"Colour {variant}" if variant else "Colour"
                suffix = f"COLOUR-{variant or 'STANDARD'}"
            variants.append((suffix, label, colour_rate))
        if not variants:
            variants = [("UNPRICED", "Rate unavailable", None)]
        for suffix, label, rate in variants:
            code = f"ASTARI-{thickness.replace('.', '-')}-{suffix}"
            rows.append(_catalog_row(code, f"Astari Acrylic {thickness} mm — {label}", "Acrylic", "Astari",
                f"{thickness} mm", label, SHEET_8X4, rate))
    for thickness, clear_rate, colour_rate in OTHERBRAND:
        for suffix, label, rate in (("CLEAR", "Clear", clear_rate), ("COLOUR", "Colour", colour_rate)):
            rows.append(_catalog_row(f"OTHERBRAND-{thickness}MM-{suffix}",
                f"Otherbrand Acrylic {thickness} mm — {label}", "Acrylic", "Otherbrand",
                f"{thickness} mm", label, SHEET_8X4, rate))
    for thickness, rate in INDIAN:
        rows.append(_catalog_row(f"INDIAN-SHEET-{thickness}MM",
            f"Indian Sheet {thickness} mm", "Indian Sheet", "", f"{thickness} mm",
            "Standard", SHEET_4X3, rate))
    for code, label, rate in MIRROR:
        thickness = "2 mm" if code.startswith("2MM") else "3 mm" if code.startswith("3MM") else ""
        rows.append(_catalog_row(f"MIRROR-{code}", f"Mirror Sheet — {label}", "Mirror Sheet",
            "Mirror Sheet", thickness, label, SHEET_8X4, rate))
    return rows


@transaction.atomic
def seed_standard_material_catalog(*, division_id, actor):
    if not is_founder(actor):
        raise ValidationError({"permission": "Only the Founder can load the SADACO standard material catalogue."})
    division = Division.objects.select_for_update().filter(pk=division_id, is_active=True).first()
    if division is None:
        raise ValidationError({"division": "Select an active division."})

    effective_date = timezone.localdate()
    source = "SADACO Final Requirements v1.0"
    created_materials, existing_materials, created_rates, skipped_rates = 0, 0, 0, 0
    for row in standard_material_catalog():
        material, created = InventoryMaterial.objects.get_or_create(
            division=division,
            material_code=row["code"],
            defaults={
                "name": row["name"], "category": row["category"], "brand": row["brand"],
                "thickness_specification": row["thickness"], "variant_colour": row["variant"],
                "unit": "sheet", "sheet_width_mm": row["dimensions"][0],
                "sheet_height_mm": row["dimensions"][1],
                "notes": "Standard SADACO material catalogue entry. Unspecified rates remain blank.",
            },
        )
        if created:
            created_materials += 1
            AuditEvent.objects.create(actor=actor, entity_type="InventoryMaterial", entity_id=material.pk,
                action="seeded_from_srs", after_data={"division_id": str(division.pk),
                "material_code": material.material_code, "source": source})
        else:
            existing_materials += 1

        for rate_type, rate_value in (
            (MaterialRate.RateType.PURCHASE, row["purchase"]),
            (MaterialRate.RateType.RETAIL, row["retail"]),
        ):
            if rate_value is None:
                continue
            if MaterialRate.objects.filter(material=material, rate_type=rate_type).exists():
                skipped_rates += 1
                continue
            rate = MaterialRate.objects.create(
                material=material, rate_type=rate_type, rate=Decimal(rate_value),
                effective_from=effective_date, source_reference=source,
                notes="Seeded from the final SADACO requirements; editable future rates are appended.",
                created_by=actor,
            )
            created_rates += 1
            AuditEvent.objects.create(actor=actor, entity_type="MaterialRate", entity_id=rate.pk,
                action="seeded_from_srs", after_data={"material_id": str(material.pk),
                "rate_type": rate_type, "rate": str(rate.rate),
                "effective_from": effective_date.isoformat(), "source": source})

    return {
        "division_id": str(division.pk),
        "created_materials": created_materials,
        "existing_materials": existing_materials,
        "created_rates": created_rates,
        "skipped_rates": skipped_rates,
        "effective_from": effective_date.isoformat(),
        "source": source,
    }
