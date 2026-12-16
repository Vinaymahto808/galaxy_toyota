"""The website's current offers (api/offers.php, saved by crawl.js) -> data/structured/offers.json.
    python crawl/tools/build_offers.py <crawl dir with api/offers.php.json>        one row per model; nothing is added that the page does not say"""
import datetime, json, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
src = Path(sys.argv[1]) / "api" / "offers.php.json"
NAMES = [("legender", r"legender"), ("fortuner", r"fortuner(?! legender)"), ("hilux", r"hilux"), ("crysta", r"crysta"), ("hycross", r"hy ?cross"), ("lc300", r"land cruiser"),
         ("rumion", r"rumion"), ("hyryder", r"hyryder"), ("taisor", r"taisor"), ("glanza", r"glanza"), ("camry", r"camry"), ("vellfire", r"vellfire"), ("ebella", r"ebella")]
num = lambda s: int(s.replace(",", ""))
rows = []
for o in json.loads(src.read_text(encoding="utf-8")):
    text = re.sub(r"\s+", " ", o["description"]).strip(); title = o["title"].strip()
    keys = [k for k, r in NAMES if re.search(r, title, re.I)]
    terms = [t.strip().rstrip("|") for t in o.get("terms") or []]
    emi = re.search(r"EMI starting at (?:just )?₹([\d,]+)", text)
    for k in keys or [None]:
        ben = None
        if len(keys) > 1:      # "up to ₹3 lakh* on the Toyota Urban Cruiser Hyryder, up to ₹1 lakh* on the Toyota Taisor"
            m = re.search(r"up to ₹([\d.]+) lakh\*? on the (?:Toyota )?(?:Urban Cruiser )?(?:Toyota )?" + dict(NAMES)[k], text, re.I); ben = int(float(m.group(1)) * 100000) if m else None
        else:
            m = re.search(r"benefits of up to ₹([\d,]+)", text); ben = num(m.group(1)) if m else None
        rows.append({"offer_key": re.sub(r"\W+", "-", o["id"]).strip("-").lower() + (f"-{k}" if len(keys) > 1 else ""), "business_unit": "galaxy_toyota", "model_key": k, "offer_type": o.get("type") or "sales",
                     "title": title, "description": text, "terms": terms, "max_benefit_inr": ben, "emi_from_inr": num(emi.group(1)) if emi else None, "raw_expiry_text": o.get("expiry") or None,
                     "valid_from": None, "valid_until": None, "status": "website_listed_unverified_validity", "source": "galaxytoyota.in api/offers.php",
                     "fetched": datetime.date.fromtimestamp(src.stat().st_mtime).isoformat(), "source_url": "https://www.galaxytoyota.in/offers"})
(ROOT / "data/structured/offers.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
for r in rows: print(r["model_key"], r["max_benefit_inr"], r["emi_from_inr"], r["offer_key"])
