from io import BytesIO

from django.core.files.storage import default_storage
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether, Image,
)


def _money(value, currency):
    if value is None:
        return "—"
    return f"{currency} {value:,.2f}"


def _safe(value):
    return escape(str(value or ""))


def _stored_image(stored_file, width, height):
    if not stored_file or not stored_file.mime_type.startswith("image/"):
        return None
    try:
        with default_storage.open(stored_file.storage_key, "rb") as handle:
            payload = handle.read()
        image = Image(BytesIO(payload), width=width, height=height, kind="proportional")
        image.hAlign = "LEFT"
        return image
    except (OSError, ValueError):
        return None


def build_quotation_pdf(quotation):
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, rightMargin=16 * mm, leftMargin=16 * mm,
        topMargin=15 * mm, bottomMargin=15 * mm,
        title=f"Quotation {quotation.quotation_number}",
        author=quotation.division.legal_name or quotation.division.name,
    )
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="SmallMuted", parent=styles["Normal"], fontSize=8, leading=10, textColor=colors.HexColor("#555555")))
    styles.add(ParagraphStyle(name="Right", parent=styles["Normal"], alignment=TA_RIGHT))
    story = []
    division = quotation.division
    company = division.legal_name or division.name
    logo = _stored_image(division.logo_file, 25 * mm, 18 * mm)
    if logo:
        # A4 content width is 178 mm with the 16 mm side margins above.
        header = Table([[logo, Paragraph(_safe(company), styles["Title"])]], colWidths=[30 * mm, 148 * mm])
        header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        story.append(header)
    else:
        story.append(Paragraph(_safe(company), styles["Title"]))
    header_lines = [division.address, division.phone, division.email, division.website, f"GSTIN: {division.gst_number}" if division.gst_number else ""]
    header_text = "<br/>".join(_safe(line) for line in header_lines if line)
    if header_text:
        story.append(Paragraph(header_text, styles["SmallMuted"]))
    story.extend([Spacer(1, 8 * mm), Paragraph("QUOTATION", styles["Heading1"])])
    details = [
        [Paragraph(f"<b>Quotation No.</b><br/>{_safe(quotation.quotation_number)}", styles["Normal"]),
         Paragraph(f"<b>Issue Date</b><br/>{_safe(quotation.issue_date or '—')}", styles["Normal"]),
         Paragraph(f"<b>Valid Until</b><br/>{_safe(quotation.valid_until or '—')}", styles["Normal"])],
        [Paragraph(f"<b>Customer</b><br/>{_safe(quotation.customer.display_name)}", styles["Normal"]),
         Paragraph(f"<b>Mobile</b><br/>{_safe(quotation.customer.mobile or '—')}", styles["Normal"]),
         Paragraph(f"<b>Email</b><br/>{_safe(quotation.customer.email or '—')}", styles["Normal"])],
    ]
    if quotation.customer.address:
        details.append([Paragraph(f"<b>Address</b><br/>{_safe(quotation.customer.address)}", styles["Normal"]), "", ""])
    detail_table = Table(details, colWidths=[58 * mm, 58 * mm, 58 * mm])
    detail_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#BBBBBB")),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#DDDDDD")),
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.extend([detail_table, Spacer(1, 6 * mm)])
    rows = [["#", "Product / Description", "Dimensions", "Qty", "Unit Price", "Amount"]]
    for item in quotation.items.all().order_by("line_number"):
        dimensions = item.dimensions or {}
        dim_text = ", ".join(f"{_safe(k)}: {_safe(v)}" for k, v in dimensions.items()) or "—"
        component_lines = []
        for label, field in [
            ("Material", "material_cost"), ("Labour", "labour_cost"),
            ("Machine", "machine_cost"), ("Finishing", "finishing_cost"),
            ("Packing", "packing_cost"),
            ("Delivery / Installation", "delivery_installation_cost"),
        ]:
            value = getattr(item, field)
            if value is not None:
                component_lines.append(f"{label}: {_money(value, quotation.currency)}")
        description = _safe(item.description)
        if component_lines:
            description += "<br/><font size='7' color='#555555'>" + "<br/>".join(_safe(line) for line in component_lines) + "</font>"
        product_image = _stored_image(item.image_file, 22 * mm, 18 * mm)
        description_cell = [product_image, Paragraph(description, styles["SmallMuted"])] if product_image else Paragraph(description, styles["SmallMuted"])
        rows.append([
            str(item.line_number),
            description_cell,
            Paragraph(dim_text, styles["SmallMuted"]),
            f"{item.quantity:,.3f} {_safe(item.unit)}",
            _money(item.unit_price, quotation.currency),
            _money(item.line_total, quotation.currency),
        ])
    item_table = Table(rows, repeatRows=1, colWidths=[7 * mm, 43 * mm, 34 * mm, 20 * mm, 37 * mm, 37 * mm])
    item_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#263746")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CCCCCC")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.extend([item_table, Spacer(1, 5 * mm)])
    totals = [
        ["Subtotal", _money(quotation.subtotal, quotation.currency)],
        ["Discount", _money(quotation.discount_amount, quotation.currency)],
    ]
    if quotation.tax_rate is not None:
        totals.append([f"Tax ({quotation.tax_rate}%)", _money(quotation.tax_amount, quotation.currency)])
    totals.append(["Total", _money(quotation.total_amount, quotation.currency)])
    total_table = Table(totals, colWidths=[45 * mm, 45 * mm], hAlign="RIGHT")
    total_table.setStyle(TableStyle([
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("LINEABOVE", (0, -1), (-1, -1), 1, colors.HexColor("#263746")),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.extend([total_table, Spacer(1, 7 * mm)])
    if quotation.terms:
        story.append(KeepTogether([Paragraph("Terms & Conditions", styles["Heading3"]), Paragraph(_safe(quotation.terms), styles["BodyText"])]))
        story.append(Spacer(1, 4 * mm))
    if quotation.notes:
        story.append(KeepTogether([Paragraph("Notes", styles["Heading3"]), Paragraph(_safe(quotation.notes), styles["BodyText"])]))
    doc.build(story)
    return buffer.getvalue()
