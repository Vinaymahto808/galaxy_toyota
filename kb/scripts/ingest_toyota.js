// Build the Galaxy Toyota knowledge base from every source, with the chunking the retrieval eval chose (docs/KB_EVAL.md):
//   crawl/pages.jsonl (main pages, headings restored, boilerplate dropped) + crawl/pdfs brochures + data/structured
//   (models/prices/variants/specs/offers/dealers/EMI/contact as text) -> fixed 300-token chunks, 20% overlap (the eval's
//   winner; --chunker section keeps restored headings as hard boundaries instead) -> Gemini document vectors
//   (fallback path) + local multilingual-e5-small vectors (the default hybrid-local query path) -> the store.
// The website's pages are replaced wholesale (wipe + insert in one run), so run it against a NEW data dir and swap the
// directory in once verified:
//   KB_DATA_DIR=D:\galaxy_toyota_bot\kb\data_next node scripts/ingest_toyota.js [--chunker fixed|section] [--tokens 300] [--overlap 0.2] [--no-gemini]
import { settings, getWebsite } from "../src/config.js";
import { KnowledgeStore } from "../src/store/sqlite.js";
import { chunkMarkdown } from "../src/chunk/chunk.js";
import { sha256 } from "../src/extract/extract.js";
import { embedTexts, embeddingInfo } from "../src/embed/gemini.js";
import { LOCAL_DIM, LOCAL_MODEL, embedTextsLocal, loadLocal } from "../src/embed/local.js";
import { buildCorpus } from "../src/sources/galaxy_toyota.js";

const arg = (k, d) => { const i = process.argv.indexOf(k); return i > 0 ? process.argv[i + 1] : d; };
const CHUNKER = arg("--chunker", process.env.KB_TOYOTA_CHUNKER || "fixed");
const TOKENS = Number(arg("--tokens", process.env.KB_TOYOTA_CHUNK_TOKENS || (CHUNKER === "fixed" ? "300" : "400")));
const OVERLAP = Number(arg("--overlap", process.env.KB_TOYOTA_CHUNK_OVERLAP || (CHUNKER === "fixed" ? "0.2" : "0")));
const NO_GEMINI = process.argv.includes("--no-gemini");
const SIZE = TOKENS * 4;   // ~4 characters per token of English

const site = getWebsite("galaxy_toyota");
const store = new KnowledgeStore(settings.dbPath);
store.upsertWebsite(site);
const t0 = Date.now();
const docs = buildCorpus();

// chunk every document. fixed: the heading-less text in fixed windows (what scored best, docs/KB_EVAL.md);
// section: restored headings are hard boundaries and the heading path leads every chunk
const pages = docs.map((d) => {
  const chunks = d.single ? [{ index: 0, heading: d.title, text: d.single, hash: sha256(d.title + d.single) }] : chunkMarkdown(CHUNKER === "fixed" ? d.plain : d.markdown, { size: SIZE, overlap: Math.round(SIZE * OVERLAP), title: d.title })
    .map((c, i) => ({ index: i, heading: c.heading, text: c.text, hash: c.hash }));
  return { doc: d, chunks };
}).filter((p) => p.chunks.length);
const all = pages.flatMap((p) => p.chunks.map((c) => ({ text: c.text, title: p.doc.title })));
console.error(`[ingest] ${docs.length} docs -> ${all.length} chunks (${CHUNKER} ${TOKENS} tokens, overlap ${OVERLAP})`);

// local vectors first (no quota), then Gemini; a Gemini failure leaves the local vector in both tables (pipeline.js does
// the same), so search still works and the next run re-embeds with Gemini
if (!LOCAL_MODEL || !(await loadLocal())) throw new Error("local embedding model unavailable: set KB_LOCAL_MODEL");
// --reuse <kb.sqlite>: take the local vector of a chunk whose title and text did not change from that database
const REUSE = arg("--reuse", "");
const have = new Map();
if (REUSE) {
  const { DatabaseSync } = await import("node:sqlite");
  const old = new DatabaseSync(REUSE, { readOnly: true });
  for (const r of old.prepare("SELECT p.title, c.text, v.embedding e FROM chunk_vectors v JOIN chunks c ON c.id=v.chunk_id JOIN pages p ON p.id=c.page_id WHERE v.model=?").all(LOCAL_MODEL)) {
    const b = Uint8Array.from(r.e); have.set(r.title + "\u0000" + r.text, new Float32Array(b.buffer));
  }
  old.close();
}
const fresh = all.filter((c) => !have.has(c.title + "\u0000" + c.text));
console.error(`[ingest] ${all.length - fresh.length} vectors reused, ${fresh.length} to embed`);
for (let i = 0; i < fresh.length; i += 16) (await embedTextsLocal(fresh.slice(i, i + 16))).forEach((v, j) => have.set(fresh[i + j].title + "\u0000" + fresh[i + j].text, v));
const localVecs = all.map((c) => have.get(c.title + "\u0000" + c.text));
console.error(`[ingest] local vectors ${localVecs.length} in ${Date.now() - t0} ms`);
let gem = null;
const { model: gModel, dim: gDim } = embeddingInfo();
if (!NO_GEMINI) {
  try { gem = await embedTexts(all); console.error(`[ingest] gemini vectors ${gem.length}`); }
  catch (err) { console.error(`[ingest] gemini unavailable (${String(err.message).slice(0, 160)}): local vectors only`); }
}

store.wipeWebsite(site.id);
const jobId = store.startJob(site.id, "reindex");
let n = 0;
for (const { doc, chunks } of pages) {
  const local = localVecs.slice(n, n + chunks.length);
  const vecs = gem ? gem.slice(n, n + chunks.length) : local;
  n += chunks.length;
  store.replacePage({
    websiteId: site.id,
    page: { url: doc.id, canonical: doc.url, title: doc.title, description: "", pageType: doc.page_type, lang: "en",
      contentHash: sha256(doc.markdown + `|toyota-${CHUNKER}-${TOKENS}-${OVERLAP}`) },
    chunks: chunks.map((c, j) => ({ ...c, vec: vecs[j] })),
    model: gem ? gModel : LOCAL_MODEL, dim: gem ? gDim : LOCAL_DIM, jobId, httpStatus: 200,
    localModel: LOCAL_MODEL, localVecs: local,
  });
}
const stats = { docs: pages.length, chunks: all.length, gemini: Boolean(gem), chunker: CHUNKER, tokens: TOKENS, overlap: OVERLAP, ms: Date.now() - t0 };
store.finishJob(jobId, "done", stats);
store.checkpoint();
console.log(JSON.stringify({ db: settings.dbPath, ...stats, stats: store.stats(site.id), local: store.localCoverage(site.id, LOCAL_MODEL) }));
store.close();
