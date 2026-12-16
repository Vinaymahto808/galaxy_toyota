"""Merge crawl/state/services_fresh.jsonl into crawl/pages.jsonl: every line whose url is re-crawled is replaced in
place by the fresh record (rendered_text dropped to keep the pages.jsonl schema); URLs not yet present are appended.
Backup: pages.jsonl.bak_20261205_svc (made once, never overwritten). The merge base is the CURRENT pages.jsonl (not the
backup), so pages added/updated by crawl.js after the backup are kept on re-runs (fix 2026-12-09).
   python D:/galaxy_toyota_bot/crawl/tools/merge_services.py"""
import json, shutil
from pathlib import Path

CRAWL = Path(__file__).resolve().parents[1]
PAGES = CRAWL / "pages.jsonl"
BAK = CRAWL / "pages.jsonl.bak_20261205_svc"
if not BAK.exists():
    shutil.copy2(PAGES, BAK)

fresh = {}
for line in (CRAWL / "state" / "services_fresh.jsonl").read_text(encoding="utf8").splitlines():
    if line.strip():
        r = json.loads(line)
        if r.get("status") == "error":
            continue
        r.pop("rendered_text", None)
        fresh[r["url"]] = r

out, replaced, seen = [], 0, set()
for line in PAGES.read_text(encoding="utf8").splitlines():
    if not line.strip():
        continue
    try:
        url = json.loads(line).get("url")
    except Exception:
        out.append(line); continue
    if url in fresh:
        out.append(json.dumps(fresh[url], ensure_ascii=False)); replaced += 1; seen.add(url)
    else:
        out.append(line)
added = [u for u in fresh if u not in seen]
for u in added:
    out.append(json.dumps(fresh[u], ensure_ascii=False))
tmp = PAGES.with_suffix(".jsonl.tmp")
tmp.write_text("\n".join(out) + "\n", encoding="utf8")
tmp.replace(PAGES)
print(json.dumps({"replaced": replaced, "added": added, "lines": len(out)}))
