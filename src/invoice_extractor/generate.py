"""Generate synthetic South African supplier invoices with known answers, for the evaluation.

    uv run python -m invoice_extractor.generate      # writes data/invoices/*.pdf|*.jpg and data/truth.jsonl

Every business, person, address and VAT number here is invented. Each document's truth record holds the fields
exactly as printed and the rule codes it should trigger (empty for a clean invoice). Some invoices carry planted
mistakes: VAT at the old 14% rate, a total that doesn't add up, a missing supplier VAT number, a quotation instead of
an invoice, a full tax invoice without our details, a future date.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from pathlib import Path

from .rules import VAT_RATE

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"

US = {"name": "Karoo Digital (Pty) Ltd", "address": "12 Example Road, Rosebank, Johannesburg, 2196", "vat_number": "4900000012"}

SUPPLIERS = [
    ("Highveld Office Supplies (Pty) Ltd", "45 Fictional Avenue, Midrand, 1685", "4011112223",
     [("A4 copy paper (box of 5 reams)", 389.00), ("Ballpoint pens, blue (50)", 145.50), ("Lever arch files (10)", 219.90), ("Desk organiser", 189.00)]),
    ("Cape Cloud Hosting CC", "8 Imaginary Street, Woodstock, Cape Town, 7925", "4022223334",
     [("Managed VPS, 4 vCPU (monthly)", 1450.00), ("Daily off-site backups (monthly)", 320.00), ("SSL certificate (annual)", 890.00), ("Support hours", 650.00)]),
    ("Mzansi Print & Signage", "201 Sample Road, Pinetown, Durban, 3610", "4033334445",
     [("Pull-up banner 850x2000", 1180.00), ("Business cards (500)", 420.00), ("A1 poster print", 260.00), ("Vehicle decal set", 3150.00)]),
    ("Durban Coffee Roasters", "3 Placeholder Lane, Umhlanga, 4319", "4044445556",
     [("Espresso blend 1kg", 285.00), ("Filter blend 500g", 155.00), ("Coffee machine service", 950.00)]),
    ("Joburg IT Repairs", "77 Notareal Street, Braamfontein, Johannesburg, 2001", "4055556667",
     [("Laptop screen replacement", 2450.00), ("SSD 1TB upgrade", 1599.00), ("Labour (per hour)", 550.00), ("Network cable 3m", 59.90)]),
    ("Garden Route Catering", "19 Example Crescent, George, 6529", "4066667778",
     [("Team lunch platter (per person)", 185.00), ("Coffee and pastries (per person)", 95.00), ("Event staffing (per hour)", 240.00)]),
    ("Ubuntu Courier Services", "5 Testing Drive, Kempton Park, 1619", "4077778889",
     [("Same-day delivery, Gauteng", 350.00), ("Overnight parcel, national", 210.00), ("Fuel surcharge", 45.00)]),
]

MONTHS = ["2026-07", "2026-08", "2026-09", "2026-10", "2026-11"]


@dataclass
class Spec:
    id: str
    layout: str  # modern | classic | services | till
    photo: bool
    defect: str | None  # planted mistake, or None for a clean invoice
    supplier: int
    n_lines: int
    big: bool = False  # push the total over R5,000 (full tax invoice rules)


# ---------------------------------------------------------------- the invoice data

def build(spec: Spec, rnd: random.Random) -> dict:
    name, address, vat, catalogue = SUPPLIERS[spec.supplier]
    picks = rnd.sample(catalogue, min(spec.n_lines, len(catalogue)))
    lines = []
    for desc, price in picks:
        qty = rnd.choice([1, 1, 2, 3, 5]) if spec.layout != "services" else 1
        lines.append({"description": desc, "quantity": qty, "unit_price": price, "amount": round(qty * price, 2), "zero_rated": False})
    if spec.layout == "till":  # till slips are small counter purchases: keep them well under R5,000
        for i in lines:
            i["quantity"] = 1
            i["amount"] = i["unit_price"]
        while len(lines) > 1 and sum(i["amount"] for i in lines) > 1500:
            lines.pop()
    if spec.big and sum(i["amount"] for i in lines) < 5200:
        top = max(lines, key=lambda i: i["unit_price"])
        top["quantity"] = int(5600 // top["unit_price"]) + 1 if spec.layout != "services" else 1
        if spec.layout == "services":
            top["unit_price"] = top["amount"] = 6250.00
        top["amount"] = round(top["quantity"] * top["unit_price"], 2)
    inv = {
        "document_label": "TAX INVOICE",
        "supplier": {"name": name, "address": address, "vat_number": vat},
        "recipient": dict(US),
        "invoice_number": f"INV-{rnd.randint(1000, 9999)}",
        "issue_date": f"{rnd.choice(MONTHS)}-{rnd.randint(1, 28):02d}",
        "currency": "ZAR",
        "line_items": lines,
        "amounts_include_vat": spec.layout == "till",
        "discount_excl_vat": None,
    }
    if spec.layout == "till":
        # a till slip prints a shortened name and address: the truth is what is printed
        inv["supplier"]["name"], inv["supplier"]["address"] = name[:30], address[:40]
        total = round(sum(i["amount"] for i in lines), 2)
        vat_amt = round(total * VAT_RATE / (1 + VAT_RATE), 2)
        inv |= {"subtotal_excl_vat": round(total - vat_amt, 2), "vat_amount": vat_amt, "total_incl_vat": total,
                "recipient": {"name": None, "address": None, "vat_number": None}}
    else:
        sub = round(sum(i["amount"] for i in lines), 2)
        vat_amt = round(sub * VAT_RATE, 2)
        inv |= {"subtotal_excl_vat": sub, "vat_amount": vat_amt, "total_incl_vat": round(sub + vat_amt, 2)}
    if spec.layout == "services":
        for i in inv["line_items"]:
            i["quantity"] = i["unit_price"] = None  # services invoices show a description and an amount only
    return plant(inv, spec.defect, rnd)


def plant(inv: dict, defect: str | None, rnd: random.Random) -> dict:
    if defect == "vat_14":  # the old rate
        inv["vat_amount"] = round(inv["subtotal_excl_vat"] * 0.14, 2)
        inv["total_incl_vat"] = round(inv["subtotal_excl_vat"] + inv["vat_amount"], 2)
    elif defect == "total_typo":
        inv["total_incl_vat"] = round(inv["total_incl_vat"] + rnd.choice([100.00, 10.00, -90.00]), 2)
    elif defect == "subtotal_wrong":  # subtotal doesn't match the lines; VAT and total follow the wrong subtotal
        inv["subtotal_excl_vat"] = round(inv["subtotal_excl_vat"] + 200.00, 2)
        inv["vat_amount"] = round(inv["subtotal_excl_vat"] * VAT_RATE, 2)
        inv["total_incl_vat"] = round(inv["subtotal_excl_vat"] + inv["vat_amount"], 2)
    elif defect == "no_supplier_vat":
        inv["supplier"]["vat_number"] = None
    elif defect == "quotation":
        inv["document_label"] = "QUOTATION"
    elif defect == "no_recipient":  # over R5,000 without our details
        inv["recipient"] = {"name": None, "address": None, "vat_number": None}
    elif defect == "future_date":
        inv["issue_date"] = "2027-02-14"
    return inv


EXPECTED = {  # rule codes each planted mistake must trigger (exactly these; a clean invoice triggers none)
    None: [], "vat_14": ["vat_mismatch"], "total_typo": ["total_mismatch"], "subtotal_wrong": ["lines_dont_add_up"],
    "no_supplier_vat": ["missing_supplier_vat_number"], "quotation": ["not_a_tax_invoice"],
    "no_recipient": ["missing_recipient_name", "missing_recipient_address", "missing_recipient_vat_number"],
    "future_date": ["future_date"], "services_no_qty_over_5000": ["missing_quantity"],
}


# ---------------------------------------------------------------- layouts as drawing operations (points, top-left)

def money(v):
    return f"R {v:,.2f}".replace(",", " ")


def ops_invoice(inv: dict, layout: str) -> tuple[tuple[float, float], list]:
    W, H = 595, 842
    o = []
    t = lambda x, y, s, size=9, bold=False, align="left": o.append(("text", x, y, s, size, bold, align))  # noqa: E731
    rule = lambda y, x1=40, x2=W - 40: o.append(("line", x1, y, x2, y))  # noqa: E731
    sup, rec = inv["supplier"], inv["recipient"]
    if layout == "modern":
        t(40, 50, sup["name"], 14, True)
        t(40, 68, sup["address"], 8)
        if sup["vat_number"]:
            t(40, 80, f"VAT Reg No: {sup['vat_number']}", 8)
        t(W - 40, 50, inv["document_label"], 18, True, "right")
        t(W - 40, 72, f"No. {inv['invoice_number']}", 9, False, "right")
        t(W - 40, 84, f"Date: {inv['issue_date']}", 9, False, "right")
        y = 120
        if rec["name"]:
            t(40, y, "BILL TO", 8, True)
            t(40, y + 13, rec["name"], 9)
            t(40, y + 25, rec["address"] or "", 8)
            if rec["vat_number"]:
                t(40, y + 37, f"Customer VAT No: {rec['vat_number']}", 8)
        y = 190
        t(40, y, "Qty", 8, True); t(80, y, "Description", 8, True); t(420, y, "Unit price", 8, True, "right"); t(W - 40, y, "Amount", 8, True, "right")  # noqa: E702
        rule(y + 5)
    else:  # classic and services
        t(W / 2, 50, inv["document_label"], 16, True, "center")
        t(40, 85, sup["name"], 11, True)
        t(40, 99, sup["address"], 8)
        if sup["vat_number"]:
            t(40, 111, f"VAT number {sup['vat_number']}", 8)
        t(W - 40, 85, f"Invoice: {inv['invoice_number']}", 9, False, "right")
        t(W - 40, 99, f"Issued: {inv['issue_date']}", 9, False, "right")
        if rec["name"]:
            t(40, 140, f"Customer: {rec['name']}", 9)
            t(40, 152, rec["address"] or "", 8)
            if rec["vat_number"]:
                t(40, 164, f"Customer VAT number {rec['vat_number']}", 8)
        y = 195
        rule(y - 10)
        if layout == "services":
            t(40, y, "Description of services", 8, True); t(W - 40, y, "Amount (excl. VAT)", 8, True, "right")  # noqa: E702
        else:
            t(40, y, "Description", 8, True); t(330, y, "Qty", 8, True, "right"); t(430, y, "Rate", 8, True, "right"); t(W - 40, y, "Total", 8, True, "right")  # noqa: E702
        rule(y + 5)
    y += 20
    for i in inv["line_items"]:
        if layout == "modern":
            t(40, y, str(i["quantity"])); t(80, y, i["description"]); t(420, y, money(i["unit_price"]), 9, False, "right")  # noqa: E702
        elif layout == "classic":
            t(40, y, i["description"]); t(330, y, str(i["quantity"]), 9, False, "right"); t(430, y, money(i["unit_price"]), 9, False, "right")  # noqa: E702
        else:
            t(40, y, i["description"])
        t(W - 40, y, money(i["amount"]), 9, False, "right")
        y += 16
    rule(y)
    y += 18
    vat_label = "VAT (15%)" if layout == "modern" else "VAT @ 15%"
    for label, v, bold in (("Subtotal (excl. VAT)", inv["subtotal_excl_vat"], False), (vat_label, inv["vat_amount"], False),
                           ("TOTAL (incl. VAT)", inv["total_incl_vat"], True)):
        t(430, y, label, 9, bold, "right"); t(W - 40, y, money(v), 9, bold, "right")  # noqa: E702
        y += 15
    t(40, H - 60, "Banking details: Example Bank, account 000 000 000, branch 000000. Payment due within 30 days.", 7)
    return (W, H), o


def ops_till(inv: dict) -> tuple[tuple[float, float], list]:
    W = 226  # 80 mm till roll
    o = []
    t = lambda x, y, s, size=8, bold=False, align="left": o.append(("text", x, y, s, size, bold, align))  # noqa: E731
    sup = inv["supplier"]
    t(W / 2, 30, sup["name"].upper()[:30], 9, True, "center")
    t(W / 2, 43, sup["address"][:40], 6, False, "center")
    if sup["vat_number"]:
        t(W / 2, 54, f"VAT NO {sup['vat_number']}", 7, False, "center")
    t(W / 2, 70, inv["document_label"], 9, True, "center")
    t(12, 86, f"SLIP {inv['invoice_number']}", 7); t(W - 12, 86, inv["issue_date"], 7, False, "right")  # noqa: E702
    y = 104
    for i in inv["line_items"]:
        t(12, y, f"{i['quantity']} x {i['description'][:22]}", 7)
        t(W - 12, y, f"{i['amount']:.2f}", 7, False, "right")
        y += 12
    y += 6
    t(12, y, "TOTAL (VAT INCL)", 8, True); t(W - 12, y, f"{inv['total_incl_vat']:.2f}", 8, True, "right")  # noqa: E702
    y += 13
    t(12, y, "VAT 15% INCLUDED", 7); t(W - 12, y, f"{inv['vat_amount']:.2f}", 7, False, "right")  # noqa: E702
    y += 11
    t(12, y, "EXCL VAT", 7); t(W - 12, y, f"{inv['subtotal_excl_vat']:.2f}", 7, False, "right")  # noqa: E702
    t(W / 2, y + 26, "THANK YOU", 7, False, "center")
    return (W, y + 50), o


# ---------------------------------------------------------------- rendering

def render_pdf(size, ops, path: Path) -> None:
    from reportlab.pdfgen import canvas

    W, H = size
    c = canvas.Canvas(str(path), pagesize=(W, H), invariant=1)  # reproducible: no timestamp, so reruns are byte-identical
    for op in ops:
        if op[0] == "page":
            c.showPage()
        elif op[0] == "text":
            _, x, y, s, sz, bold, align = op
            c.setFont("Helvetica-Bold" if bold else "Helvetica", sz)
            {"left": c.drawString, "right": c.drawRightString, "center": c.drawCentredString}[align](x, H - y, s)
        else:
            _, x1, y1, x2, y2 = op
            c.line(x1, H - y1, x2, H - y2)
    c.save()


def render_photo(size, ops, path: Path, rnd: random.Random) -> None:
    """A rough phone photo: rendered at 2x, rotated a few degrees on a grey background, noise, blur, JPEG."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    k = 2
    W, H = size
    img = Image.new("RGB", (int(W * k), int(H * k)), (250, 249, 244))
    d = ImageDraw.Draw(img)
    fonts = {}
    for op in ops:
        if op[0] == "text":
            _, x, y, s, sz, bold, align = op
            f = fonts.setdefault((sz, bold), ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", int(sz * k * (1.05 if bold else 1))))
            w = d.textlength(s, font=f)
            xx = x * k - (w if align == "right" else w / 2 if align == "center" else 0)
            d.text((xx, y * k - sz * k), s, fill=(20, 20, 20), font=f)
        else:
            _, x1, y1, x2, y2 = op
            d.line((x1 * k, y1 * k, x2 * k, y2 * k), fill=(60, 60, 60), width=2)
    img = img.rotate(rnd.uniform(-3, 3), expand=True, fillcolor=(118, 112, 104), resample=Image.BICUBIC)
    noise = Image.effect_noise(img.size, 18).convert("RGB")
    img = Image.blend(img, noise, 0.08).filter(ImageFilter.GaussianBlur(0.8))
    img.thumbnail((1500, 1500))
    img.save(path, "JPEG", quality=72)


# ---------------------------------------------------------------- the set

def specs() -> list[Spec]:
    s = []
    n = 0

    def add(layout, defect=None, photo=False, big=False, lines=3):
        nonlocal n
        n += 1
        s.append(Spec(f"inv{n:02d}", layout, photo, defect, (n * 3) % len(SUPPLIERS), lines, big))

    for layout in ("modern", "classic", "modern", "classic", "services", "till", "till"):
        add(layout)  # clean, PDF
    add("modern", big=True); add("classic", big=True, lines=4)  # noqa: E702  clean full tax invoices
    add("services", big=False, lines=2)  # clean abridged services invoice: no quantities needed
    add("modern", photo=True); add("classic", photo=True); add("till", photo=True); add("modern", photo=True, big=True)  # noqa: E702
    add("till", lines=1)  # may be under R50: no tax invoice needed
    add("modern", "vat_14"); add("classic", "vat_14", photo=True)  # noqa: E702
    add("modern", "total_typo"); add("classic", "total_typo", photo=True)  # noqa: E702
    add("classic", "subtotal_wrong"); add("modern", "subtotal_wrong", photo=True)  # noqa: E702
    add("modern", "no_supplier_vat"); add("till", "no_supplier_vat")  # noqa: E702
    add("classic", "quotation"); add("modern", "quotation", photo=True)  # noqa: E702
    add("modern", "no_recipient", big=True); add("classic", "no_recipient", big=True, photo=True)  # noqa: E702
    add("modern", "future_date")
    add("services", "services_no_qty_over_5000", big=True)
    return s


def main(seed: int = 7) -> None:
    from .rules import check, tier
    from datetime import date

    rnd = random.Random(seed)
    out = DATA / "invoices"
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for spec in specs():
        inv = build(spec, rnd)
        expected = sorted(EXPECTED[spec.defect])
        if tier(inv["total_incl_vat"]) == "none":
            expected = [c for c in expected if c.startswith(("vat_", "total_", "lines_", "future"))]
        # the truth must trigger exactly the planted codes, or the generator (not the AI) is wrong
        got = sorted(i.code for i in check(inv, today=date(2026, 11, 25)))
        assert got == expected, f"{spec.id} {spec.defect}: rules give {got}, expected {expected}"
        size, ops = ops_till(inv) if spec.layout == "till" else ops_invoice(inv, spec.layout)
        path = out / f"{spec.id}.{'jpg' if spec.photo else 'pdf'}"
        (render_photo if spec.photo else lambda a, b, p, r=None: render_pdf(a, b, p))(size, ops, path, rnd)
        rows.append({"id": spec.id, "file": f"invoices/{path.name}", "layout": spec.layout, "photo": spec.photo,
                     "defect": spec.defect, "tier": tier(inv["total_incl_vat"]), "expected_issues": expected, "truth": inv})
    (DATA / "truth.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
    print(f"{len(rows)} documents: {sum(not r['defect'] for r in rows)} clean, {sum(bool(r['defect']) for r in rows)} with a planted mistake, "
          f"{sum(r['photo'] for r in rows)} photos; tiers {sorted({r['tier'] for r in rows})}")


if __name__ == "__main__":
    main()
