"""Checks on an extracted invoice: SARS tax-invoice requirements and arithmetic.

The AI reads the document; these rules decide whether it can be booked. Nothing here calls a model.

SARS requirements, from SARS's "Tax Invoices" page and its VAT invoice checklist (effective 8 January 2016):
https://www.sars.gov.za/businesses-and-employers/tax-invoices/

- Full tax invoice (consideration more than R5,000), seven criteria:
  1. the words "Tax Invoice", "VAT Invoice" or "Invoice"
  2. name, address and VAT registration number of the supplier
  3. name, address and, where the recipient is a vendor, the recipient's VAT registration number
  4. serial number and date of issue
  5. accurate description of the goods or services
  6. quantity or volume supplied
  7. value of the supply, the amount of tax charged and the consideration
- Abridged tax invoice (more than R50, up to R5,000): criteria 1, 2, 4, 5 and 7.
- R50 or less: no tax invoice is required (a till slip showing the VAT is enough).

Neither SARS source gives a format for VAT registration numbers, so a VAT number is only checked for presence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

VAT_RATE = 0.15  # South Africa's standard rate
FULL_INVOICE_ABOVE = 5000.00
NO_INVOICE_UP_TO = 50.00
LABEL = re.compile(r"\b(tax\s+invoice|vat\s+invoice|invoice)\b", re.I)
NOT_TAX_INVOICE = re.compile(r"pro[\s-]?forma|quotation|\bquote\b|estimate|statement", re.I)
CREDIT_NOTE = re.compile(r"credit\s+note", re.I)


@dataclass(frozen=True)
class Issue:
    code: str  # stable id, e.g. "vat_mismatch", used by the evaluation
    message: str  # what a person reviewing the invoice is told


def tier(total: float | None) -> str:
    """Which SARS invoice type the amount needs: 'full', 'abridged' or 'none'."""
    if total is None:
        return "full"  # unknown amount: hold it to the strictest standard
    if total > FULL_INVOICE_ABOVE:
        return "full"
    if total > NO_INVOICE_UP_TO:
        return "abridged"
    return "none"


def blank(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def money_close(a: float, b: float, tol: float) -> bool:
    return abs(round(a - b, 2)) <= tol


def sars_issues(inv: dict, recipient_is_vendor: bool = True) -> list[Issue]:
    t = tier(inv.get("total_incl_vat"))
    if t == "none":
        return []
    sup, rec = inv.get("supplier") or {}, inv.get("recipient") or {}
    out = []
    label = inv.get("document_label") or ""
    if CREDIT_NOTE.search(label):
        out.append(Issue("credit_note", "This is a credit note: book it against the original invoice, not as a new purchase."))
    elif NOT_TAX_INVOICE.search(label):
        out.append(Issue("not_a_tax_invoice", f'"{label}" is not a tax invoice: no VAT can be claimed on it. Wait for the tax invoice.'))
    elif not LABEL.search(label):
        out.append(Issue("missing_label", 'Document is not labelled "Tax Invoice", "VAT Invoice" or "Invoice".'))
    for f in ("name", "address", "vat_number"):
        if blank(sup.get(f)):
            out.append(Issue(f"missing_supplier_{f}", f"Supplier {f.replace('_', ' ')} is missing."))
    if blank(inv.get("invoice_number")):
        out.append(Issue("missing_invoice_number", "Invoice (serial) number is missing."))
    if blank(inv.get("issue_date")):
        out.append(Issue("missing_date", "Date of issue is missing."))
    items = inv.get("line_items") or []
    if not items or any(blank(i.get("description")) for i in items):
        out.append(Issue("missing_description", "Goods or services are not described."))
    if inv.get("vat_amount") is None or inv.get("total_incl_vat") is None:
        out.append(Issue("missing_vat_or_total", "The VAT charged and the total must both be shown."))
    if t == "full":
        for f in ("name", "address"):
            if blank(rec.get(f)):
                out.append(Issue(f"missing_recipient_{f}", f"Over R5,000: a full tax invoice must show the recipient's {f}."))
        if recipient_is_vendor and blank(rec.get("vat_number")):
            out.append(Issue("missing_recipient_vat_number", "Over R5,000: a full tax invoice must show our VAT number."))
        supplies = [i for i in items if (i.get("amount") or 0) > 0]  # a discount line isn't a supply: no quantity needed
        if not supplies or any(i.get("quantity") is None for i in supplies):
            out.append(Issue("missing_quantity", "Over R5,000: a full tax invoice must show quantities."))
    return out


def taxable_share(inv: dict) -> float | None:
    """Share of the supply that is standard-rated (zero-rated lines carry no VAT). None if it can't be worked out."""
    items = inv.get("line_items") or []
    if not items or any(i.get("amount") is None for i in items):
        return None
    total = sum(i["amount"] for i in items)
    if not total:
        return None
    return sum(i["amount"] for i in items if not i.get("zero_rated")) / total


def arithmetic_issues(inv: dict) -> list[Issue]:
    """Line items (less any discount) add up, VAT is 15% of the standard-rated part, subtotal + VAT = total.

    Cent-level tolerance allows per-line rounding.
    """
    sub, vat, tot = inv.get("subtotal_excl_vat"), inv.get("vat_amount"), inv.get("total_incl_vat")
    disc = inv.get("discount_excl_vat") or 0.0
    items = inv.get("line_items") or []
    out = []
    amounts = [i.get("amount") for i in items]
    if items and all(a is not None for a in amounts):
        lines = round(sum(amounts) - abs(disc), 2)
        target, name = (tot, "total") if inv.get("amounts_include_vat") else (sub, "subtotal")
        if target is not None and not money_close(lines, target, 0.02 + 0.01 * len(items)):
            less = f" less the R{abs(disc):,.2f} discount" if disc else ""
            out.append(Issue("lines_dont_add_up", f"Line items{less} add up to R{lines:,.2f}, not the {name} of R{target:,.2f}."))
    for i in items:
        q, p, a = i.get("quantity"), i.get("unit_price"), i.get("amount")
        if None not in (q, p, a) and not money_close(q * p, a, 0.02):
            out.append(Issue("line_amount_wrong", f"{i.get('description') or 'A line'}: {q} x R{p:,.2f} is not R{a:,.2f}."))
            break
    if None not in (sub, vat, tot):
        if not money_close(sub + vat, tot, 0.02):
            out.append(Issue("total_mismatch", f"Subtotal R{sub:,.2f} + VAT R{vat:,.2f} is not the total R{tot:,.2f}."))
        share = taxable_share(inv)
        share = 1.0 if share is None else share
        if inv.get("amounts_include_vat") and share < 1:
            # VAT-inclusive lines (till slips): the VAT is 15/115 of the standard-rated lines themselves
            std = sum(i["amount"] for i in items if not i.get("zero_rated"))
            expected, base = std * VAT_RATE / (1 + VAT_RATE), std / (1 + VAT_RATE)
        else:
            expected, base = sub * share * VAT_RATE, sub * share
        if (vat > 0 or expected > 0.05) and not money_close(expected, vat, max(0.05, 0.005 * max(vat, expected))):
            what = f"15% of the standard-rated R{base:,.2f}" if share < 1 else f"15% of R{sub:,.2f}"
            out.append(Issue("vat_mismatch", f"VAT R{vat:,.2f} is not {what} (R{expected:,.2f})."))
    return out


def other_issues(inv: dict, today: date | None = None) -> list[Issue]:
    today = today or date.today()
    out = []
    d = inv.get("issue_date")
    if d:
        try:
            parsed = date.fromisoformat(d)
            if parsed > today:
                out.append(Issue("future_date", f"Invoice is dated {d}, in the future."))
        except ValueError:
            out.append(Issue("bad_date", f"Date of issue '{d}' could not be read as a date."))
    cur = (inv.get("currency") or "ZAR").upper()
    if cur not in ("ZAR", "R"):
        out.append(Issue("foreign_currency", f"Amounts are in {cur}, not rand: check the exchange rate and VAT treatment."))
    return out


def check(inv: dict, recipient_is_vendor: bool = True, today: date | None = None) -> list[Issue]:
    return sars_issues(inv, recipient_is_vendor) + arithmetic_issues(inv) + other_issues(inv, today)
