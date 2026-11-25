"""Evaluate extraction + checks on the synthetic set (data/truth.jsonl).

    uv run python eval/run.py                          # Haiku 5.5 on all documents (paid: about $0.05)
    uv run python eval/run.py --model claude-sonnet-5-5 --ids inv01,inv17
    uv run python eval/run.py --rescore eval/results/<file>.json   # re-score saved extractions, free

Scores:
- field accuracy: each printed field read exactly (text normalised for case/spacing/punctuation; money to the cent)
- line items: right number of lines and the same amounts
- planted mistakes caught: every rule code the mistake should trigger was triggered
- clean invoices passed: a correct invoice went to "ready", not to review (false alarms cost a person's time)
- exact routing: the triggered codes are exactly the expected ones
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from invoice_extractor.extract import MODEL, PRICE  # noqa: E402
from invoice_extractor.rules import check  # noqa: E402

AS_OF = date(2026, 11, 25)  # the "today" the planted future date is judged against
TEXT = ["document_label", "supplier.name", "supplier.address", "supplier.vat_number", "recipient.name", "recipient.address",
        "recipient.vat_number", "invoice_number", "issue_date", "currency"]
MONEY = ["discount_excl_vat", "subtotal_excl_vat", "vat_amount", "total_incl_vat"]


def get(d: dict, path: str):
    for k in path.split("."):
        d = (d or {}).get(k)
    return d


def norm(v) -> str | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    return re.sub(r"[^a-z0-9]", "", str(v).lower())


def field_scores(truth: dict, got: dict) -> dict[str, bool]:
    s = {f: norm(get(truth, f)) == norm(get(got, f)) for f in TEXT}
    for f in MONEY:
        a, b = get(truth, f), get(got, f)
        s[f] = (a is None and b is None) or (a is not None and b is not None and abs(a - b) <= 0.01)
    tl, gl = truth.get("line_items") or [], got.get("line_items") or []
    s["line_count"] = len(tl) == len(gl)
    s["line_amounts"] = sorted(round(i["amount"] or 0, 2) for i in tl) == sorted(round(i.get("amount") or 0, 2) for i in gl)
    s["line_zero_rated"] = sorted((round(i["amount"] or 0, 2), bool(i.get("zero_rated"))) for i in tl) == \
        sorted((round(i.get("amount") or 0, 2), bool(i.get("zero_rated"))) for i in gl)
    s["amounts_include_vat"] = truth.get("amounts_include_vat") == got.get("amounts_include_vat")
    return s


def score(row: dict, run: dict) -> dict:
    got_fields = run.get("fields")
    out = {"id": row["id"], "photo": row["photo"], "layout": row["layout"], "defect": row["defect"]}
    expected = set(row["expected_issues"])
    if got_fields is None:
        codes = {"unreadable"}
        out["fields"] = {}
    else:
        codes = {i.code for i in check(got_fields, today=AS_OF)}
        out["fields"] = field_scores(row["truth"], got_fields)
    out["codes"] = sorted(codes)
    out["expected"] = sorted(expected)
    out["routed_to_review"] = bool(codes)
    out["exact_routing"] = codes == expected
    if row["defect"]:
        out["mistake_caught"] = expected <= codes
    else:
        out["clean_passed"] = not codes
    return out


def pct(xs) -> str:
    xs = list(xs)
    return f"{100 * sum(xs) / len(xs):.0f}% ({sum(xs)}/{len(xs)})" if xs else "n/a"


def report(path: Path, rows: list[dict], runs: list[dict], label: str) -> None:
    by = {r["id"]: r for r in rows}
    scores = [score(by[r["id"]], r) for r in runs]
    fields = [k for k in TEXT + MONEY + ["line_count", "line_amounts", "line_zero_rated", "amounts_include_vat"]]
    all_f = [v for s in scores for v in s["fields"].values()]
    tin = sum(r.get("input_tokens", 0) for r in runs)
    tout = sum(r.get("output_tokens", 0) for r in runs)
    p_in, p_out = PRICE.get(runs[0].get("model", MODEL), (0, 0))
    m = {
        "documents": len(scores),
        "fields_read_exactly": pct(all_f),
        "documents_with_every_field_right": pct(all(s["fields"].values()) and bool(s["fields"]) for s in scores),
        "planted_mistakes_caught": pct(s["mistake_caught"] for s in scores if "mistake_caught" in s),
        "clean_invoices_passed": pct(s["clean_passed"] for s in scores if "clean_passed" in s),
        "exact_routing": pct(s["exact_routing"] for s in scores),
        "photos_exact_routing": pct(s["exact_routing"] for s in scores if s["photo"]),
        "pdfs_exact_routing": pct(s["exact_routing"] for s in scores if not s["photo"]),
        "model": runs[0].get("model", MODEL),
        "cost_usd_total": round((tin * p_in + tout * p_out) / 1e6, 5),
        "cost_usd_per_document": round((tin * p_in + tout * p_out) / 1e6 / max(1, len(runs)), 5),
    }
    lat = sorted(r["seconds"] for r in runs if "seconds" in r)
    if lat:
        m["latency_s_p50"] = round(lat[len(lat) // 2], 1)
    lines = [f"# {label}", "", "| Metric | Value |", "|---|---|", *[f"| {k} | {v} |" for k, v in m.items()], "",
             "| Field | Read exactly |", "|---|---|",
             *[f"| {f} | {pct(s['fields'][f] for s in scores if f in s['fields'])} |" for f in fields], ""]
    wrong = [s for s in scores if not s["exact_routing"] or not all(s["fields"].values())]
    lines += [f"## Documents with a wrong field or wrong routing ({len(wrong)})", ""]
    for s in wrong:
        bad = [f for f, ok in s["fields"].items() if not ok]
        r = next(x for x in runs if x["id"] == s["id"])
        shown = lambda d, f: get(d, f) if "." in f or f in TEXT + MONEY or f == "amounts_include_vat" else "(see line items)"  # noqa: E731
        detail = "; ".join(f"{f}: read {json.dumps(shown(r.get('fields') or {}, f))}, truth {json.dumps(shown(by[s['id']]['truth'], f))}"
                           for f in bad)
        lines.append(f"- **{s['id']}** ({by[s['id']].get('note') or s['layout']}{', photo' if s['photo'] else ''}, planted: {s['defect'] or 'none'}): "
                     f"rules {s['codes'] or 'none'}, expected {s['expected'] or 'none'}" + (f". Wrong fields: {detail}" if bad else ""))
    path.with_suffix(".md").write_text("\n".join(lines) + "\n")
    print(json.dumps(m, indent=2))
    print(f"report: {path.with_suffix('.md').relative_to(ROOT)}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--ids", default="")
    ap.add_argument("--rescore", type=Path)
    ap.add_argument("--set", choices=["base", "hard", "all"], default="all")
    a = ap.parse_args()
    files = {"base": ["truth.jsonl"], "hard": ["truth_hard.jsonl"], "all": ["truth.jsonl", "truth_hard.jsonl"]}
    rows = [json.loads(line) for f in files["all" if a.rescore else a.set] for line in (ROOT / "data" / f).read_text().splitlines() if line.strip()]
    if a.rescore:
        a.rescore = a.rescore.resolve()
        saved = json.loads(a.rescore.read_text())
        report(a.rescore, rows, saved["runs"], saved["label"] + " (rescored)")
        return 0
    rows = [r for r in rows if not a.ids or r["id"] in a.ids.split(",")]

    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    from invoice_extractor.extract import extract

    runs = []
    for r in rows:
        t0 = time.time()
        ex = extract(ROOT / "data" / r["file"], model=a.model)
        runs.append({"id": r["id"], "fields": ex.fields, "error": ex.error, "model": ex.model, "stop_reason": ex.stop_reason,
                     "input_tokens": ex.input_tokens, "output_tokens": ex.output_tokens, "seconds": round(time.time() - t0, 2)})
        print(f"{r['id']} {'ok' if ex.fields else ex.error} ${ex.cost:.4f}", file=sys.stderr)
    stamp = time.strftime("%Y%m%d-%H%M")
    out = ROOT / "eval" / "results" / f"{a.set}-{a.model}-{stamp}.json"
    out.parent.mkdir(exist_ok=True)
    label = f"{a.set} set · {a.model} · {len(runs)} documents"
    out.write_text(json.dumps({"label": label, "runs": runs}, indent=1))
    report(out, rows, runs, label)
    return 0


if __name__ == "__main__":
    sys.exit(main())
