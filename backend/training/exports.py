"""Excel and PDF renderings of the admin report."""
import io
from datetime import datetime

from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

BRAND = "1D4ED8"


def _fmt(v):
    if isinstance(v, datetime):
        return timezone.localtime(v).strftime("%d %b %Y %H:%M")
    if v is None:
        return "—"
    if isinstance(v, bool):
        return "Yes" if v else "No"
    return v


def _pct(v):
    return "—" if v is None else f"{v}%"


# ------------------------------------------------------------------ Excel
def to_excel(report, filters_text):
    wb = Workbook()
    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor=BRAND)

    def sheet(ws, title, headers, rows):
        ws.title = title
        ws.append(headers)
        for c in ws[1]:
            c.font, c.fill = head_font, head_fill
            c.alignment = Alignment(vertical="center")
        for r in rows:
            ws.append([_fmt(x) if isinstance(x, (datetime, bool)) or x is None else x for x in r])
        for i, h in enumerate(headers, 1):
            width = max([len(str(h))] + [len(str(ws.cell(row=j, column=i).value or "")) for j in range(2, ws.max_row + 1)])
            ws.column_dimensions[get_column_letter(i)].width = min(max(width + 2, 10), 60)
        ws.freeze_panes = "A2"

    s = report["summary"]
    ws = wb.active
    ws.title = "Summary"
    ws.append(["Training report"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([filters_text])
    ws.append([f"Generated {_fmt(report['generated_at'])}"])
    ws.append([])
    for label, value in [
        ("Employees", s["employees"]), ("Active employees", s["active_employees"]),
        ("Tests submitted", s["submitted"]), ("Tests passed (all correct)", s["passed"]),
        ("Pass rate", _pct(s["pass_rate"])), ("Average score", _pct(s["avg_score"])),
        ("Reviews completed", s["reviewed"]), ("Promotions", s["promotions"]),
        ("Approvals", s["approvals"]), ("Retakes requested", s["retakes"]), ("Pending review now", s["pending_now"]),
    ]:
        ws.append([label, value])
    ws.append([])
    ws.append(["Employees by level"])
    ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
    for lvl, n in report["by_level"].items():
        ws.append([lvl, n])
    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 14

    sheet(wb.create_sheet(), "Trainings",
          ["Training", "Started", "In progress", "Pending review", "Retake", "Completed", "Completion %",
           "Tests submitted", "Pass %", "First-try pass %", "Avg score %"],
          [[m["title"], m["started"], m["in_progress"], m["pending"], m["retake"], m["completed"],
            m["completion_rate"], m["submitted"], m["pass_rate"], m["first_try_pass_rate"], m["avg_score"]]
           for m in report["modules"]])
    sheet(wb.create_sheet(), "Promotions",
          ["Employee", "Email", "From", "To", "Training", "Score", "Reviewed by", "Reviewed at", "Remarks"],
          [[p["employee"], p["email"], p["from_level"], p["to_level"], p["module"], p["score"], p["reviewed_by"],
            p["reviewed_at"], p["remarks"]] for p in report["all_promotions"]])
    sheet(wb.create_sheet(), "Test attempts",
          ["Employee", "Email", "Level now", "Training", "Attempt", "Score", "Total", "Passed", "Submitted",
           "Review", "Reviewed by", "Reviewed at", "Remarks"],
          [[a["employee"], a["email"], a["level_now"], a["module"], a["attempt_no"], a["score"], a["total"],
            a["passed"], a["submitted_at"], a["review_status"], a["reviewed_by"], a["reviewed_at"], a["remarks"]]
           for a in report["attempts"]])
    sheet(wb.create_sheet(), "Supervisors", ["Supervisor", "Reviews", "Promoted", "Approved", "Retakes"],
          [[r["name"], r["reviews"], r["promoted"], r["approved"], r["rejected"]] for r in report["supervisors"]])
    sheet(wb.create_sheet(), "Employees", ["Name", "Email", "Mobile", "Level", "Active", "Joined"],
          [[e["name"], e["email"], e["mobile"], e["level"], e["active"], e["joined"]] for e in report["employee_rows"]])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ PDF
def to_pdf(report, filters_text):
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm, title="Training report")
    styles = getSampleStyleSheet()
    small = styles["BodyText"].clone("small", fontSize=8, leading=10)
    h2 = styles["Heading2"].clone("h2", textColor=colors.HexColor("#0f172a"), spaceBefore=10)

    def table(headers, rows, widths=None):
        data = [headers] + [[Paragraph(str(_fmt(c)), small) for c in r] for r in rows] if rows else [headers, ["No data"] + [""] * (len(headers) - 1)]
        t = Table(data, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#" + BRAND)),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#e2e8f0")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        return t

    s = report["summary"]
    story = [
        Paragraph("Training report", styles["Title"]),
        Paragraph(f"{filters_text} — generated {_fmt(report['generated_at'])}", styles["BodyText"]),
        Spacer(1, 6),
        Paragraph("Summary", h2),
        table(["Employees", "Tests submitted", "Pass rate", "Avg score", "Promotions", "Approvals", "Retakes", "Pending now"],
              [[s["employees"], s["submitted"], _pct(s["pass_rate"]), _pct(s["avg_score"]), s["promotions"],
                s["approvals"], s["retakes"], s["pending_now"]]]),
        Paragraph("Employees by level", h2),
        table(list(report["by_level"].keys()), [list(report["by_level"].values())]),
        Paragraph("Trainings", h2),
        table(["Training", "Started", "In progress", "Pending", "Retake", "Completed", "Completion", "Submitted",
               "Pass rate", "1st-try pass", "Avg score"],
              [[m["title"], m["started"], m["in_progress"], m["pending"], m["retake"], m["completed"],
                _pct(m["completion_rate"]), m["submitted"], _pct(m["pass_rate"]), _pct(m["first_try_pass_rate"]),
                _pct(m["avg_score"])] for m in report["modules"]],
              widths=[52 * mm] + [21 * mm] * 10),
        Paragraph(f"Promotions ({report['promotions_total']})", h2),
        table(["Employee", "From", "To", "Training", "Score", "Reviewed by", "Date", "Remarks"],
              [[p["employee"], p["from_level"], p["to_level"], p["module"], p["score"], p["reviewed_by"],
                p["reviewed_at"], p["remarks"]] for p in report["all_promotions"]],
              widths=[40 * mm, 14 * mm, 14 * mm, 34 * mm, 16 * mm, 34 * mm, 30 * mm, 87 * mm]),
        Paragraph("Supervisor activity", h2),
        table(["Supervisor", "Reviews", "Promoted", "Approved", "Retakes"],
              [[r["name"], r["reviews"], r["promoted"], r["approved"], r["rejected"]] for r in report["supervisors"]]),
    ]

    def footer(canvas, doc_):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#94a3b8"))
        canvas.drawRightString(doc_.pagesize[0] - 14 * mm, 8 * mm, f"Page {doc_.page}")
        canvas.drawString(14 * mm, 8 * mm, "Dojo 2.0")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


# ------------------------------------------------------------------ Review history
# (header, key, pdf width in mm; 0 = Excel only)
HISTORY_COLS = [
    ("Emp ID", "employee_id", 14), ("Employee", "employee", 34), ("Email", "email", 0), ("Level now", "level_now", 16), ("Training", "module", 32),
    ("Attempt", "attempt_no", 14), ("Score", "score", 14), ("Passed", "passed", 0), ("Submitted", "submitted_at", 0),
    ("Decision", "decision", 26), ("Level change", "level_change", 20), ("Reviewed by", "reviewed_by", 30),
    ("Reviewed at", "reviewed_at", 30), ("Remarks", "remarks", 52),
]


PENDING_COLS = [
    ("Emp ID", "employee_id", 16), ("Employee", "employee", 36), ("Email", "email", 44), ("Level now", "level_now", 16),
    ("Training", "module", 36), ("Attempt", "attempt_no", 14), ("Score", "score", 14), ("Submitted", "submitted_at", 34),
    ("Waiting (days)", "waiting_days", 18),
]

SUPERVISOR_COLS = [
    ("Name", "name", 40), ("Email", "email", 52), ("Mobile", "mobile", 26), ("Status", "status", 18),
    ("Reviews done", "reviews", 20), ("Added on", "joined", 34), ("Last login", "last_login", 34),
]


def history_export(kind, rows, filters_text):
    return table_export(kind, "Review history", HISTORY_COLS, rows, filters_text, "reviews")


EMPLOYEE_COLS = [
    ("Emp ID", "employee_id", 16), ("Name", "name", 34), ("Email", "email", 40), ("Mobile", "mobile", 22), ("Level", "level", 22),
    ("Status", "status", 16), ("Trainings completed", "completed", 0), ("Father's name", "father_name", 0),
    ("ID proof", "id_type", 0), ("ID number", "id_number", 0), ("Address", "address", 0), ("State", "state", 26),
    ("PIN code", "pincode", 0), ("Registered", "joined", 28), ("Last login", "last_login", 28),
]


def employee_export(kind, rows, filters_text):
    return table_export(kind, "Employees", EMPLOYEE_COLS, rows, filters_text, "employees")


def table_export(kind, title, cols, rows, filters_text, noun):
    """One-table Excel (all columns) or landscape PDF (columns with a PDF width)."""
    generated = _fmt(timezone.now())
    if kind == "xlsx":
        wb = Workbook()
        ws = wb.active
        ws.title = title[:31]
        ws.append([title])
        ws["A1"].font = Font(bold=True, size=14)
        ws.append([filters_text])
        ws.append([f"{len(rows)} {noun}, generated {generated}"])
        ws.append([])
        ws.append([c[0] for c in cols])
        for c in ws[5]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor=BRAND)
        for r in rows:
            ws.append([_fmt(r[k]) if isinstance(r[k], (datetime, bool)) else r[k] for _, k, _ in cols])
        for i, (h, k, _) in enumerate(cols, 1):
            width = max([len(h)] + [len(str(_fmt(r[k]))) for r in rows])
            ws.column_dimensions[get_column_letter(i)].width = min(max(width + 2, 10), 60)
        ws.freeze_panes = "A6"
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm, title=title)
    styles = getSampleStyleSheet()
    small = styles["BodyText"].clone("small", fontSize=7.5, leading=9.5)
    pdf_cols = [c for c in cols if c[2]]
    data = [[c[0] for c in pdf_cols]] + [[Paragraph(str(_fmt(r[k])), small) for _, k, _ in pdf_cols] for r in rows]
    if not rows:
        data.append([f"No {noun} match these filters."] + [""] * (len(pdf_cols) - 1))
    scale = 270 / sum(w for *_, w in pdf_cols)  # fit the printable width of landscape A4
    t = Table(data, colWidths=[w * scale * mm for *_, w in pdf_cols], repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#" + BRAND)),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#e2e8f0")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story = [Paragraph(title, styles["Title"]),
             Paragraph(f"{filters_text} - {len(rows)} {noun} - generated {generated}", styles["BodyText"]),
             Spacer(1, 8), t]
    doc.build(story)
    return buf.getvalue()
