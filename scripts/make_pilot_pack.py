"""Rebuild the two-page assignment PDF with ReportLab."""
import json
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "deliverables" / "Invoice-Desk-Pilot-Pack.pdf"
W, H = 595, 842
EDGE, BODY = 42, 511
INK, FOREST, MUTED, CREAM, RULE, MINT, AMBER = map(colors.HexColor, (
    "#172D23", "#153C2F", "#43584C", "#FAF8EE", "#D4DDD0", "#E6EFDD", "#FAECD3",
))


def text(doc, value, x, top, size=10, color=INK, face="Helvetica"):
    doc.setFillColor(color)
    doc.setFont(face, size)
    doc.drawString(x, H - top - size, value)


def paragraph(doc, value, x, top, width, size=10.5, leading=15, color=INK):
    style = ParagraphStyle("body", fontName="Helvetica", fontSize=size, leading=leading,
                           alignment=TA_LEFT, textColor=color)
    item = Paragraph(value, style)
    _, height = item.wrap(width, H)
    item.drawOn(doc, x, H - top - height)
    return top + height


def box(doc, x, top, width, height, fill, border=None):
    doc.setFillColor(fill)
    if border:
        doc.setStrokeColor(border)
    doc.roundRect(x, H - top - height, width, height, 9, fill=1, stroke=bool(border))


def rule(doc, top, start=EDGE, width=BODY):
    doc.setStrokeColor(RULE)
    doc.line(start, H - top, start + width, H - top)


def page(doc, number, label, title, intro):
    doc.setFillColor(CREAM)
    doc.rect(0, 0, W, H, fill=1, stroke=0)
    box(doc, EDGE, 35, 95, 24, FOREST)
    text(doc, "INVOICE DESK", EDGE + 11, 41, 9, colors.white, "Helvetica-Bold")
    text(doc, label, EDGE + 111, 42, 9, MUTED, "Helvetica-Bold")
    text(doc, title, EDGE, 74, 36, INK, "Times-Roman")
    paragraph(doc, intro, EDGE, 127, BODY, 11.5, 16, MUTED)
    rule(doc, 793)
    text(doc, "SIMPO.AI  /  FDE ASSIGNMENT  /  OPTION 3", EDGE, 804, 8, MUTED, "Helvetica-Bold")
    text(doc, f"{number} / 2", W - 67, 804, 8, MUTED, "Helvetica-Bold")


def section(doc, title, top):
    text(doc, title, EDGE, top, 19, INK, "Times-Roman")


def flow(doc, x, top, title, lines, background):
    width = 248
    box(doc, x, top, width, 105, background)
    text(doc, title, x + 13, top + 10, 10, FOREST, "Helvetica-Bold")
    for index, label in enumerate(lines, 1):
        text(doc, f"{index}.", x + 13, top + 14 + index * 18, 9, MUTED, "Helvetica-Bold")
        text(doc, label, x + 29, top + 14 + index * 18, 9.5)


def workflow(doc, outcomes):
    page(doc, 1, "PILOT PLAN", "From upload to verified entry",
         "A 30-day pilot for junior accounting staff handling INR vendor invoices. The review queue makes missing totals and future dates visible before anyone posts the invoice.")
    section(doc, "How the work changes", 169)
    flow(doc, EDGE, 202, "BEFORE", (
        "Vendor sends a PDF or photo.", "Junior staff retype the invoice in Tally or Excel.",
        "Staff file the PDF after entry.", "A vendor follow-up may expose the error.",), colors.white)
    flow(doc, EDGE + 263, 202, "WITH INVOICE DESK", (
        "Junior staff upload the PDF or image.", "NVIDIA extracts four fields into SQL.",
        "Staff verify flagged fields against the source.", "Staff enter cleared values in Tally or Excel.",), MINT)
    section(doc, "30-day pilot scorecard", 324)
    for order, (metric, definition, baseline, target) in enumerate((
        ("Full-invoice accuracy", "All four extracted fields match an independent manual reference before corrections.", "90 of 100", "At least 96 of 100"),
        ("Initial human review share", "Valid invoice uploads first flagged for staff review divided by 100 valid invoices.", "10 of 100", "At most 4 of 100"),
    )):
        top = 354 + order * 66
        rule(doc, top)
        text(doc, metric, EDGE, top + 7, 10, INK, "Helvetica-Bold")
        paragraph(doc, definition, EDGE, top + 23, 240, 9, 11.5, MUTED)
        text(doc, "ASSUMED BASELINE", EDGE + 262, top + 7, 8, MUTED, "Helvetica-Bold")
        text(doc, baseline, EDGE + 262, top + 22, 11, INK, "Helvetica-Bold")
        text(doc, "30-DAY TARGET", EDGE + 390, top + 7, 8, MUTED, "Helvetica-Bold")
        text(doc, target, EDGE + 390, top + 22, 11, FOREST, "Helvetica-Bold")
    paragraph(doc, "Use the first 100 consecutive valid invoices. An independent checker labels all 100 originals, including automatic passes. In week one, replace both assumed baselines using a comparable manual sample. Log rejected files separately and reconcile every upload. Pause posting and ask a supervisor to check any erroneous automatic pass.",
              EDGE, 487, BODY, 9.5, 13, MUTED)
    section(doc, "Five mock test outcomes", 552)
    summaries = {"AUTO_PROCESSED": "Auto-processed", "NEEDS_HUMAN_REVIEW": "Needs review"}
    notes = {"TOTAL_MISSING": "Total missing", "DATE_IN_FUTURE": "Future invoice date"}
    top = 581
    for item in outcomes["results"]:
        rule(doc, top)
        text(doc, item["case"], EDGE, top + 5, 9.5)
        text(doc, summaries[item["status"]], EDGE + 248, top + 5, 9.5, FOREST, "Helvetica-Bold")
        text(doc, notes[item["reasons"][0]] if item["reasons"] else "Passed validation", EDGE + 382, top + 5, 9.5, MUTED)
        top += 24
    rule(doc, top)
    paragraph(doc, "<b>Live Super VL run on 7 Dec 2026</b> &nbsp; 5 in = 3 auto-processed + 2 flagged. Four fields matched on 5 of 5 mock invoices. The pilot targets apply to the separate 100-invoice run.",
              EDGE, 712, BODY, 9.5, 13, MUTED)
    doc.showPage()


def guide(doc):
    page(doc, 2, "FRONTLINE GUIDE", "Clear a flagged invoice",
         "Open the invoice in the ledger and keep the original visible as you check the highlighted fields.")
    box(doc, EDGE, 170, BODY, 88, MINT)
    text(doc, "Read the outcome", EDGE + 14, 181, 13, FOREST, "Helvetica-Bold")
    paragraph(doc, "<b>Auto-processed</b> means the extraction passed the intake rules. Open the record and check the supplier, issue date, gross total and tax before entry. <b>Needs review</b> means hold the invoice and read the reason inside the record. <b>Reviewed</b> means a staff member saved a verified correction.",
              EDGE + 14, 204, BODY - 28, 10.5, 15)
    section(doc, "What to do with an exception", 284)
    rows = (
        ("Total missing", "Look for the final invoice total on every page, including tax. If the amount is obscured, request a readable copy from the vendor. Leave the item in review until you have evidence."),
        ("Invoice date in the future", "Check the invoice issue date against the business date shown in the desk. Check that you are reading the issue-date line. If the source really is future-dated, request a corrected invoice or send it to the supervisor."),
        ("Other missing fields or extraction failure", "Check the source before filling the fields. Enter 0.00 tax only if the invoice explicitly confirms zero tax. If the original is unreadable or the vendor is unclear, request a new copy."),
        ("Rejected file", "Read the rejection in the ledger. Ask for an unlocked, legible PDF, PNG or JPEG within 12 MiB, then upload it. The rejected attempt keeps its own SQL outcome."),
    )
    top = 316
    for title, body in rows:
        rule(doc, top)
        paragraph(doc, escape(title), EDGE, top + 10, 157, 10.5, 14, FOREST)
        paragraph(doc, body, EDGE + 164, top + 10, BODY - 164, 10.5, 14)
        top += 69
    section(doc, "Save or hand off", 606)
    paragraph(doc, "Enter the verified values, your name and a short note about what you checked or which corrected copy you used. Click <b>Save review</b>. Confirm the row is <b>Reviewed</b> before entering the values in Tally or Excel. The original values and flags stay visible in the SQL audit.",
              EDGE, 635, BODY, 10.5, 15)
    box(doc, EDGE, 703, BODY, 67, AMBER)
    paragraph(doc, "<b>Escalate to the accounts supervisor the same business day</b> if the vendor disputes the value, the source conflicts with the record, or you cannot verify the total or issue date. Share the upload ID, original invoice and reason. Leave it in <b>Needs review</b> while you wait.",
              EDGE + 14, 714, BODY - 28, 10, 13.5)
    doc.showPage()


if __name__ == "__main__":
    data = json.loads((OUT.parent / "model-comparison.json").read_text(encoding="utf-8"))
    doc = canvas.Canvas(str(OUT), pagesize=(W, H), invariant=1)
    doc.setTitle("Invoice Desk | Pilot Pack")
    doc.setAuthor("Invoice Desk")
    workflow(doc, data["models"]["vision"])
    guide(doc)
    doc.save()
