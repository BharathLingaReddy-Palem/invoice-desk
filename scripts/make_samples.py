"""Regenerate the five fictitious invoices. Run from the repository root."""
import json
import random
import tempfile
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageEnhance, ImageFilter
from reportlab.lib import colors
from reportlab.pdfgen import canvas


SAMPLES = Path(__file__).resolve().parents[1] / "samples"
INK = "#182523"
GRAY = "#475A54"


def line(doc, x, y, value, size=11, color=INK, bold=False):
    doc.setFillColor(colors.HexColor(color))
    doc.setFont("Helvetica-Bold" if bold else "Helvetica", size)
    doc.drawString(x, y, value)


def rectangle(doc, x, y, w, h, color):
    doc.setFillColor(colors.HexColor(color))
    doc.rect(x, y, w, h, fill=1, stroke=0)


def invoice(path, item, index):
    fields = item["fields"]
    heading = ("#0B513E", "#463857", "#874632", "#31446D", "#246568")[index]
    doc = canvas.Canvas(str(path), pagesize=(560, 650), invariant=1)
    doc.setTitle(f"Mock Invoice {index + 1}")
    rectangle(doc, 0, 520, 560, 130, heading)
    line(doc, 38, 609, fields["vendor_name"], 24, "#FFFFFF", True)
    line(doc, 38, 576, f"INVOICE   /   MOCK-{index + 310}", 13, "#FFFFFF", True)
    line(doc, 38, 548, "Fictional practice invoice", 10, "#FFFFFF")
    line(doc, 38, 480, "Supplier details", 10, GRAY, True)
    if index != 1:
        line(doc, 38, 457, f"Vendor: {fields['vendor_name']}", 12)
    else:
        line(doc, 38, 457, "Unit 04, Market Crossing", 12)
    line(doc, 38, 433, f"Invoice date: {fields['invoice_date']}", 12)
    line(doc, 328, 480, "Bill to", 10, GRAY, True)
    line(doc, 328, 457, "Sample Ledger Services", 12)
    line(doc, 328, 433, f"Due date: {('2099-03-03' if index == 3 else '2026-12-21')}", 12)
    rectangle(doc, 38, 365, 484, 32, "#E9EFEC")
    for x, label in [(50, "Description"), (328, "Qty"), (428, "Amount (INR)")]:
        line(doc, x, 377, label, 10, INK, True)
    descriptions = ("Office stationery", "Office replenishment", "Packing sleeves", "Maintenance visit", "Design services")
    subtotals = ("1,000.00", "2,000.00", "400.00", "5,000.00", "4,500.00")
    line(doc, 50, 338, descriptions[index])
    line(doc, 328, 338, "1")
    line(doc, 428, 338, subtotals[index])
    if index == 4:
        line(doc, 38, 270, "See page 2 for the final invoice total and tax.", 12, GRAY)
        line(doc, 38, 45, "MOCK DOCUMENT   /   1 OF 2", 9, GRAY, True)
        doc.showPage()
        rectangle(doc, 0, 535, 560, 115, heading)
        line(doc, 38, 600, "Invoice summary", 24, "#FFFFFF", True)
        line(doc, 38, 564, "MOCK-314   /   2 OF 2", 13, "#FFFFFF", True)
    line(doc, 270, 250, f"Subtotal: INR {subtotals[index]}", 12)
    line(doc, 270, 221, f"Tax amount: INR {float(fields['tax_amount']):,.2f}", 12)
    rectangle(doc, 260, 160, 262, 42, heading)
    line(doc, 273, 176, "Grand total:", 13, "#FFFFFF", True)
    if fields["total_amount"] is not None:
        line(doc, 382, 176, f"INR {float(fields['total_amount']):,.2f}", 13, "#FFFFFF", True)
    else:
        rectangle(doc, 382, 171, 122, 22, "#272727")
    line(doc, 38, 45, "MOCK DOCUMENT   /   INR", 9, GRAY, True)
    doc.save()


def scan(pdf, output):
    with pdfium.PdfDocument(pdf) as doc:
        page = doc[0]
        bitmap = page.render(scale=1.7)
        source = bitmap.to_pil().convert("RGB")
        bitmap.close()
        page.close()
    source = ImageEnhance.Color(source).enhance(0.28)
    desk = Image.new("RGB", (source.width + 100, source.height + 118), "#DDD8CA")
    desk.paste(source, (49, 52))
    desk = desk.rotate(-3, expand=True, resample=Image.Resampling.BICUBIC, fillcolor="#D1CCBB")
    desk = desk.filter(ImageFilter.GaussianBlur(0.5))
    rng = random.Random(27)
    noise = Image.frombytes("L", desk.size, rng.randbytes(desk.width * desk.height)).convert("RGB")
    Image.blend(desk, noise, 0.043).save(output, quality=87)


def main():
    examples = json.loads((SAMPLES / "expected.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as temp:
        for index, item in enumerate(examples):
            output = SAMPLES / item["file"]
            if output.suffix == ".jpg":
                source = Path(temp) / "scan.pdf"
                invoice(source, item, index)
                scan(source, output)
            else:
                invoice(output, item, index)


if __name__ == "__main__":
    main()
