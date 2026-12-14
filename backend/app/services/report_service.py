import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.schemas.reconstruction import EngineeringValidationReport


def generate_validation_pdf_bytes(report: EngineeringValidationReport) -> bytes:
    """Render an EngineeringValidationReport into a structured ReportLab PDF document."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        leftMargin=0.65 * inch,
        rightMargin=0.65 * inch,
        topMargin=0.65 * inch,
        bottomMargin=0.65 * inch,
        title=f"RIVIVO Geometry Validation Report - {report.reconstruction_id[:8]}",
    )

    styles = getSampleStyleSheet()
    title_style = styles["Heading1"]
    h2_style = styles["Heading2"]
    body_style = styles["BodyText"]
    body_style.fontSize = 9
    body_style.leading = 12

    elements = [
        Paragraph("RIVIVO Engineering Geometry Validation Report", title_style),
        Spacer(1, 6),
        Paragraph(
            f"<b>Report ID:</b> {report.report_id} &nbsp;|&nbsp; "
            f"<b>Reconstruction ID:</b> {report.reconstruction_id} &nbsp;|&nbsp; "
            f"<b>Generated:</b> {report.generated_at_utc}",
            body_style,
        ),
        Paragraph(
            f"<b>Artifact:</b> {report.artifact_kind} &nbsp;|&nbsp; "
            f"<b>Origin:</b> {report.data_origin} &nbsp;|&nbsp; "
            f"<b>Synthetic Fixture:</b> {'YES (Not a physical product)' if report.is_synthetic_test_fixture else 'No'}",
            body_style,
        ),
        Paragraph(
            f"<b>Overall Validation Status:</b> {report.overall_status.upper()} &nbsp;|&nbsp; "
            f"<b>Calibration:</b> {report.calibration_status} ({report.model_units}) &nbsp;|&nbsp; "
            f"<b>Manufacturing Ready:</b> False &nbsp;|&nbsp; "
            f"<b>Structural Safety Verified:</b> False",
            body_style,
        ),
        Spacer(1, 10),
    ]

    if report.geometry_stats:
        stats = report.geometry_stats
        dims = stats.bounding_box.dimensions if stats.bounding_box else ["N/A", "N/A", "N/A"]
        elements.append(Paragraph("1. Geometry Statistics & Calibration Provenance", h2_style))
        stats_rows = [
            ["Metric", "Value"],
            ["Geometry Type", stats.geometry_type],
            ["Vertices / Faces", f"{stats.vertex_count} vertices / {stats.face_count} faces"],
            ["Degenerate / Duplicate Faces", f"{stats.degenerate_face_count} degenerate / {stats.duplicate_face_count} duplicate"],
            ["Duplicate Vertices", str(stats.duplicate_vertex_count)],
            ["Connected Components", str(stats.connected_components if stats.connected_components is not None else "N/A")],
            ["Normals / Winding", f"Valid={stats.valid_normals} / Winding={stats.consistent_winding}"],
            ["Watertight / Closed Volume", f"Watertight={stats.is_watertight} / Volume={stats.is_valid_volume}"],
            ["Bounding Box (X x Y x Z)", f"{dims} ({stats.model_units})"],
        ]
        if report.scale_calibration_record:
            cal = report.scale_calibration_record
            stats_rows.append(
                [
                    "Calibration Provenance",
                    f"{cal.provenance}: {cal.reference_value} {cal.reference_units} on {cal.reference_axis} (factor {cal.scale_factor})",
                ]
            )
        t_stats = Table(stats_rows, colWidths=[2.2 * inch, 4.9 * inch])
        t_stats.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0e2a35")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        elements.extend([t_stats, Spacer(1, 10)])

    elements.append(Paragraph("2. Geometry Validation Checks", h2_style))
    check_rows = [["Check", "Status", "Details"]]
    for chk in report.checks:
        check_rows.append(
            [
                Paragraph(chk.name, body_style),
                chk.status.upper(),
                Paragraph(chk.details, body_style),
            ]
        )
    t_checks = Table(check_rows, colWidths=[1.8 * inch, 1.2 * inch, 4.1 * inch])
    t_checks.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0e2a35")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    elements.extend([t_checks, Spacer(1, 10)])

    if report.dimensional_comparisons:
        elements.append(Paragraph("3. Dimensional Comparison", h2_style))
        dim_rows = [["Reference Name", "Model Value", "Measured", "Deviation", "Status"]]
        for d in report.dimensional_comparisons:
            dev_str = (
                f"{d.absolute_deviation} {d.measured_units} ({d.percentage_deviation}%)"
                if d.absolute_deviation is not None and d.percentage_deviation is not None
                else "N/A (uncalibrated)"
            )
            dim_rows.append(
                [
                    Paragraph(f"{d.name} ({d.axis})", body_style),
                    Paragraph(f"{d.model_value} {d.model_units}<br/>[{d.model_value_provenance}]", body_style),
                    Paragraph(f"{d.measured_value} {d.measured_units}<br/>[{d.measured_provenance}]", body_style),
                    Paragraph(dev_str, body_style),
                    d.status,
                ]
            )
        t_dims = Table(dim_rows, colWidths=[1.6 * inch, 1.45 * inch, 1.35 * inch, 1.45 * inch, 1.25 * inch])
        t_dims.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0e2a35")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        elements.extend([t_dims, Spacer(1, 10)])

    elements.append(Paragraph("4. Warnings, Limitations & Unverified Properties", h2_style))
    for label, items in [
        ("Errors", report.errors),
        ("Warnings", report.warnings),
        ("Limitations", report.limitations),
        ("Unverified Engineering Properties", report.unverified_properties),
    ]:
        if items:
            elements.append(Paragraph(f"<b>{label}:</b>", body_style))
            for item in items:
                elements.append(Paragraph(f"- {item}", body_style))
            elements.append(Spacer(1, 4))

    doc.build(elements)
    return buffer.getvalue()
