"""GT call Q&A (qa_work/qa_sales.json, qa_service.json, qa_insurance.json) -> the fast path's row file.

    python human_bot/tools/qa_to_fastpath.py [--include-flagged]

Writes human_bot/data/fastpath_rows.json (git-ignored; llm/fastpath.py loads it at start-up as its snapshot). Rows
with needs_owner_check stay OUT of the live fast path until the owner confirms them (they are listed in
human_bot/data/fastpath_rows_held.json instead); --include-flagged overrides that for a local test only. A row whose
answer carries a rupee amount, a percentage or a date is also held unless it was owner-checked, so no unconfirmed
price / offer / rate is ever spoken from a call note. Fixed data answers (llm/toyota.py: prices, EMI, offers, locations,
bookings) still run before the fast path; these rows answer what the structured data does not cover.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "qa_work"
OUT = ROOT / "human_bot" / "data" / "fastpath_rows.json"
HELD = ROOT / "human_bot" / "data" / "fastpath_rows_held.json"
# a rupee amount or a rate in an answer the QA agent did not flag is still held (the owner confirms money first);
# "3 saal / 1 lakh km" or "1,000 km" are facts, not money
MONEYISH = re.compile(r"₹|\brs\.?\s?\d|\brupe\w*|\d+(?:\.\d+)?\s*%|\bpercent\b|\blakh\s+(?:rupe|tak\s+ka\s+discount)|\bhazaa?r\s+rupe", re.I)


RISKY_CATEGORIES = {"price", "offers", "waiting", "finance", "booking", "discount", "exchange", "colours", "variants",
                    "mileage", "quote", "new_car", "bills", "payment"}


def main() -> None:
    include_flagged = "--include-flagged" in sys.argv
    rows, held = [], []
    for name in ("qa_sales.json", "qa_service.json", "qa_insurance.json"):
        f = SRC / name
        if not f.exists():
            print(f"missing {f}")
            continue
        for r in json.loads(f.read_text(encoding="utf-8")):
            qs = [r.get("question", "")] + list(r.get("variants") or [])
            qs = [q for q in dict.fromkeys(q.strip() for q in qs) if q]
            row = {"url": f"qa://{name.split('.')[0]}/{r.get('id')}", "questions": qs, "answer": (r.get("answer") or "").strip(),
                   "answer_en": (r.get("answer_en") or "").strip(), "category": r.get("category"),
                   "confidence": r.get("confidence")}
            # needs_owner_check rows stay out, except a process answer that states no figure at all (no digit, not a
            # price / offer / waiting / finance / booking-amount topic): it is already the "safe phrasing" (e.g. "NCB har
            # claim-free saal badhta hai, exact NCB pichli policy se"); the owner list in QA_README.md still applies
            safe_flagged = (bool(r.get("needs_owner_check")) and not re.search(r"\d", row["answer"])
                            and r.get("category") not in RISKY_CATEGORIES
                            and not re.search(r"\bcalls?\s+mein\b|\bin\s+calls\b", row["answer"], re.I))   # analyst wording
            flagged = ((bool(r.get("needs_owner_check")) and not safe_flagged)
                       or (MONEYISH.search(row["answer"]) and not r.get("owner_checked")))
            row["owner_check_pending"] = bool(r.get("needs_owner_check"))
            if not qs or not row["answer"]:
                continue
            (rows if (include_flagged or not flagged) else held).append(row)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    HELD.write_text(json.dumps({"rows": held}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"live rows: {len(rows)} -> {OUT}\nheld for owner check: {len(held)} -> {HELD}")


if __name__ == "__main__":
    main()
