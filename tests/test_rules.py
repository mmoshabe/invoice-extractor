"""Offline tests: SARS rules, arithmetic, the pipeline's routing and the eval scoring. No API calls."""

import copy
import importlib.util
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace as NS

from invoice_extractor.rules import check, tier

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 11, 25)

CLEAN = {
    "document_label": "TAX INVOICE",
    "supplier": {"name": "Highveld Office Supplies (Pty) Ltd", "address": "45 Fictional Avenue, Midrand", "vat_number": "4011112223"},
    "recipient": {"name": "Karoo Digital (Pty) Ltd", "address": "12 Example Road, Rosebank", "vat_number": "4900000012"},
    "invoice_number": "INV-1001", "issue_date": "2026-10-01", "currency": "ZAR",
    "line_items": [{"description": "Copy paper", "quantity": 10, "unit_price": 389.0, "amount": 3890.0},
                   {"description": "Pens", "quantity": 4, "unit_price": 145.5, "amount": 582.0}],
    "amounts_include_vat": False, "subtotal_excl_vat": 4472.0, "vat_amount": 670.8, "total_incl_vat": 5142.8,
}


def codes(inv, **kw):
    return sorted(i.code for i in check(inv, today=TODAY, **kw))


def test_clean_full_invoice_passes():
    assert tier(5142.8) == "full" and codes(CLEAN) == []


def test_tiers_follow_sars_thresholds():
    assert tier(5000.00) == "abridged" and tier(5000.01) == "full" and tier(50.00) == "none" and tier(50.01) == "abridged"


def test_abridged_invoice_needs_no_recipient_or_quantity():
    inv = copy.deepcopy(CLEAN)
    inv["line_items"] = [{"description": "Pens", "quantity": None, "unit_price": None, "amount": 582.0}]
    inv |= {"subtotal_excl_vat": 582.0, "vat_amount": 87.3, "total_incl_vat": 669.3,
            "recipient": {"name": None, "address": None, "vat_number": None}}
    assert codes(inv) == []


def test_full_invoice_needs_recipient_and_quantities():
    inv = copy.deepcopy(CLEAN)
    inv["recipient"] = {"name": None, "address": None, "vat_number": None}
    inv["line_items"][0]["quantity"] = None
    assert codes(inv) == ["missing_quantity", "missing_recipient_address", "missing_recipient_name", "missing_recipient_vat_number"]
    assert "missing_recipient_vat_number" not in codes(inv, recipient_is_vendor=False)


def test_under_r50_till_slip_needs_no_tax_invoice_details():
    slip = {"document_label": None, "supplier": {"name": "Cafe", "address": None, "vat_number": None}, "recipient": {},
            "invoice_number": None, "issue_date": "2026-10-01", "line_items": [{"description": "Coffee", "quantity": 1, "unit_price": 42.0, "amount": 42.0}],
            "amounts_include_vat": True, "subtotal_excl_vat": 36.52, "vat_amount": 5.48, "total_incl_vat": 42.0}
    assert codes(slip) == []


def test_arithmetic_mistakes_are_caught():
    old_rate = copy.deepcopy(CLEAN) | {"vat_amount": 626.08, "total_incl_vat": 5098.08}
    assert codes(old_rate) == ["vat_mismatch"]
    typo = copy.deepcopy(CLEAN) | {"total_incl_vat": 5242.8}
    assert codes(typo) == ["total_mismatch"]
    lines = copy.deepcopy(CLEAN) | {"subtotal_excl_vat": 4672.0, "vat_amount": 700.8, "total_incl_vat": 5372.8}
    assert codes(lines) == ["lines_dont_add_up"]


def test_label_supplier_vat_and_dates():
    assert codes(copy.deepcopy(CLEAN) | {"document_label": "SALES SLIP"}) == ["missing_label"]
    no_vat = copy.deepcopy(CLEAN)
    no_vat["supplier"]["vat_number"] = None
    assert codes(no_vat) == ["missing_supplier_vat_number"]
    assert codes(copy.deepcopy(CLEAN) | {"issue_date": "2027-01-01"}) == ["future_date"]
    assert codes(copy.deepcopy(CLEAN) | {"issue_date": "01/10/2026"}) == ["bad_date"]


def test_vat_inclusive_till_slip_rounding_is_tolerated():
    slip = copy.deepcopy(CLEAN) | {"amounts_include_vat": True, "recipient": {"name": None, "address": None, "vat_number": None},
                                   "line_items": [{"description": "Toner", "quantity": 1, "unit_price": 899.99, "amount": 899.99}],
                                   "total_incl_vat": 899.99, "vat_amount": 117.39, "subtotal_excl_vat": 782.60}
    assert codes(slip) == []


def fake_client(fields):
    resp = NS(stop_reason="end_turn", usage=NS(input_tokens=2000, output_tokens=300),
              content=[NS(type="text", text=json.dumps(fields))])
    return NS(messages=NS(create=lambda **req: resp))


def test_pipeline_routes_and_blocks_duplicates(tmp_path):
    from invoice_extractor.pipeline import process

    doc = tmp_path / "a.pdf"
    doc.write_bytes(b"%PDF-1.4 fake")
    out = tmp_path / "out"
    first = process([doc], out, client=fake_client(CLEAN), today=TODAY)
    again = process([doc], out, client=fake_client(CLEAN), today=TODAY)
    assert first[0].ready and not again[0].ready and again[0].issues[0].code == "duplicate"
    assert "INV-1001" in (out / "ready.csv").read_text() and "already processed" in (out / "review.csv").read_text()


def test_unreadable_output_goes_to_review(tmp_path):
    from invoice_extractor.pipeline import process

    doc = tmp_path / "b.jpg"
    doc.write_bytes(b"\xff\xd8 fake")
    resp = NS(stop_reason="max_tokens", usage=NS(input_tokens=1, output_tokens=1), content=[NS(type="text", text='{"cut')])
    r = process([doc], tmp_path / "out", client=NS(messages=NS(create=lambda **q: resp)), today=TODAY)[0]
    assert not r.ready and r.issues[0].code == "unreadable"


def test_request_uses_structured_output_and_the_right_block_type(tmp_path):
    from invoice_extractor.extract import request

    pdf, jpg = tmp_path / "x.pdf", tmp_path / "y.jpg"
    pdf.write_bytes(b"%PDF")
    jpg.write_bytes(b"\xff\xd8")
    assert request(pdf)["messages"][0]["content"][0]["type"] == "document"
    r = request(jpg)
    assert r["messages"][0]["content"][0]["source"]["media_type"] == "image/jpeg"
    assert r["output_config"]["format"]["type"] == "json_schema" and "temperature" not in r


def test_eval_scoring_and_truth_file_are_consistent():
    spec = importlib.util.spec_from_file_location("evalrun", ROOT / "eval" / "run.py")
    ev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ev)
    rows = [json.loads(line) for f in ("truth.jsonl", "truth_hard.jsonl") for line in (ROOT / "data" / f).read_text().splitlines()]
    for row in rows:  # reading the truth perfectly must score perfectly
        s = ev.score(row, {"id": row["id"], "fields": row["truth"]})
        assert s["exact_routing"] and all(s["fields"].values()), row["id"]
    wrong = copy.deepcopy(rows[0]["truth"]) | {"total_incl_vat": rows[0]["truth"]["total_incl_vat"] + 1}
    s = ev.score(rows[0], {"id": rows[0]["id"], "fields": wrong})
    assert not s["fields"]["total_incl_vat"] and not s["exact_routing"]


def mixed():
    inv = copy.deepcopy(CLEAN)
    inv["line_items"] = [{"description": "Bread (zero-rated)", "quantity": 10, "unit_price": 20.0, "amount": 200.0, "zero_rated": True},
                         {"description": "Cleaning service", "quantity": 1, "unit_price": 800.0, "amount": 800.0, "zero_rated": False}]
    inv |= {"subtotal_excl_vat": 1000.0, "vat_amount": 120.0, "total_incl_vat": 1120.0}
    return inv


def test_zero_rated_lines_carry_no_vat():
    assert codes(mixed()) == []
    wrong = mixed() | {"vat_amount": 150.0, "total_incl_vat": 1150.0}  # VAT charged on the bread too
    assert codes(wrong) == ["vat_mismatch"]


def test_discount_is_taken_off_before_vat():
    inv = copy.deepcopy(CLEAN) | {"discount_excl_vat": 472.0, "subtotal_excl_vat": 4000.0, "vat_amount": 600.0, "total_incl_vat": 4600.0}
    assert codes(inv) == []


def test_credit_notes_and_pro_formas_are_not_booked_as_invoices():
    assert codes(copy.deepcopy(CLEAN) | {"document_label": "CREDIT NOTE"}) == ["credit_note"]
    assert codes(copy.deepcopy(CLEAN) | {"document_label": "PRO FORMA INVOICE"}) == ["not_a_tax_invoice"]
    assert codes(copy.deepcopy(CLEAN) | {"document_label": "Quotation"}) == ["not_a_tax_invoice"]


def test_vat_inclusive_slip_with_zero_rated_items():
    slip = copy.deepcopy(CLEAN) | {"amounts_include_vat": True, "recipient": {"name": None, "address": None, "vat_number": None},
                                   "line_items": [{"description": "Milk 2L", "quantity": 1, "unit_price": 100.0, "amount": 100.0, "zero_rated": True},
                                                  {"description": "Dish soap", "quantity": 1, "unit_price": 100.0, "amount": 100.0, "zero_rated": False}],
                                   "total_incl_vat": 200.0, "vat_amount": 13.04, "subtotal_excl_vat": 186.96}
    assert codes(slip) == []
