// Index the crawler agent's output (crawl/pages.jsonl: url, title, main_text, ... no html) into the Toyota KB.
// Each page becomes a small HTML document (title + one <p> per line of main_text) and goes through the same pipeline
// (extract -> chunk -> embed -> store). A page already indexed from the older snapshot is replaced (content changed).
//
//   node scripts/ingest_crawl.js [--file ../../crawl/pages.jsonl] [--limit N]
import { readFileSync } from "node:fs";
import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { settings, getWebsite } from "../src/config.js";
import { KnowledgeStore } from "../src/store/sqlite.js";
import { processPage } from "../src/pipeline.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const arg = (k, d) => { const i = process.argv.indexOf(k); return i > 0 ? process.argv[i + 1] : d; };
const file = resolve(HERE, arg("--file", "../../crawl/pages.jsonl"));
const limit = Number(arg("--limit", "0")) || Infinity;
const SKIP = /\/(privacy-policy|terms|disclaimer)$/;
const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

const site = getWebsite("galaxy_toyota");
const store = new KnowledgeStore(settings.dbPath);
store.upsertWebsite(site);
const jobId = store.startJob(site.id, "crawl");
const stats = { indexed: 0, unchanged: 0, thin: 0, failed: 0, skipped: 0, chunks: 0 };
let n = 0;
for (const line of readFileSync(file, "utf8").split("\n")) {
  if (!line.trim() || n >= limit) continue;
  let p;
  try { p = JSON.parse(line); } catch { continue; }
  const url = p.final_url || p.url;
  const text = p.main_text || p.text || "";
  if (!url || String(p.status) !== "200" || String(p.soft_404) === "True" || SKIP.test(url.replace(/\/$/, "")) || text.length < 120) {
    stats.skipped++; continue;
  }
  n++;
  const body = text.split(/\n+/).map((l) => l.trim()).filter(Boolean).map((l) => `<p>${esc(l)}</p>`).join("\n");
  const html = `<!doctype html><html><head><title>${esc(p.title)}</title><meta name="description" content="${esc(p.meta_description)}"></head>` +
    `<body><main><h1>${esc(p.title)}</h1>\n${body}</main></body></html>`;
  try {
    const r = await processPage({ store, site, url, html, httpStatus: 200, jobId });
    stats[r.outcome] = (stats[r.outcome] ?? 0) + 1;
    stats.chunks += r.chunks || 0;
  } catch (err) {
    stats.failed++;
    console.error("failed", url, String(err.message).slice(0, 200));
  }
}
store.finishJob(jobId, stats.failed ? "partial" : "done", stats);
console.log(JSON.stringify({ db: settings.dbPath, ...stats, stats: store.stats(site.id) }));
