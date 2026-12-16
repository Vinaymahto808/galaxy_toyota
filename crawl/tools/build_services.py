"""Build data/structured/services.json + services_offers.json from the fresh service re-crawl
(crawl/state/services_fresh.jsonl, written by crawl_services.js). Text fields are copied from the rendered pages;
procedure "details" only restate what the pages say (no prices exist on any service page).
   python D:/galaxy_toyota_bot/crawl/tools/build_services.py"""
import json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FRESH = ROOT / "crawl" / "state" / "services_fresh.jsonl"
OUT = ROOT / "data" / "structured"
ORIGIN = "https://www.galaxytoyota.in"

recs = {}
for line in FRESH.read_text(encoding="utf8").splitlines():
    if line.strip():
        r = json.loads(line)
        recs[r["url"].replace(ORIGIN, "")] = r


def lines(path):
    return [l.strip() for l in recs[path]["main_text"].split("\n") if l.strip()]


# ---- hub (/service): card title -> (one-line description, included procedures), in page order
hub = {}
# rendered_text, not main_text: crawl.js's extractor de-duplicates repeated lines ("Included Procedures:", "View Details")
L = [l.strip() for l in recs["/service"]["rendered_text"].split("\n") if l.strip()]
for i, l in enumerate(L):
    if l == "Included Procedures:":
        title, desc = L[i - 2], L[i - 1]
        subs = []
        for x in L[i + 1:]:
            if x == "View Details":
                break
            subs.append(x)
        hub[title] = {"desc": desc, "subs": subs}


def category(path):
    """Category page: heading, tagline, 'About the Car Service' paragraph, the 4 numbered items."""
    L = lines(path)
    heading, tagline = L[0], L[1]
    about = L[L.index("About the Car Service") + 1]
    items = [L[i + 1] for i, x in enumerate(L) if re.fullmatch(r"0\d", x)]
    r = recs[path]
    return {"heading": heading, "tagline": tagline, "about": about, "includes": items,
            "meta_title": r["title"], "meta_description": r["meta_description"]}


# key, hub title, canonical path, alias paths (checked live 2026-12-05)
CATS = [
    ("scheduled", "Scheduled Maintenance", "/service/scheduled", ["/service/scheduled-maintenance"]),
    ("express", "Express Maintenance", "/service/express", ["/service/express-maintenance"]),
    ("repair", "General Repair", "/service/repair", ["/general-repair", "/service/general-repair"]),
    ("body_paint", "Body & Paint", "/service/body-paint", []),
    ("tgloss", "T-Gloss Car Detailing", "/service/t-gloss", ["/service/t-gloss-car-detailing-service"]),
    ("interior", "Interior Beautification", "/service/interior", ["/service/interior-beautification"]),
    ("exterior", "Exterior Beautification", "/service/exterior", ["/service/exterior-beautification"]),
    ("hygiene", "Health Care & Hygiene", "/service/hygiene", []),
    ("durability", "Durability & Safety Products", "/service/durability", ["/service/durability-safety-products"]),
    ("other", "Other Services", "/service/other", ["/service/other-services"]),
    ("value_added", "Value Added Services", "/service/value-added", ["/service/value-added-services"]),
]

# Procedure details: what the site itself says about each procedure. The site has NO separate detail page per
# procedure ("View Details" on /service opens the category page); the only procedure-level page is
# /extra-service/smiles (live, but not linked from any menu or card).
smiles = lines("/extra-service/smiles")
DETAILS = {
    "Periodic Maintenance": "Follows Toyota's recommended service intervals: engine oil replacement and filter changes, comprehensive inspections and fluid top-ups, done by Toyota-trained technicians with genuine parts and advanced diagnostic equipment. The page gives no km/month intervals.",
    "Multi-point Inspection": "Part of Scheduled Maintenance (\"Routine checks to ensure your Toyota remains reliable and retains its resale value\"); the page lists Periodic Vehicle Inspection and Fluid & Brake System Check. Multi-Point Vehicle Inspection is also included in Express Maintenance.",
    "EM60 Express Service": "High-speed maintenance by dual-technician teams in exactly 60 minutes. Includes quick periodic maintenance, engine oil & filter replacement, multi-point vehicle inspection and Toyota Genuine Parts; designed for busy owners to reduce waiting time.",
    "60-Minute Express Service": "Listed alongside EM60 Express Service under Express Maintenance: high-speed maintenance by dual-technician teams in exactly 60 minutes.",
    "Brake Cleaning & Adjustment": "Listed under General Repair: expert repairs for your Toyota using genuine parts and factory-standard diagnostic tools. The site has no separate page or further detail for this procedure.",
    "Engine Oil & Filter Change": "Listed under General Repair (genuine parts, factory-standard diagnostic tools). Engine oil & filter replacement is also part of Scheduled Maintenance and Express Maintenance.",
    "Chassis Alignment": "Listed under Body & Paint: precision bodywork to restore the car to factory condition after dents, scratches or accident damage. The site has no separate page or further detail for this procedure.",
    "Computerized Paint Matching": "Body & Paint uses computerized colour matching and Toyota-approved paint systems for a factory-quality finish (precision paintwork, scratch & paint damage repair).",
    "T-Gloss Detailing": "Toyota T Gloss treatment enhances paint gloss and creates a protective layer against everyday environmental elements, using Toyota-approved products; makes the car easier to clean and keeps it looking newer for longer. Page lists Ceramic Coating, Exterior Beautification, Alloy Wheel Polish and Headlamp Restoration.",
    "Interior Enrichment": "Interior Beautification: thorough cleaning and conditioning of upholstery, carpets, dashboards and air vents to restore cabin showroom freshness. Page lists complete interior cleaning, upholstery & surface care, carpet & odour treatment, interior detailing & glass care.",
    "Toyota Car Spa Service": "Exterior Beautification: comprehensive exterior cleaning and detailing of paintwork, alloy wheels, glass and exterior trims to restore shine and protect the finish. Page lists exterior wash & cleaning, paint protection & polishing, alloy wheel & tyre care, glass & exterior trim care.",
    "PM 2.5 Air Filter": "Listed under Health Care & Hygiene: \"Breathe cleaner air inside your vehicle with specialized cabin filtration systems.\" The hygiene page covers cabin sanitization, AC vent & air quality care, interior surface disinfection and odour removal.",
    "Underbody Protection": "Durability & Safety: protective treatments and Toyota-recommended processes to protect the underbody against harsh weather, road conditions and daily wear. Page also lists Anti-Rust Treatment, Silencer Coating and Protective Coatings.",
    "Ceramic Coating": "Listed under Durability & Safety Products (long-term protection of paint against the elements) and as part of T-Gloss Detailing. The site gives no separate detail or price for it.",
    "Tyre Rotation & Balancing": "Listed under Other Services: essential care for tyres to maximize performance and safety. The page lists tyre rotation, battery check, fluid top-ups and wiper replacement.",
    "Battery Health Check": "Listed under Other Services: essential care for electrical systems (battery check), done by Toyota-trained technicians with genuine parts.",
    "Smiles Annual Maintenance": " ".join([smiles[2], "Benefits listed: " + ", ".join(smiles[3:7]) + "."]),
}
PROC_PATH = {"Smiles Annual Maintenance": "/extra-service/smiles"}

services = []
for key, hub_title, path, aliases in CATS:
    c = category(path)
    h = hub[hub_title]
    services.append({
        "key": key,
        "name": hub_title,
        "path": path,
        "summary": h["desc"],
        "procedures": [{"name": p, "path": PROC_PATH.get(p, ""), "details": DETAILS[p]} for p in h["subs"]],
        "prices": [],
        "page_heading": c["heading"],
        "tagline": c["tagline"],
        "about": c["about"],
        "includes": c["includes"],
        "meta_title": c["meta_title"],
        "meta_description": c["meta_description"],
        "alias_paths": aliases,
        "url": ORIGIN + path,
        "fetched": recs[path]["fetched_at"][:10],
    })

missing = [p for s in services for p in [x["name"] for x in s["procedures"]] if p not in DETAILS]
assert not missing, missing
(OUT / "services.json").write_text(json.dumps(services, indent=2, ensure_ascii=False) + "\n", encoding="utf8")

# ---- service packages + offers
L = lines("/service-packages")
packages = []
for name in ("Essential Care", "Premium Shield", "Elite Protection"):
    i = L.index(name)
    feats, rec_for = [], ""
    for x in L[i + 2:]:
        if x.startswith("Recommended for:"):
            rec_for = x.split(":", 1)[1].strip()
            break
        if x != "Included Features":
            feats.append(x)
    packages.append({"name": name, "description": L[i + 1], "features": feats, "recommended_for": rec_for, "price": None})
why = L.index("Why Choose Galaxy Toyota Service Packages?")
faq_i = L.index("Frequently Asked Questions")
benefits = [{"title": L[j], "text": L[j + 1]} for j in range(why + 1, faq_i, 2)]
faq = [{"q": L[j], "a": L[j + 1]} for j in range(faq_i + 1, len(L) - 1, 2)]
pk = recs["/service-packages"]
offers = {
    "fetched": pk["fetched_at"][:10],
    "service_packages": {
        "path": "/service-packages", "url": ORIGIN + "/service-packages",
        "summary": L[1],
        "packages": packages,
        "why_choose": benefits,
        "faq": faq,
        "prices_on_page": [p["value"] for p in pk.get("prices", [])],
        "validity_dates_on_page": pk.get("dates_found", []),
        "note": "The page states no package prices and no validity dates; prices come from the service advisor.",
    },
    "serviceoffer": {
        "path": "/serviceoffer", "status": recs["/serviceoffer"]["status"],
        "note": "Page not found (the site's 404 page) on 2026-12-05; no service offers are published there.",
    },
    "smiles": {"path": "/extra-service/smiles", "title": smiles[0], "tagline": smiles[1], "text": smiles[2], "benefits": smiles[3:7]},
}
(OUT / "services_offers.json").write_text(json.dumps(offers, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
print("services", len(services), "procedures", sum(len(s["procedures"]) for s in services), "packages", len(packages))
