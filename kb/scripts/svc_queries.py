"""Service-page retrieval check against the live KB (port 4160). Prints top-5 (url, title, score) per query.
   python kb/scripts/svc_queries.py [out.json]"""
import json, os, sys, urllib.parse, urllib.request

QUERIES = [
    "T-Gloss detailing kya hai",
    "EM60 express service kitne time",
    "Smiles annual maintenance plan",
    "PM 2.5 air filter",
    "ceramic coating",
    "underbody protection",
    "interior enrichment cleaning",
    "Toyota car spa service",
    "brake cleaning and adjustment",
    "service packages essential care premium shield elite protection",
    "tyre rotation balancing battery health check",
    "computerized paint matching body and paint",
]
out = {}
for q in QUERIES:
    url = f"http://127.0.0.1:{os.environ.get('KB_TEST_PORT', '4160')}/api/knowledge/search?" + urllib.parse.urlencode({"website": "galaxy_toyota", "q": q, "k": 5})
    with urllib.request.urlopen(url, timeout=30) as r:
        body = json.load(r)
    hits = [{"url": h.get("url") or h.get("canonical"), "title": h.get("title"), "score": round(float(h.get("score") or 0), 4)} for h in body.get("results", [])]
    out[q] = {"mode": body.get("mode"), "hits": hits}
    print(f"\n## {q}  [{body.get('mode')}]")
    for i, h in enumerate(hits, 1):
        print(f"  {i}. {h['url']}  | {str(h['title'])[:70]}")
if len(sys.argv) > 1:
    with open(sys.argv[1], "w", encoding="utf8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
