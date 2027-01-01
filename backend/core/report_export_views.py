import csv
from datetime import date
from io import BytesIO, StringIO

from django.http import HttpResponse
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.views import APIView
from rest_framework.response import Response

from .inventory_models import InventoryMaterial, MaterialRate, StockMovement
from .models import JobCard
from .purchasing_models import PurchaseOrder
from .job_costing_services import calculate_job_cost
from .finance_report_views import FinanceReportsView
from .permissions import IsActiveStaff, active_staff_profile, permission_scope_division_ids, permission_scope_division_wide_ids


EXPORTS = {
    "material-rates": ("inventory.rate.view", "Material rate history"),
    "purchases": ("purchasing.order.view", "Purchase orders"),
    "stock": ("inventory.stock.view", "Stock movement ledger"),
    "job-costing": ("finance.cashbook.view", "Job costing"),
    "profitability": ("finance.cashbook.view", "Profitability readiness"),
}


def _safe_cell(value):
    text = "" if value is None else str(value)
    if text.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text
    return text


class OperationalExportView(APIView):
    """Permission-scoped PDF/XLSX/CSV exports; values come from source ledgers."""

    permission_classes = [IsActiveStaff]

    def get(self, request, dataset):
        if dataset not in EXPORTS:
            raise ValidationError({"dataset": "Unsupported export dataset."})
        profile = active_staff_profile(request.user)
        permission_code, title = EXPORTS[dataset]
        if dataset in {"job-costing", "profitability"}:
            allowed_ids = permission_scope_division_wide_ids(profile, permission_code)
            if dataset == "profitability" and allowed_ids == []:
                allowed_ids = permission_scope_division_wide_ids(profile, "finance.expense.record")
        else:
            allowed_ids = permission_scope_division_ids(profile, permission_code)
        if allowed_ids == []:
            raise PermissionDenied("Your role has no permission to export this dataset.")

        division = request.query_params.get("division")
        if division and allowed_ids is not None and str(division) not in {str(item) for item in allowed_ids}:
            raise PermissionDenied("The selected division is outside your permitted scope.")

        rows = self._rows(dataset, request, allowed_ids, division)
        if len(rows) > 10000:
            raise ValidationError({"detail": "Export is limited to 10,000 rows. Apply a division filter and retry."})

        output_format = str(request.query_params.get("export_format", "xlsx")).lower()
        if output_format not in {"xlsx", "pdf", "csv"}:
            raise ValidationError({"format": "Choose xlsx, pdf or csv."})
        headers = rows[0].keys() if rows else self._headers(dataset)
        filename = f"sadaco-{dataset}.{output_format}"
        if output_format == "csv":
            buffer = StringIO()
            writer = csv.writer(buffer)
            writer.writerow(headers)
            for row in rows:
                writer.writerow([_safe_cell(row.get(key)) for key in headers])
            response = HttpResponse(buffer.getvalue(), content_type="text/csv; charset=utf-8")
        elif output_format == "xlsx":
            try:
                from openpyxl import Workbook
                from openpyxl.styles import Font, PatternFill
            except ImportError:
                raise ValidationError({"format": "XLSX export dependency is not installed."})
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = dataset[:31]
            sheet.append(list(headers))
            for cell in sheet[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="26364A")
            for row in rows:
                sheet.append([_safe_cell(row.get(key)) for key in headers])
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
            for column in sheet.columns:
                letter = column[0].column_letter
                width = min(42, max(12, max(len(str(cell.value or "")) for cell in column) + 2))
                sheet.column_dimensions[letter].width = width
            output = BytesIO()
            workbook.save(output)
            response = HttpResponse(output.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        else:
            try:
                from reportlab.lib import colors
                from reportlab.lib.pagesizes import landscape, A4
                from reportlab.lib.styles import getSampleStyleSheet
                from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph
                from reportlab.lib.units import mm
            except ImportError:
                raise ValidationError({"format": "PDF export dependency is not installed."})
            output = BytesIO()
            document = SimpleDocTemplate(output, pagesize=landscape(A4), rightMargin=10*mm, leftMargin=10*mm)
            styles = getSampleStyleSheet()
            table_data = [[Paragraph(str(key), styles["BodyText"]) for key in headers]]
            for row in rows:
                table_data.append([Paragraph(_safe_cell(row.get(key)).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"), styles["BodyText"]) for key in headers])
            table = Table(table_data, repeatRows=1)
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#26364A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.lightgrey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
            ]))
            document.build([Paragraph(title, styles["Title"]), table])
            response = HttpResponse(output.getvalue(), content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        response["X-Export-Dataset"] = dataset
        response["X-Export-Rows"] = str(len(rows))
        return response

    def _headers(self, dataset):
        return {
            "material-rates": ["division", "material_code", "material", "brand", "thickness", "variant", "rate_type", "rate", "effective_from", "source_reference"],
            "purchases": ["division", "purchase_order", "supplier", "order_date", "expected_date", "status", "material_code", "material", "quantity", "unit_rate", "line_total"],
            "stock": ["division", "date", "material_code", "material", "movement_type", "direction", "quantity", "unit_rate", "job_number", "reference", "reason"],
            "job-costing": ["division", "job_number", "order_number", "department", "material_cost", "wastage_cost", "machine_cost", "labour_cost", "adjustments", "actual_cost", "estimate_cost", "variance", "complete"],
            "profitability": ["row_type", "division", "department", "sales_total", "receivables", "expenses", "supplier_payments", "job_cost_total", "gross_profit", "allocated_revenue", "department_job_cost", "department_gross_profit", "allocation_status", "unallocated_orders", "net_profit", "profit_status"],
        }[dataset]

    def _rows(self, dataset, request, allowed_ids, division):
        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")

        def parse_filter_date(name, value):
            if not value:
                return None
            try:
                parsed = date.fromisoformat(value)
            except (TypeError, ValueError):
                raise ValidationError({name: "Use a valid date in YYYY-MM-DD format."})
            if parsed.isoformat() != value:
                raise ValidationError({name: "Use a valid date in YYYY-MM-DD format."})
            return parsed

        parsed_from = parse_filter_date("date_from", date_from)
        parsed_to = parse_filter_date("date_to", date_to)
        if parsed_from and parsed_to and parsed_from > parsed_to:
            raise ValidationError({"date_to": "Must be on or after date_from."})
        def scope(qs, field="division_id"):
            if allowed_ids is not None:
                qs = qs.filter(**{f"{field}__in": allowed_ids})
            if division:
                qs = qs.filter(**{field: division})
            if date_from:
                qs = qs.filter(**{("effective_from" if dataset == "material-rates" else "movement_date" if dataset == "stock" else "order_date" if dataset == "purchases" else "created_at__date"): date_from})
            if date_to:
                qs = qs.filter(**{("effective_from__lte" if dataset == "material-rates" else "movement_date__lte" if dataset == "stock" else "order_date__lte" if dataset == "purchases" else "created_at__date__lte"): date_to})
            return qs

        if dataset == "material-rates":
            qs = MaterialRate.objects.select_related("material", "material__division")
            if allowed_ids is not None:
                qs = qs.filter(material__division_id__in=allowed_ids)
            if division:
                qs = qs.filter(material__division_id=division)
            if date_from:
                qs = qs.filter(effective_from__gte=date_from)
            if date_to:
                qs = qs.filter(effective_from__lte=date_to)
            return [{
                "division": r.material.division.name, "material_code": r.material.material_code,
                "material": r.material.name, "brand": r.material.brand,
                "thickness": r.material.thickness_specification, "variant": r.material.variant_colour,
                "rate_type": r.rate_type, "rate": str(r.rate), "effective_from": r.effective_from.isoformat(),
                "source_reference": r.source_reference,
            } for r in qs.order_by("material__division__name", "material__material_code", "-effective_from")[:10001]]

        if dataset == "purchases":
            qs = PurchaseOrder.objects.select_related("division", "supplier").prefetch_related("lines__material")
            if allowed_ids is not None:
                qs = qs.filter(division_id__in=allowed_ids)
            if division:
                qs = qs.filter(division_id=division)
            if date_from:
                qs = qs.filter(order_date__gte=date_from)
            if date_to:
                qs = qs.filter(order_date__lte=date_to)
            output = []
            for order in qs.order_by("-order_date")[:10001]:
                for line in order.lines.all():
                    output.append({"division": order.division.name, "purchase_order": order.purchase_order_number,
                        "supplier": order.supplier.name, "order_date": order.order_date.isoformat(),
                        "expected_date": order.expected_date.isoformat() if order.expected_date else "",
                        "status": order.status, "material_code": line.material.material_code,
                        "material": line.material.name, "quantity": str(line.quantity),
                        "unit_rate": str(line.unit_rate), "line_total": str(line.total_amount)})
            return output

        if dataset == "stock":
            qs = StockMovement.objects.select_related("division", "material", "job_card")
            if allowed_ids is not None:
                qs = qs.filter(division_id__in=allowed_ids)
            if division:
                qs = qs.filter(division_id=division)
            if date_from:
                qs = qs.filter(movement_date__gte=date_from)
            if date_to:
                qs = qs.filter(movement_date__lte=date_to)
            return [{"division": r.division.name, "date": r.movement_date.isoformat(),
                "material_code": r.material.material_code, "material": r.material.name,
                "movement_type": r.movement_type, "direction": r.direction,
                "quantity": str(r.quantity), "unit_rate": str(r.unit_rate) if r.unit_rate is not None else "",
                "job_number": r.job_card.job_number if r.job_card_id else "",
                "reference": r.reference, "reason": r.reason}
                for r in qs.order_by("-movement_date", "-created_at")[:10001]]

        if dataset == "job-costing":
            qs = JobCard.objects.select_related("division", "sales_order", "department")
            if allowed_ids is not None:
                qs = qs.filter(division_id__in=allowed_ids)
            if division:
                qs = qs.filter(division_id=division)
            if date_from:
                qs = qs.filter(sales_order__order_date__gte=date_from)
            if date_to:
                qs = qs.filter(sales_order__order_date__lte=date_to)
            output = []
            for job in qs.order_by("-created_at")[:10001]:
                cost = calculate_job_cost(job)
                output.append({"division": job.division.name, "job_number": job.job_number,
                    "order_number": job.sales_order.order_number, "department": job.department.name if job.department_id else "",
                    "material_cost": str(cost["material_cost"]), "wastage_cost": str(cost["wastage_cost"]),
                    "machine_cost": str(cost["machine_cost"]), "labour_cost": str(cost["labour_cost"]) if cost["labour_cost"] is not None else "",
                    "adjustments": str(cost["additional_cost"]), "actual_cost": str(cost["actual_cost"]) if cost["actual_cost"] is not None else "",
                    "estimate_cost": str(cost["estimated_cost"]) if cost["estimated_cost"] is not None else "", "variance": str(cost["cost_variance"]) if cost["cost_variance"] is not None else "",
                    "complete": "yes" if cost["complete"] else "no"})
            return output

        response = FinanceReportsView().get(request)
        if response.status_code >= 400:
            raise ValidationError({"detail": "Finance report could not be generated for this export."})
        division_rows = response.data.get("division_summary", [])
        department_rows = response.data.get("department_profitability", [])
        output = [{
            "row_type": "division", "division": row["division_name"], "department": "",
            "sales_total": row["sales_total"], "receivables": row["customer_receivables"],
            "expenses": row["expenses"], "supplier_payments": row["supplier_payments"],
            "job_cost_total": row["job_cost_total"] or "", "gross_profit": row["gross_profit"] or "",
            "allocated_revenue": "", "department_job_cost": "", "department_gross_profit": "",
            "allocation_status": "", "unallocated_orders": "",
            "net_profit": row["net_profit"] or "", "profit_status": row["profit_status"],
        } for row in division_rows]
        output.extend({
            "row_type": "department", "division": row["division_name"], "department": row["department_name"],
            "sales_total": "", "receivables": "", "expenses": "", "supplier_payments": "",
            "job_cost_total": "", "gross_profit": "", "allocated_revenue": row["allocated_revenue"],
            "department_job_cost": row["job_cost_total"] or "",
            "department_gross_profit": row["gross_profit"] or "",
            "allocation_status": row["allocation_status"],
            "unallocated_orders": row["unallocated_orders"],
            "net_profit": "", "profit_status": row["job_cost_status"],
        } for row in department_rows)
        return output
