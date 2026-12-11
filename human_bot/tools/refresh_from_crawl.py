"""Rebuild data/structured from the crawler's API captures (crawl/api/vehicles.php.json, crawl/locations.json,
crawl/api/offers.php.json) and print what changed against the current files.

    python human_bot/tools/refresh_from_crawl.py [--dry] [--out DIR] [--crawl DIR]

--out DIR writes the new files to DIR (compared against data/structured) instead of replacing data/structured.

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


DEALER_FIELDS = ("name", "area", "address", "city", "state", "pincode", "phones", "email", "hours", "map_url")


def _load(f: Path) -> list:
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


# "up to ₹45,000" / "up to ₹2,68,300" / "up to ₹3 lakh" (2026-12-09: "₹3 lakh" was stored as max_benefit_inr = 3)
_UPTO = r"up to ₹\s?([\d,]+(?:\.\d+)?)\s*(lakhs?|lacs?|crores?|cr)?\b"
_MODEL_WORDS = {"lc300": ("land cruiser", "lc300", "lc 300"), "crysta": ("crysta",), "hycross": ("hycross", "hy cross")}


def _inr(m) -> int | None:
    if not m:
        return None
    n = float(m.group(1).replace(",", ""))
    unit = (m.group(2) or "").lower()
    return int(round(n * (10_000_000 if unit.startswith("cr") else 100_000 if unit.startswith("la") else 1)))


def _models_in(text: str, mkeys: set) -> list[str]:
    """Model keys named in text, in order of appearance; 'fortuner legender' -> legender only."""
    found = []
    for k in mkeys:
        idx = [text.find(w) for w in _MODEL_WORDS.get(k, (k,)) if w in text]
        if idx:
            found.append((min(idx), k))
    keys = [k for _, k in sorted(found)]
    if "legender" in keys and "fortuner" in keys:
        keys.remove("fortuner")
    return keys


def _benefit_for(blob: str, key: str) -> int | None:
    """In a multi-model offer, the 'up to ₹X' written just before this model's name ('up to ₹1 lakh* on the Toyota Taisor')."""
    low = blob.lower()
    pos = min((low.find(w) for w in _MODEL_WORDS.get(key, (key,)) if w in low), default=-1)
    if pos < 0:
        return None
    best = None
    for m in re.finditer(_UPTO, blob, re.I):
        if m.end() <= pos and pos - m.end() < 60 and not re.search(r"up to|,|\band\b", blob[m.end():pos], re.I):
            best = m
    return _inr(best)


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower().replace("+", " plus")).strip("-")


def fuels(text: str) -> list[str]:
    t = (text or "").lower()
    return [f for f in ("petrol", "diesel", "cng", "hybrid", "electric") if f in t or (f == "electric" and " ev" in t)]


def main() -> None:
    dry = "--dry" in sys.argv
    global CRAWL
    if "--crawl" in sys.argv:                 # --crawl DIR: read a scratch crawl (CRAWL_OUT of crawl.js + build.js) instead
        CRAWL = Path(sys.argv[sys.argv.index("--crawl") + 1])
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
        desc = re.sub(r"\s+", " ", o.get("description") or "").strip()
        terms = [t.strip().strip("|").strip() for t in o.get("terms") or [] if t.strip().strip("|").strip()]
        blob = " ".join([desc] + terms)
        # every model the offer names (2026-12-09 site: "Exciting Benefits on Toyota Hyryder, Taisor & Glanza" = 3 models,
        # "Toyota Land Cruiser EMI ..." was dropped: the key is lc300); "Fortuner Legender" is the Legender only
        keys = _models_in(low, mkeys) or _models_in(desc.lower(), mkeys)[:1]
        if not keys:
            print("  offer skipped (no model named):", o.get("id"))
            continue
        emi = re.search(r"EMI (?:starting )?(?:at|from) (?:just )?₹\s?([\d,]+)", blob, re.I)
        for key in keys:
            amt = _benefit_for(blob, key) if len(keys) > 1 else _inr(re.search(_UPTO, blob, re.I))
            offers.append({"offer_key": o["id"] if len(keys) == 1 else f"{o['id']}__{key}", "business_unit": "galaxy_toyota",
                           "model_key": key, "offer_type": o.get("type", "sales"),
                           "title": o.get("title"), "description": desc,
                           "terms": terms, "max_benefit_inr": amt,
                           "emi_from_inr": int(emi.group(1).replace(",", "")) if emi else None,
                           "raw_expiry_text": o.get("expiry") or None, "valid_from": None, "valid_until": None,
                           "status": "website_listed_unverified_validity", "source": "galaxytoyota.in api/offers.php", "fetched": TODAY,
                           "source_url": f"{SITE}/offers"})

    new = {"models": models, "variants": variants, "pricing": pricing, "specifications": specs, "dealers": dealers, "offers": offers}
    # Hand edits made after a refresh (QA, 2026-12-09) must survive the next refresh while the website still says the same:
    #  - offers: a row marked stale (status "stale_*", stale_note) stays hidden while its title/description/expiry are unchanged;
    #  - dealers: a tidied field (e.g. address casing) is kept while the site's value equals the last refresh's site value
    #    (crawl_site_values.json snapshot; the first time, the dealers.prev.json written by the previous refresh).
    snap_f = OUT / "crawl_site_values.json"
    snap = json.loads(snap_f.read_text(encoding="utf-8")) if snap_f.exists() else {}
    if not snap.get("dealers") and (OUT / "dealers.prev.json").exists():
        snap["dealers"] = {r["slug"]: {k: r.get(k) for k in DEALER_FIELDS} for r in _load(OUT / "dealers.prev.json")}
    new_snap = {"dealers": {r["slug"]: {k: r.get(k) for k in DEALER_FIELDS} for r in dealers}}
    old_off = {r["offer_key"]: r for r in _load(OUT / "offers.json")}
    for r in offers:
        o = old_off.get(r["offer_key"])
        if o and str(o.get("status") or "").startswith("stale") and all(o.get(k) == r.get(k) for k in ("title", "description", "raw_expiry_text")):
            r["status"] = o["status"]
            if o.get("stale_note"):
                r["stale_note"] = o["stale_note"]
    old_dl = {r["slug"]: r for r in _load(OUT / "dealers.json")}
    kept = []
    for r in dealers:
        o, base = old_dl.get(r["slug"]), (snap.get("dealers") or {}).get(r["slug"]) or {}
        for k in DEALER_FIELDS:
            if o and k in base and o.get(k) != r.get(k) and base.get(k) == r.get(k):
                r[k] = o[k]
                kept.append(f"{r['slug']}.{k}")
    if kept:
        print("kept hand edits (site value unchanged since last refresh):", kept)
    out_dir = OUT
    if "--out" in sys.argv:
        out_dir = Path(sys.argv[sys.argv.index("--out") + 1])
        out_dir.mkdir(parents=True, exist_ok=True)
    for name, rows in new.items():
        f = OUT / f"{name}.json"
        old = _load(f)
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
            g = out_dir / f"{name}.json"
            if f.exists():
                g.with_suffix(".prev.json").write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
            g.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    if not dry:
        (out_dir / "crawl_site_values.json").write_text(json.dumps(new_snap, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
