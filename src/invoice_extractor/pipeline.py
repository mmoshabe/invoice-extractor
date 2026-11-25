"""Process a folder of invoices: extract, check, route to ready.csv (bookable) or review.csv (a person decides).

    uv run invoices process inbox/            # writes out/ready.csv, out/review.csv, out/ledger.jsonl

Nothing is booked automatically: ready.csv is an import file a bookkeeper loads. An invoice goes to review when a
rule fails, a required field couldn't be read, or the same supplier invoice number was already processed.
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .extract import MEDIA, Extraction, extract
from .rules import Issue, check, tier

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Result:
    file: str
    extraction: Extraction
    issues: list[Issue] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return self.extraction.fields is not None and not self.issues


def key(inv: dict) -> str:
    """Duplicate key: supplier VAT number (or name) + invoice number, normalised."""
    who = inv.get("supplier", {}).get("vat_number") or inv.get("supplier", {}).get("name") or ""
    return re.sub(r"[^a-z0-9]", "", f"{who}|{inv.get('invoice_number') or ''}".lower())


def process(paths: list[Path], out: Path, client=None, model: str | None = None, today: date | None = None,
            recipient_is_vendor: bool = True) -> list[Result]:
    out.mkdir(parents=True, exist_ok=True)
    ledger_path = out / "ledger.jsonl"
    seen = {json.loads(line)["key"] for line in ledger_path.read_text().splitlines()} if ledger_path.exists() else set()
    results = []
    for p in paths:
        ex = extract(p, client=client, **({"model": model} if model else {}))
        r = Result(p.name, ex)
        if ex.fields is None:
            r.issues.append(Issue("unreadable", f"Could not extract this document ({ex.error})."))
        else:
            r.issues = check(ex.fields, recipient_is_vendor=recipient_is_vendor, today=today)
            k = key(ex.fields)
            if k in seen:
                r.issues.append(Issue("duplicate", "This supplier invoice number was already processed."))
            elif r.ready:
                seen.add(k)
                with ledger_path.open("a") as f:
                    f.write(json.dumps({"key": k, "file": p.name}) + "\n")
        results.append(r)
    write_csvs(results, out)
    return results


READY_COLS = ["file", "date", "supplier", "supplier_vat_number", "invoice_number", "description", "excl_vat", "vat", "incl_vat",
              "invoice_type"]


def write_csvs(results: list[Result], out: Path) -> None:
    def append(name, cols, rows):
        path = out / name
        new = not path.exists()
        with path.open("a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            if new:
                w.writeheader()
            w.writerows(rows)

    ready, review = [], []
    for r in results:
        inv = r.extraction.fields or {}
        if r.ready:
            ready.append({
                "file": r.file, "date": inv.get("issue_date"), "supplier": inv["supplier"].get("name"),
                "supplier_vat_number": inv["supplier"].get("vat_number"), "invoice_number": inv.get("invoice_number"),
                "description": "; ".join(i.get("description") or "" for i in inv.get("line_items") or [])[:200],
                "excl_vat": inv.get("subtotal_excl_vat"), "vat": inv.get("vat_amount"), "incl_vat": inv.get("total_incl_vat"),
                "invoice_type": tier(inv.get("total_incl_vat")),
            })
        else:
            review.append({"file": r.file, "supplier": (inv.get("supplier") or {}).get("name"),
                           "invoice_number": inv.get("invoice_number"), "incl_vat": inv.get("total_incl_vat"),
                           "issues": " | ".join(i.message for i in r.issues)})
    append("ready.csv", READY_COLS, ready)
    append("review.csv", ["file", "supplier", "invoice_number", "incl_vat", "issues"], review)


def files_in(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.suffix.lower() in MEDIA)
