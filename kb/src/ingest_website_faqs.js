import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { ROOT_DIR, settings, websites } from "./config.js";

import { KnowledgeStore } from "./store/sqlite.js";

const dataPath = resolve(ROOT_DIR, "../data/structured/website_faqs.json");
const data = JSON.parse(readFileSync(dataPath, "utf8"));
const site = websites.galaxy_toyota;
const store = new KnowledgeStore(settings.dbPath);
const prefix = "https://www.galaxytoyota.in/__knowledge_faq/";
try {
  const items = data.items;
  store.upsertWebsite(site);
  store.assertModelCompatible(site.id, settings.embedding.model, settings.embedding.dim);
  const keep = new Set();
  const zero = new Float32Array(settings.embedding.dim);
  const now = new Date().toISOString();
  for (let i = 0; i < items.length; i++) {
    const it = items[i];
    const key = createHash("sha256").update(`${it.category}\n${it.question}\n${it.answer}`).digest("hex").slice(0, 24);
    const url = `${prefix}${it.category}/${key}`;
    keep.add(url);
    const sources = it.source_urls ?? [it.source_url];
    const text = `${it.answer}\n\nCategory: ${it.category}\nSource: ${sources.join(" | ")}`;
    const hash = createHash("sha256").update(`${it.question}\n${text}`).digest("hex");
    const existing = store.getPage(site.id, url);
    if (existing?.content_hash === hash && existing.status === "active" && existing.page_type === "website_qa") continue;
    const chunk = { index: 0, heading: it.question, text, hash, vec: zero };
    store.replacePage({
      websiteId: site.id,
      page: { url, canonical: sources[0], title: it.question, description: `Galaxy Toyota ${it.category} FAQ from ${it.source_title}`, pageType: "website_qa", lang: "en", contentHash: hash },
      chunks: [chunk], model: settings.embedding.model, dim: settings.embedding.dim,
      httpStatus: 200, jobId: null,
    });
  }
  const stale = store.db.prepare("SELECT id,url FROM pages WHERE website_id=? AND page_type='website_qa' AND url LIKE ?").all(site.id, `${prefix}%`).filter((p) => !keep.has(p.url));
  if (stale.length) {
    store.db.exec("BEGIN");
    try { const del = store.db.prepare("DELETE FROM pages WHERE id=?"); for (const p of stale) del.run(p.id); store.db.exec("COMMIT"); }
    catch (err) { store.db.exec("ROLLBACK"); throw err; }
    store.bump(site.id);
  }
  store.checkpoint();
  const grouped = store.db.prepare("SELECT substr(url, instr(url, '__knowledge_faq/') + 16, instr(substr(url, instr(url, '__knowledge_faq/') + 16), '/') - 1) category, COUNT(*) pages FROM pages WHERE website_id=? AND page_type='website_qa' AND url LIKE ? GROUP BY category").all(site.id, `${prefix}%`);
  console.log(JSON.stringify({ ingested: items.length, removedStale: stale.length, categories: data.counts, qaPages: grouped, stats: store.stats(site.id) }, null, 2));
} finally { store.close(); }





