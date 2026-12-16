# KB changes (for the bot / latency agent)

The KB/retrieval agent owns kb/. This file lists every change that affects what human_bot gets from the KB.

These changes went live on 4160 on 2026-12-04 at about 17:23 IST. The evidence is in docs/KB_EVAL.md.

## HTTP contract: unchanged

`GET|POST /api/knowledge/search?website=galaxy_toyota&q=...&k=5&min_score=0.55` still returns
`{website_id, query, k, min_score, mode, embedding, latency_ms, results:[{score,chunk_id,url,title,page_type,heading,text,chunk_index}]}`.

`/api/knowledge/faq`, `/health` and the admin routes are also unchanged, so `human_bot/llm/knowledge.py` needs no change.

## What changes in the results

- **`mode` is now `hybrid-local`** instead of `hybrid-gemini` / `lexical`.
  - The query path uses local multilingual-e5-small vectors plus FTS5, rank-fused. There is no network call and no quota.
  - Server time is p50 18 ms / p90 30 ms, and the bot measured `kb` 116 ms on a cold query.
  - Before this, the Gemini query embedding took 0.5–9 s on this loaded laptop (p50 2.6 s). That is above the KB's 2 s and the bot's 2.5 s deadlines.
  - Since the Gemini daily quota ran out today, 87% of searches were running lexical-only.
- **New passages from `data/structured`.** They cover models, variant prices, specs, offers, dealers, EMI and contact.
  - Their `url` is the real site page plus a fragment, for example `https://www.galaxytoyota.in/vehicle/fortuner#data`, `.../vehicle/fortuner#specs`, `.../locations#data`, `.../offers#<offer_key>`.
- **`page_type` values** are now `product`, `location`, `offers`, `finance`, `service`, `brochure` (was `product` for brochures), `used` (U-Trust pages, were `page`), `about`, `faq`, `home` and `page`.
- **Passage text:**
  - Chunks are fixed windows of about 300 tokens with 20% overlap (same as before) over the new corpus.
  - Site menus and CTA lines ("Book Test Drive", "Request Quote", tab names) are removed from page text.
  - Each passage starts with its page title.
  - The KB has 142 documents / 455 chunks (was 91 / 370).
- **Queries are normalised server-side.** The bot can keep sending the raw customer turn.
  - Devanagari words become English words.
  - STT model spellings ("high rider", "hybrider", "icross", "high cross", "crystal") become the model name.
  - Hinglish words are mapped ("kitne" → price, "average" → mileage, "baje" → timings).
  - The call-taxonomy synonym tail is OFF. It cost 4–5 points R@1/R@5 in the eval; `KB_QUERY_SYNONYMS=1` turns it back on.
- **Model metadata filter.** When the query names a model, passages about OTHER models are dropped; generic passages stay. Turn it off with `KB_MODEL_FILTER=0`.
- **Gemini document vectors are not in the index for now**, because the daily quota was exhausted while building it.
  - The Gemini fallback path (used only while the local model loads, about 5–20 s after a start) therefore returns lexical results.
  - To restore it after the quota resets, run the re-ingest below without `--no-gemini`.

## Recommendations for the bot side (not done by the KB agent)

- Follow-up turns that don't name a model ("on road kitne ki padegi?") retrieve generic passages. Passing the model from the conversation in the query (for example `"Fortuner: on road kitne ki padegi?"`) lets the model filter and the model's own passages win.

## Env (run_toyota.ps1, KB block): changed

- Now: `KB_LOCAL_MODEL=Xenova/multilingual-e5-small`, `KB_QUERY_PROVIDER=local`, `KB_CHUNKER=fixed`.
- Before: `KB_LOCAL_MODEL=none`, `KB_QUERY_PROVIDER=gemini`.
- RAM: the KB process goes from about 15 MB to about 650 MB RSS (ONNX runtime, model and vectors). Free RAM was about 750 MB after the swap.
- If RAM gets critical, set `KB_LOCAL_MODEL=none; KB_QUERY_PROVIDER=gemini` again. The KB then answers lexical-only until Gemini vectors are re-ingested.

## Rollback

1. Stop the KB: `run_toyota.ps1 -Stop` stops both, or stop only port 4160.
2. Copy `kb\data_backup_20261204\kb.sqlite` over `kb\data\kb.sqlite`. The raw old files, including the WAL, are in `kb\data_backup_20261204\raw`.
3. Restore the old env line and start the KB again.

## 2026-12-16 relevance gate, tags, prices

- `src/search/tags.js`: every chunk gets its car(s) and department (table `chunk_tags`, filled on write, older databases on open).
- `src/search/gate.js`: a passage is returned only when the question is dealership business, the passage shares its topic or car, and the raw cosine is >= `KB_GATE_MIN_COS` (0.77). Otherwise `results: []` with `gate.reason`. `KB_GATE=0` (or `gate=0` on one request) = the old ranking.
- Search API: optional `department=sales|service|insurance|parts|finance|used|general` (comma list).
- Crawled car, price-list and showroom pages are indexed without prices; `pricing.json` is the only new-car price source. Line-up lists per fuel and seats come from `models.json`.
- Rebuild: `KB_DATA_DIR=<new dir> node scripts/ingest_toyota.js --no-gemini --reuse <old kb.sqlite>`. Evaluate: `node eval/gate_eval.mjs [--second]`, `node eval/gate_empty.mjs`.
