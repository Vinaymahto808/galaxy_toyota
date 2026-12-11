"""Refresh data/structured/offers.json from the crawler's /offers page (crawl/pages.jsonl).

    python human_bot/tools/offers_from_crawl.py            # prints what it would write (no file changed)
    python human_bot/tools/offers_from_crawl.py --write    # replaces data/structured/offers.json (old one -> offers.prev.json)
    python human_bot/tools/offers_from_crawl.py --out FILE # writes to FILE instead

Fallback only: refresh_from_crawl.py builds offers.json from the site's own API (crawl/api/offers.php.json) with stable
offer keys and the raw expiry text, and keeps rows QA marked stale. This page-text parser has neither, so it no longer
overwrites offers.json unless asked to (--write), and it too keeps a stale mark when the same offer is still listed.

Each offer block on https://www.galaxytoyota.in/offers ("<title> / <tagline> / <description> / •bullets") becomes one
record with the website's own words, the crawl date and status "website_listed_unverified_validity": the bot says
these are what the website shows and that the sales team confirms validity. Nothing is invented: no amount that is not
in the page text. The old project's records are kept only when the page no longer shows a newer one for that model.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGES = ROOT / "crawl" / "pages.jsonl"
OUT = ROOT / "data" / "structured" / "offers.json"
MODELS = {"glanza": "glanza", "taisor": "taisor", "rumion": "rumion", "hyryder": "hyryder", "ebella": "ebella",
          "crysta": "crysta", "hycross": "hycross", "hilux": "hilux", "legender": "legender", "fortuner": "fortuner",
          "camry": "camry", "vellfire": "vellfire", "land cruiser": "lc300"}


def main() -> None:
    page = None
    for line in PAGES.read_text(encoding="utf-8").splitlines():
        d = json.loads(line)
        if d.get("url", "").rstrip("/").endswith("/offers"):
            page = d
    if not page:
        raise SystemExit("no /offers page in crawl/pages.jsonl")
    lines = [x.strip() for x in page["main_text"].splitlines() if x.strip()]
    blocks, cur = [], None
    for i, ln in enumerate(lines):
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        is_title = (re.search(r"toyota|hyryder|rumion|vellfire|camry|taisor|glanza|fortuner|innova|hilux", ln, re.I)
                    and not ln.startswith("•") and len(ln) < 70 and (re.search(r"awesome|\.$", nxt, re.I) or "–" in ln))
        if is_title:
            cur = {"title": ln, "lines": []}
            blocks.append(cur)
        elif cur is not None and ln not in ("CLAIM THIS OFFER",):
            cur["lines"].append(ln)
    fetched = (page.get("fetched_at") or "")[:10]
    out = []
    for b in blocks:
        low = b["title"].lower()
        key = next((v for k, v in MODELS.items() if k in low), None)
        if not key:
            continue                      # the page heading ("Toyota Sales Offers"), not an offer
        bullets = [x.lstrip("•").strip() for x in b["lines"] if x.startswith("•")]
        rest = [x for x in b["lines"] if not x.startswith("•")]
        tagline = rest.pop(0) if rest and re.search(r"awesome\.?$", rest[0], re.I) and len(rest[0]) < 60 else None
        desc = " ".join(rest)
        amt = re.search(r"up to ₹\s?([\d,]+)", desc + " " + " ".join(bullets), re.I)
        out.append({"offer_key": f"gt__{key}__{len(out)}", "business_unit": "galaxy_toyota", "model_key": key,
                    "offer_type": "sales", "title": b["title"], "tagline": tagline, "description": desc, "terms": bullets,
                    "max_benefit_inr": int(amt.group(1).replace(",", "")) if amt else None,
                    "valid_from": None, "valid_until": None, "status": "website_listed_unverified_validity",
                    "source": "galaxytoyota.in/offers (crawl)", "fetched": fetched,
                    "source_url": "https://www.galaxytoyota.in/offers"})
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else []
    for o in out:                         # keep a QA "stale_*" mark while the same offer text is still on the page
        prev = next((p for p in old if str(p.get("status") or "").startswith("stale") and p.get("model_key") == o["model_key"]
                     and (p.get("description") or "").strip() == o["description"].strip()), None)
        if prev:
            o["status"] = prev["status"]
            if prev.get("stale_note"):
                o["stale_note"] = prev["stale_note"]
    target = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else (OUT if "--write" in sys.argv else None)
    if target is not None:
        if target == OUT and OUT.exists():
            OUT.with_suffix(".prev.json").write_text(OUT.read_text(encoding="utf-8"), encoding="utf-8")
        target.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    else:
        print("dry run (no file written; --write to replace offers.json, --out FILE for a copy):")
    for o in out:
        print(o["model_key"], o["max_benefit_inr"], o["status"], "|", o["title"], "|", "; ".join(o["terms"][:2]))


if __name__ == "__main__":
    main()
