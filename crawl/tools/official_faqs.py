"""crawl/<fresh>/official_faqs.json (expand_faqs.js) -> data/structured/website_faqs_official.json.   python official_faqs.py <fresh dir>
Where the site contradicts itself the answer keeps what both pages agree on; the conflicts are listed for the owner."""
import json, re, sys
from pathlib import Path
S = Path(__file__).resolve().parents[2] / "data" / "structured"
d = json.loads((Path(sys.argv[1]) / "official_faqs.json").read_text(encoding="utf-8"))
SKIP = r"Host an Event|Immediate Help|Ready to test drive|Why Choose"
FIX = {
    "How long does a typical service take?": ("express service (90 minutes)", "60-minute Express Maintenance (EM60)", "express service: 90 minutes on /faq, 60 minutes on /service and /service/express"),
    "Can I extend my warranty after purchase?": ("up to 5 years or 1,40,000 km, whichever comes first", "up to 5 years; the km limit depends on the model and plan", "extended warranty: 5 years / 1,40,000 km on /faq, 5 years / 2,20,000 km on most model pages (Hilux 1,50,000 km)"),
}
items, conflicts = [], []
for o in d["items"]:
    if not o["answer"] or re.search(SKIP, o["question"], re.I): continue
    if o["question"] in FIX:
        a, b, why = FIX[o["question"]]
        if a in o["answer"]: o = {**o, "answer": o["answer"].replace(a, b), "site_answer": o["answer"]}; conflicts.append(why)
    if o["question"] == "Need Emergency Assistance?":
        o = {**o, "question": "Need emergency assistance or roadside help?", "answer": o["answer"] + " Call +91 9643101006."}
    items.append(o)
(S / "website_faqs_official.json").write_text(json.dumps({"fetched_at": d["fetched_at"], "conflicts_on_site": conflicts, "items": items}, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(items), "official FAQs;", conflicts)
