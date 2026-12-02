"""Generate a synthetic tea export packet (invoice, packing list, draft B/L) from a small JSON spec.

Writes samples/<id>_invoice.pdf, samples/<id>_packing_list.pdf, samples/<id>_bill_of_lading.pdf
and a machine-readable answer key samples/answers/<id>.json.

Usage (from the project root):
    python tools/make_packet.py specs/p03.json
    python tools/make_packet.py specs/*.json
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
ANSWERS = SAMPLES / "answers"

DOCS = ("invoice", "packing_list", "bill_of_lading")
OVERRIDABLE = {
    "consignee_name", "port_of_loading", "port_of_discharge", "vessel_and_voyage",
    "total_quantity", "total_packages", "total_net_weight", "total_gross_weight",
    "total_value", "document_date",
}
# Which documents normally carry which compared field (matches auditor/compare.py).
CARRIES = {
    "document_number": DOCS, "document_date": DOCS, "consignee_name": DOCS,
    "port_of_loading": DOCS, "port_of_discharge": DOCS, "vessel_and_voyage": DOCS,
    "total_quantity": DOCS, "total_packages": DOCS,
    "total_net_weight": ("invoice", "packing_list"),
    "total_gross_weight": DOCS, "total_value": ("invoice",),
}

DEFAULT = {
    "exporter": "Lanka Leaf Exports (Pvt) Ltd",
    "exporter_address": "45 Galle Road, Colombo 03, Sri Lanka",
    "consignee_name": "Thames Tea Traders Ltd",
    "consignee_address": "12 Wharf Lane, London E14 9XX, United Kingdom",
    "invoice_no": "LLE/2026/0142", "pl_no": "PL/2026/0142", "bl_no": "OSL-CMB-260412",
    "buyer_ref": "PO-GB-7781", "date": "20 November 2026", "bl_date": "22 November 2026",
    "vessel": "MV Ocean Star", "voyage": "026E",
    "pol": "Colombo, Sri Lanka", "pod": "Felixstowe, United Kingdom",
    "container": "1 x 40' HC, MSKU4471290", "seal": "LK558831", "incoterm": "FOB Colombo",
    "certificates": ["Certificate of Origin No. CO-2026-55120",
                     "Tea Board Export Permit No. TB/EX/2026/3391"],
    "lots": [
        {"desc": "Ceylon Black Tea, plain, 100 g retail packs, HS 0902.30", "packs": 12000,
         "per_carton": 24, "net": 1200.0, "gross": 1450.0, "price": 1.80},
        {"desc": "Ceylon Black Tea, plain, 100 g retail packs (second lot, BOP grade)", "packs": 6000,
         "per_carton": 24, "net": 600.0, "gross": 725.0, "price": 1.90},
    ],
}

STYLES = {
    "classic": {
        "consignee": "Consignee", "pod": "Port of Discharge", "pol": "Port of Loading",
        "vessel": "Vessel / Voyage", "net": "Net wt (kg)", "gross": "Gross wt (kg)",
        "qty": "Qty (packs)", "goods": "Description of goods", "price": "Unit price (USD)",
        "amount": "Amount (USD)", "total": "TOTAL", "exporter": "Exporter",
    },
    "compact": {
        "consignee": "Buyer / Consignee", "pod": "Destination Port", "pol": "Loading Port",
        "vessel": "Vessel", "net": "N.W. (kgs)", "gross": "G.W. (kgs)",
        "qty": "Pcs", "goods": "Goods", "price": "Rate USD",
        "amount": "Total USD", "total": "Grand Total", "exporter": "Seller",
    },
}

ss = getSampleStyleSheet()
NORM = ParagraphStyle("n", parent=ss["Normal"], fontSize=9.5, leading=12)
SMALL = ParagraphStyle("s", parent=ss["Normal"], fontSize=8.5, leading=11)
TITLE = ParagraphStyle("t", parent=ss["Title"], fontSize=18, spaceAfter=4)
NOTE = ParagraphStyle("note", parent=ss["Normal"], fontSize=7.5, textColor=colors.grey)
BOX = [("BOX", (0, 0), (-1, -1), 0.8, colors.black), ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.grey),
       ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 6),
       ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]


def num(text: str) -> float:
    return float("".join(c for c in str(text) if c.isdigit() or c == "."))


def money(x: float) -> str:
    return f"{x:,.2f}"


def whole(x: float) -> str:
    return f"{int(round(x)):,}"


def build_model(spec: dict[str, Any]) -> dict[str, Any]:
    """Merge defaults, compute totals, and apply the spec's seeded errors per document."""
    s = {**copy.deepcopy(DEFAULT), **spec.get("shipment", {})}
    lots = s["lots"]
    for lot in lots:
        lot["cartons"] = lot["packs"] // lot["per_carton"]
    base = {
        "document_date": s["date"], "consignee_name": s["consignee_name"],
        "port_of_loading": s["pol"], "port_of_discharge": s["pod"],
        "vessel_and_voyage": f"{s['vessel']} / {s['voyage']}",
        "total_quantity": whole(sum(l["packs"] for l in lots)),
        "total_packages": whole(sum(l["cartons"] for l in lots)),
        "total_net_weight": money(sum(l["net"] for l in lots)),
        "total_gross_weight": money(sum(l["gross"] for l in lots)),
        "total_value": money(sum(l["packs"] * l["price"] for l in lots)),
    }
    docs = {d: {"fields": dict(base), "lots": copy.deepcopy(lots), "number": n}
            for d, n in zip(DOCS, (s["invoice_no"], s["pl_no"], s["bl_no"]))}
    docs["bill_of_lading"]["fields"]["document_date"] = s["bl_date"]

    for err in spec.get("errors", []):
        doc, field, value = err["doc"], err["field"], err["value"]
        if doc not in DOCS or field not in OVERRIDABLE:
            raise ValueError(f"Bad error entry {err}: doc must be one of {DOCS}, field one of {sorted(OVERRIDABLE)}")
        if field not in CARRIES or doc not in CARRIES[field]:
            raise ValueError(f"{doc} does not carry {field}; pick a document that does: {CARRIES.get(field)}")
        d = docs[doc]
        d["fields"][field] = value
        # Keep line items consistent with an overridden total, like a real typo in the totals row.
        lot_key = {"total_quantity": "packs", "total_net_weight": "net", "total_gross_weight": "gross"}.get(field)
        if lot_key and doc != "bill_of_lading":
            rest = sum(l[lot_key] for l in d["lots"][:-1])
            d["lots"][-1][lot_key] = max(num(value) - rest, 0)
            if lot_key == "packs":
                d["lots"][-1]["cartons"] = d["lots"][-1]["packs"] // d["lots"][-1]["per_carton"]
    return {"shipment": s, "docs": docs, "base": base}


def _hdr_table(rows):
    t = Table(rows, colWidths=[270, 253])
    t.setStyle(TableStyle(BOX))
    return t


def _items_table(rows, widths, total_row=True):
    t = Table(rows, colWidths=widths)
    cmds = [("BOX", (0, 0), (-1, -1), 0.8, colors.black), ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8e8e8")), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]
    if total_row:
        cmds.append(("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"))
    t.setStyle(TableStyle(cmds))
    return t


def write_invoice(path: Path, m: dict, style: str) -> None:
    L, s, d = STYLES[style], m["shipment"], m["docs"]["invoice"]
    f = d["fields"]
    e = [Paragraph("COMMERCIAL INVOICE", TITLE),
         Paragraph("SAMPLE DOCUMENT - SYNTHETIC DATA FOR TESTING ONLY", NOTE), Spacer(1, 8)]
    ref = (f"<b>Invoice No.</b> {d['number']}<br/><b>Invoice Date</b> {f['document_date']}<br/>"
           f"<b>Buyer's Ref.</b> {s['buyer_ref']}")
    e.append(_hdr_table([
        [Paragraph(f"<b>{L['exporter']}</b><br/>{s['exporter']}<br/>{s['exporter_address']}", NORM), Paragraph(ref, NORM)],
        [Paragraph(f"<b>{L['consignee']}</b><br/>{f['consignee_name']}<br/>{s['consignee_address']}", NORM),
         Paragraph("<b>Notify Party</b> Same as consignee<br/><b>Country of Origin</b> Sri Lanka", NORM)],
        [Paragraph(f"<b>{L['pol']}</b> {f['port_of_loading']}<br/><b>{L['pod']}</b> {f['port_of_discharge']}", NORM),
         Paragraph(f"<b>{L['vessel']}</b> {f['vessel_and_voyage']}<br/><b>Incoterm</b> {s['incoterm']}<br/>"
                   f"<b>Payment</b> 30 days from B/L date", NORM)],
    ]))
    e.append(Spacer(1, 12))
    rows = [["No.", L["goods"], L["qty"], L["net"], L["gross"], L["price"], L["amount"]]]
    for i, lot in enumerate(d["lots"], 1):
        rows.append([str(i), Paragraph(lot["desc"], SMALL), whole(lot["packs"]), money(lot["net"]),
                     money(lot["gross"]), money(lot["price"]), money(lot["packs"] * lot["price"])])
    rows.append(["", L["total"], f["total_quantity"], f["total_net_weight"], f["total_gross_weight"], "", f["total_value"]])
    e += [_items_table(rows, [26, 160, 56, 60, 66, 79, 76]), Spacer(1, 12),
          Paragraph(f"<b>Total packages:</b> {f['total_packages']} cartons<br/><b>Total value:</b> USD {f['total_value']}<br/>"
                    f"<b>Documents referenced:</b> {'; '.join(s['certificates'])}", NORM),
          Spacer(1, 18), Paragraph(f"We certify that this invoice is true and correct.<br/><br/>"
                                   f"_______________________<br/>Authorised signatory, {s['exporter']}", NORM)]
    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36).build(e)


def write_packing_list(path: Path, m: dict, style: str) -> None:
    L, s, d = STYLES[style], m["shipment"], m["docs"]["packing_list"]
    f = d["fields"]
    e = [Paragraph("PACKING LIST", TITLE), Paragraph("SAMPLE DOCUMENT - SYNTHETIC DATA FOR TESTING ONLY", NOTE), Spacer(1, 8)]
    e.append(_hdr_table([
        [Paragraph(f"<b>{L['exporter']}</b><br/>{s['exporter']}<br/>{s['exporter_address']}", NORM),
         Paragraph(f"<b>Packing List No.</b> {d['number']}<br/><b>Date</b> {f['document_date']}<br/>"
                   f"<b>Invoice No.</b> {s['invoice_no']}", NORM)],
        [Paragraph(f"<b>{L['consignee']}</b><br/>{f['consignee_name']}<br/>{s['consignee_address']}", NORM),
         Paragraph(f"<b>{L['vessel']}</b> {f['vessel_and_voyage']}<br/><b>{L['pol']}</b> {f['port_of_loading']}<br/>"
                   f"<b>{L['pod']}</b> {f['port_of_discharge']}", NORM)],
        [Paragraph(f"<b>Shipping marks</b><br/>LLE / {s['consignee_name'].split()[0].upper()}<br/>{s['buyer_ref']}<br/>MADE IN SRI LANKA", NORM),
         Paragraph(f"<b>Buyer's Ref.</b> {s['buyer_ref']}<br/><b>Container</b> {s['container']}", NORM)],
    ]))
    e.append(Spacer(1, 12))
    rows = [["Carton Nos.", L["goods"], "Cartons", "Packs/ctn", L["qty"], L["net"], L["gross"]]]
    start = 1
    for lot in d["lots"]:
        end = start + int(lot["cartons"]) - 1
        rows.append([f"{start} - {end}", Paragraph(lot["desc"], SMALL), whole(lot["cartons"]), str(lot["per_carton"]),
                     whole(lot["packs"]), money(lot["net"]), money(lot["gross"])])
        start = end + 1
    rows.append(["", L["total"], f["total_packages"], "", f["total_quantity"], f["total_net_weight"], f["total_gross_weight"]])
    e += [_items_table(rows, [56, 150, 48, 62, 62, 70, 75]), Spacer(1, 12),
          Paragraph(f"<b>Total packages:</b> {f['total_packages']} cartons<br/><b>Packing:</b> retail packs in export cartons. "
                    f"Net weight is the weight of tea only; gross weight includes packaging.", NORM),
          Spacer(1, 18), Paragraph(f"_______________________<br/>Authorised signatory, {s['exporter']}", NORM)]
    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36).build(e)


def write_bl(path: Path, m: dict, style: str) -> None:
    L, s, d = STYLES[style], m["shipment"], m["docs"]["bill_of_lading"]
    f = d["fields"]
    e = [Paragraph("BILL OF LADING - DRAFT", TITLE),
         Paragraph("DRAFT - NOT NEGOTIABLE. SAMPLE DOCUMENT - SYNTHETIC DATA FOR TESTING ONLY", NOTE), Spacer(1, 8)]
    e.append(_hdr_table([
        [Paragraph(f"<b>Shipper</b><br/>{s['exporter']}<br/>{s['exporter_address']}", NORM),
         Paragraph(f"<b>B/L No.</b> {d['number']}<br/><b>Date of issue</b> {f['document_date']}, Colombo", NORM)],
        [Paragraph(f"<b>{L['consignee']}</b><br/>{f['consignee_name']}<br/>{s['consignee_address']}", NORM),
         Paragraph("<b>Notify Party</b><br/>Same as consignee", NORM)],
        [Paragraph(f"<b>{L['vessel']}</b><br/>{f['vessel_and_voyage']}", NORM),
         Paragraph(f"<b>{L['pol']}</b> {f['port_of_loading']}<br/><b>{L['pod']}</b> {f['port_of_discharge']}", NORM)],
        [Paragraph(f"<b>Container / Seal</b><br/>{s['container']}<br/>Seal {s['seal']}", NORM),
         Paragraph(f"<b>Freight</b> Freight collect<br/><b>Incoterm per sale contract</b> {s['incoterm']}", NORM)],
    ]))
    e.append(Spacer(1, 12))
    goods = [["Marks and numbers", "Number and kind of packages; description of goods", "Gross weight", "Measurement"],
             [Paragraph(f"LLE / {s['consignee_name'].split()[0].upper()}<br/>{s['buyer_ref']}<br/>MADE IN SRI LANKA", SMALL),
              Paragraph(f"{f['total_packages']} cartons containing {f['total_quantity']} retail packs of Ceylon Black Tea, "
                        f"plain, 100 g packs<br/><br/>SHIPPER'S LOAD, STOW AND COUNT", SMALL),
              f"{f['total_gross_weight']} kg", "42.500 CBM"]]
    g = Table(goods, colWidths=[110, 253, 85, 75])
    g.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, colors.black), ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8e8e8")), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                           ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 30)]))
    e += [g, Spacer(1, 14), Paragraph("Received by the carrier the above packages in apparent good order and condition, "
                                      "unless otherwise stated, to be carried to the port of discharge named above.", NORM),
          Spacer(1, 18), Paragraph("_______________________<br/>For the carrier: Ocean Star Lines (agent)", NORM)]
    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36).build(e)


def degrade_pdf(path: Path, mode: str) -> None:
    """Replace a PDF with a scan-like image PDF: blur, rotate or lowres."""
    try:
        import fitz  # PyMuPDF
        from PIL import Image, ImageFilter
    except ImportError as exc:  # pragma: no cover
        raise SystemExit("Degrading needs: pip install pymupdf pillow") from exc
    doc = fitz.open(str(path))
    pix = doc[0].get_pixmap(dpi=150)
    doc.close()
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    if mode == "blur":
        img = img.filter(ImageFilter.GaussianBlur(5.5))
    elif mode == "rotate":
        img = img.rotate(5, expand=True, fillcolor=(255, 255, 255)).filter(ImageFilter.GaussianBlur(2.5))
    elif mode == "lowres":
        small = img.resize((img.width // 6, img.height // 6))
        img = small.resize((img.width, img.height)).filter(ImageFilter.GaussianBlur(1.5))
    elif mode == "heavy":
        import random
        random.seed(7)
        small = img.resize((img.width // 7, img.height // 7))
        img = small.resize((img.width, img.height)).filter(ImageFilter.GaussianBlur(3.5))
        img = img.rotate(3, expand=True, fillcolor=(255, 255, 255))
        px = img.load()
        for _ in range(img.width * img.height // 25):
            x, y = random.randrange(img.width), random.randrange(img.height)
            v = random.randrange(90, 200)
            px[x, y] = (v, v, v)
    else:
        raise ValueError(f"Unknown degrade mode '{mode}'. Use blur, rotate, lowres or heavy.")
    img.save(str(path), "PDF", resolution=150)


def answer_key(spec: dict[str, Any], m: dict[str, Any]) -> dict[str, Any]:
    flags, harmless = [], []
    for err in spec.get("errors", []):
        if err.get("harmless"):
            harmless.append(err["field"])
        else:
            flags.append({"field": err["field"], "status": err.get("expected_status", "mismatch"),
                          "document": err["doc"], "note": err.get("note", f"{err['doc']} shows {err['value']}")})
    truth = {}
    for d in DOCS:
        f = m["docs"][d]["fields"]
        truth[d] = {"document_number": m["docs"][d]["number"],
                    **{k: f[k] for k in CARRIES if k != "document_number" and d in CARRIES[k]}}
    return {"packet": spec["id"], "style": spec.get("style", "classic"),
            "expected_flags": flags, "harmless_variants": sorted(set(harmless)),
            "degraded": spec.get("degrade", {}), "truth": truth, "notes": spec.get("notes", "")}


def make_packet(spec_path: Path) -> None:
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    pid, style = spec["id"], spec.get("style", "classic")
    if style not in STYLES:
        raise ValueError(f"style must be one of {list(STYLES)}")
    m = build_model(spec)
    SAMPLES.mkdir(exist_ok=True)
    ANSWERS.mkdir(parents=True, exist_ok=True)
    out = {d: SAMPLES / f"{pid}_{d}.pdf" for d in DOCS}
    write_invoice(out["invoice"], m, style)
    write_packing_list(out["packing_list"], m, style)
    write_bl(out["bill_of_lading"], m, style)
    for doc, mode in spec.get("degrade", {}).items():
        degrade_pdf(out[doc], mode)
    (ANSWERS / f"{pid}.json").write_text(json.dumps(answer_key(spec, m), indent=2) + "\n", encoding="utf-8")
    print(f"{pid}: wrote 3 PDFs and answers/{pid}.json "
          f"({len(spec.get('errors', []))} seeded issue(s), {len(spec.get('degrade', {}))} degraded doc(s))")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    for arg in sys.argv[1:]:
        make_packet(Path(arg))
