"""invoices process <folder> [--out out/] [--model claude-haiku-5-5]
invoices read <file>      (print the extracted fields and the checks for one document)"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser(prog="invoices")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("process", help="extract and check every PDF/image in a folder")
    pr.add_argument("folder", type=Path)
    pr.add_argument("--out", type=Path, default=ROOT / "out")
    pr.add_argument("--model", default=None)
    rd = sub.add_parser("read", help="extract and check one document")
    rd.add_argument("file", type=Path)
    rd.add_argument("--model", default=None)
    a = ap.parse_args()

    from .extract import extract
    from .pipeline import files_in, process
    from .rules import check

    if a.cmd == "read":
        ex = extract(a.file, **({"model": a.model} if a.model else {}))
        print(json.dumps(ex.fields, indent=2, ensure_ascii=False) if ex.fields else ex.error)
        for i in check(ex.fields) if ex.fields else []:
            print(f"  ! {i.code}: {i.message}")
        print(f"(${ex.cost:.4f})", file=sys.stderr)
        return 0
    results = process(files_in(a.folder), a.out, model=a.model)
    ready = sum(r.ready for r in results)
    print(f"{len(results)} documents: {ready} ready, {len(results) - ready} for review -> {a.out}/ready.csv, review.csv")
    print(f"(${sum(r.extraction.cost for r in results):.4f})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
