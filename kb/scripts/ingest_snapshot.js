// Index the captured galaxytoyota.in pages (data/site_snapshot/galaxytoyota_pages.jsonl.gz) into the Toyota KB.
// The live site answers automated requests with a Cloudflare browser check (HTTP 403), so the crawler cannot reach
// it; this feeds the same pipeline (extract -> chunk -> embed -> store) from the snapshot instead.
//
//   node scripts/ingest_snapshot.js [--file ../data/site_snapshot/galaxytoyota_pages.jsonl.gz] [--limit N]
import { readFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { settings, getWebsite } from "../src/config.js";
import { KnowledgeStore } from "../src/store/sqlite.js";
import { processPage } from "../src/pipeline.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const arg = (k, d) => { const i = process.argv.indexOf(k); return i > 0 ? process.argv[i + 1] : d; };
const file = resolve(HERE, arg("--file", "../../data/site_snapshot/galaxytoyota_pages.jsonl.gz"));
const limit = Number(arg("--limit", "0")) || Infinity;
const SKIP = /\/(privacy-policy|terms|disclaimer|insurance)$/;   // legal boilerplate; /insurance was captured as a 403 page

const site = getWebsite("galaxy_toyota");
const store = new KnowledgeStore(settings.dbPath);
store.upsertWebsite(site);
const jobId = store.startJob(site.id, "crawl");
const lines = gunzipSync(readFileSync(file)).toString("utf8").split("\n").filter(Boolean);
const stats = { indexed: 0, unchanged: 0, thin: 0, failed: 0, skipped: 0, chunks: 0 };
let n = 0;
for (const line of lines) {
  if (n >= limit) break;
  const p = JSON.parse(line);
  const url = (p.final_url || p.url).replace(/\/$/, "") || p.url;
  if (SKIP.test(url)) { stats.skipped++; continue; }
  n++;
  try {
    const r = await processPage({ store, site, url: p.final_url || p.url, html: p.html, httpStatus: 200, jobId });
    stats[r.outcome] = (stats[r.outcome] ?? 0) + 1;
    stats.chunks += r.chunks || 0;
  } catch (err) {
    stats.failed++;
    console.error("failed", url, String(err.message).slice(0, 200));
  }
}
store.finishJob(jobId, stats.failed ? "partial" : "done", stats);
console.log(JSON.stringify({ db: settings.dbPath, ...stats, stats: store.stats(site.id) }));
