# KB retrieval benchmark: progress log

Owner: KB/retrieval agent (kb/ + ingestion). Bot request path (human_bot/) belongs to the other agent.

- 2026-12-04: surveyed kb/ (node, sqlite, Gemini 768-d + FTS5, live on 4160 with KB_LOCAL_MODEL=none, query_path gemini,
  91 pages / 370 chunks, no structured data and no call Q&A in the index). Copied multilingual-e5-small (q8 ONNX) to
  kb/data/models. Session restarted once; no partial harness existed, so the harness starts at kb/eval/.
- Harness written in kb/eval/: lib/corpus.mjs (crawl main pages with restored headings + boilerplate removal, brochures,
  structured data as text), lib/chunkers.mjs (fixed / section / sentence-window / parent-child / semantic),
  lib/embed.mjs (local ONNX + Gemini, sqlite cache), lib/search.mjs (BM25, dense, RRF/weighted, Hinglish/Devanagari/STT
  normalisation, synonyms, model filter), lib/labels.mjs (59 intent specs), build_evalset.mjs, run.mjs, report.mjs.
- Eval set: 455 queries (323 real call turns, 24 bench, 108 call-Q&A variants); 109 behaviour-only turns and 19 duplicates
  dropped, 4 unanswerable (waiting period, sunroof). Spot-checked 40.
- Fixed a production chunker bug (src/chunk/chunk.js): overlap 0 made `slice(-0)` copy the whole buffer into every
  following chunk (48k chunks instead of 1.3k). Production used overlap 240 so it was not hit live.
- Baseline (live 4160 index replicated offline on a VACUUM copy, same store/fuse code, cached Gemini query vectors):
  hybrid-gemini R@1 .697 R@3 .829 R@5 .851 MRR .767 nDCG@5 .635 AP@3 .811; lexical fallback R@5 .624; Gemini query
  embedding measured 0.5-8.9 s under the current CPU load (p50 2.6 s).
- CPU is at 100% (avatar renders); BelowNormal jobs get ~4% of a core, so the sweep runs slowly. Embeddings are cached
  write-through (kb/eval/cache/emb.sqlite) so a restart loses nothing.
- Production code prepared (not live yet): src/search/normalize.js, model filter + porter FTS + 32-term lexical query in
  src/store/sqlite.js, KB_QUERY_NORMALIZE / KB_MODEL_FILTER in config, KB_MODELS_DIR in embed/local.js,
  src/sources/galaxy_toyota.js (corpus), scripts/ingest_toyota.js, eval/http_eval.mjs, docs/KB_CHANGES.md draft.
- Unit tests (node --test): extract_chunk, dynamic_chunk and hybrid pass. curate and store_api fail, but that predates
  this work. Those tests use `websites.auto_car_repair`, which this Toyota build's config does not define, and the API
  test expects 400 where this build's auth returns 401. Neither touches the changed code.
- BM25 chunking sweep done (table in KB_EVAL.md). The dense hybrid chunking sweep (e5-small + BM25 RRF + normalisation)
  is running. First rows: fixed 300t/20% R@5 .802 Rbud .776; section-packed 400t R@5 .782 Rbud .747.
- Gemini passage vectors for packed-400 are cached (363 passages, 5 min at 20 per batch with 12 s pauses).
  Gemini embed stage on packed-400 is running.
- Dense chunking sweep, e5-small + BM25 RRF with normalisation:
  - fixed 300t/20%: R@1 .681, R@5 .802, Rbud .776
  - fixed 500t: R@5 .807
  - fixed 300t with a title header: R@5 .800
  - fixed 300t/0%: R@5 .798
  - section-packed 800t: R@5 .826, but its Rbud (.769) is lower than fixed 300's
  - section-packed 400t: R@5 .782
  - fixed 200t: R@5 .765
  - section-packed 200t: R@5 .749

  The fixed 300t/20% chunker stays.
- Embeddings on packed-400:
  - Gemini + BM25 + filter: R@1 .708, R@5 .842, nDCG .680. This is the best quality.
  - e5 + BM25 + filter: R@1 .646, R@5 .782.
  - e5 + Gemini + BM25: R@5 .804, worse than Gemini + BM25.
- The Gemini DAILY quota ran out during the eval. The live bot shares the key, so live 4160 now answers in lexical
  mode. Live 4160 scored over HTTP as served today: R@1 .519, R@5 .642 (397 of 455 lexical).
  This makes a no-network query path the priority.
- Ingest started into kb/data_next: fixed 300/20%, local e5 vectors, --no-gemini because the quota is gone.
