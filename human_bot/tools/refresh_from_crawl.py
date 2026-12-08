"""Rebuild data/structured from the crawler's API captures (crawl/api/vehicles.php.json, crawl/locations.json,
crawl/api/offers.php.json) and print what changed against the current files.

    python human_bot/tools/refresh_from_crawl.py [--dry]

The site's own JSON is the cleanest source: variant prices (ex-showroom Delhi), specs, warranty, seating, the
indicative on-road range the site shows, and the locations exactly as served. The old files are kept as *.prev.json.
Neha keeps her rules: she says ex-showroom Delhi prices; on-road, offers' validity and discounts are confirmed by the
team (the on-road range is stored for reference only).
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CRAWL = ROOT / "crawl"
OUT = ROOT / "data" / "structured"
TODAY = time.strftime("%Y-%m-%d")
SITE = "https://www.galaxytoyota.in"
CAT = {"Sales": "Sales", "Service": "Service", "UsedCars": "UsedCars", "Used Cars": "UsedCars", "Bodyshop": "Bodyshop", "Body Shop": "Bodyshop"}


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower().replace("+", " plus")).strip("-")


def fuels(text: str) -> list[str]:
    t = (text or "").lower()
    return [f for f in ("petrol", "diesel", "cng", "hybrid", "electric") if f in t or (f == "electric" and " ev" in t)]


def main() -> None:
    dry = "--dry" in sys.argv
    veh = json.loads((CRAWL / "api" / "vehicles.php.json").read_text(encoding="utf-8"))
    locs = json.loads((CRAWL / "locations.json").read_text(encoding="utf-8"))
    offers_api = json.loads((CRAWL / "api" / "offers.php.json").read_text(encoding="utf-8"))
    models, variants, pricing, specs = [], [], [], []
    for v in veh:
        key = v["id"]
        ft = fuels(v.get("fuelType") or "") or fuels(" ".join(x.get("engine", "") for x in v.get("variants") or []))
        if key == "ebella":
            ft = ["electric"]
        models.append({
            "business_unit": "galaxy_toyota", "model_key": key, "name": v["name"], "brand": "Toyota", "body_type": v.get("type"),
            "fuel_types": ft, "seating_capacity": int(v["seatingCapacity"]) if str(v.get("seatingCapacity") or "").isdigit() else None,
            "airbags": int(v["airbags"]) if str(v.get("airbags") or "").isdigit() else None,
            "warranty_text": v.get("warranty"), "mileage_text": v.get("mileage"), "engine_text": v.get("engine"),
            "transmission_text": v.get("transmission"), "price_range_text": v.get("priceRange"),
            "on_road_range_text_reference_only": v.get("onRoadRange"),
            "tagline": v.get("tagline"), "short_description": v.get("description"),
            "colors": [c.get("name") for c in v.get("colors") or []],
            "source": "galaxytoyota.in api/vehicles.php", "fetched": TODAY, "source_url": f"{SITE}/vehicle/{key}"})
        for x in v.get("variants") or []:
            vk = slug(x["name"])
            variants.append({"model_key": key, "variant_key": vk, "name": x["name"], "fuel_type": (fuels(x.get("engine", "")) or ft or [None])[0],
                             "transmission": x.get("transmission"), "engine": x.get("engine"), "source": "galaxytoyota.in"})
            if x.get("price_numeric"):
                pricing.append({"model_key": key, "variant_key": vk, "price_type": "ex_showroom", "city": "Delhi",
                                "price": int(round(float(x["price_numeric"]) * 100_000)), "currency": "INR",
                                "effective_from": TODAY, "effective_until": None, "source": "galaxytoyota.in api/vehicles.php",
                                "source_url": f"{SITE}/vehicle/{key}"})
        for grp in v.get("specifications") or []:
            for e in grp.get("entries") or []:
                specs.append({"model_key": key, "group_title": grp.get("title"), "label": e.get("label"), "value": e.get("value"),
                              "source": "galaxytoyota.in"})
    dealers = [{"business_unit": "galaxy_toyota", "slug": d["slug"], "name": d["name"], "category": CAT.get(d["category"], d["category"]),
                "area": d["area"], "address": d["address"], "city": d.get("city"), "state": d.get("state"), "pincode": d.get("pincode"),
                "phones": d.get("phones") or [], "email": d.get("email"), "hours": d.get("hours"), "map_url": d.get("map_url"),
                "active": bool(d.get("active", 1)), "source": "galaxytoyota.in api/locations.php", "fetched": TODAY,
                "source_url": f"{SITE}/locations/{d['slug']}"} for d in locs if d.get("active", 1)]
    mkeys = {m["model_key"] for m in models}
    offers = []
    for o in offers_api:
        low = (o.get("id", "") + " " + o.get("title", "")).lower()
        key = next((k for k in sorted(mkeys, key=len, reverse=True) if k in low), None)
        if not key:
            continue
        blob = " ".join([o.get("description") or ""] + list(o.get("terms") or []))
        amt = re.search(r"up to ₹\s?([\d,]+)", blob, re.I)
        offers.append({"offer_key": o["id"], "business_unit": "galaxy_toyota", "model_key": key, "offer_type": o.get("type", "sales"),
                       "title": o.get("title"), "description": re.sub(r"\s+", " ", o.get("description") or "").strip(),
                       "terms": [t.strip() for t in o.get("terms") or []], "max_benefit_inr": int(amt.group(1).replace(",", "")) if amt else None,
                       "raw_expiry_text": o.get("expiry") or None, "valid_from": None, "valid_until": None,
                       "status": "website_listed_unverified_validity", "source": "galaxytoyota.in api/offers.php", "fetched": TODAY,
                       "source_url": f"{SITE}/offers"})

    new = {"models": models, "variants": variants, "pricing": pricing, "specifications": specs, "dealers": dealers, "offers": offers}
    for name, rows in new.items():
        f = OUT / f"{name}.json"
        old = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
        print(f"{name}: {len(old)} -> {len(rows)}")
        if name == "pricing":
            o = {(r["model_key"], r["variant_key"]): r["price"] for r in old}
            n = {(r["model_key"], r["variant_key"]): r["price"] for r in rows}
            ch = [(k, o.get(k), n.get(k)) for k in sorted(set(o) | set(n)) if o.get(k) != n.get(k)]
            print("  price changes:", ch[:20] if ch else "none")
        if name == "dealers":
            o = {r["slug"]: (r["address"], tuple(r["phones"]), r["hours"]) for r in old}
            n = {r["slug"]: (r["address"], tuple(r["phones"]), r["hours"]) for r in rows}
            print("  dealer changes:", [k for k in set(o) | set(n) if o.get(k) != n.get(k)] or "none")
        if not dry:
            if f.exists():
                f.with_suffix(".prev.json").write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
            f.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
