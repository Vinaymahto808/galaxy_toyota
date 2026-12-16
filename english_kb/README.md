# English Books Knowledge Base (LangChain + Chroma + pgvector)

A searchable knowledge base over three SSC-exam English books in `C:\Users\Galaxy\Desktop\acr\script`.

| Key | Book | PDF | What's inside |
|---|---|---|---|
| `blackbook` | Blackbook of English Vocabulary (Nikhil Gupta, May 2024) | 126 pages, digital | One-word substitutions, idioms/phrases, synonyms & antonyms (with Hindi meaning and #R = times asked in SSC), homonyms, spellings, phrasal verbs, fixed prepositions, The Hindu vocab, foreign words, root words, plus PYQ practice sets |
| `plinth` | English for General Competitions: from Plinth to Paramount Vol 1 (Neetu Singh) | 424 pages, digital (Hindi in legacy Chanakya font) | Grammar chapters (verb, tense, passive voice, narration, question tags, subject-verb agreement, conditionals, noun, pronoun, adjective, conjunction, article, preposition, adverb), then vocabulary, synonyms, antonyms, OWS, idioms, each with solved exam questions |
| `vol2` | English for General Competition Vol 2 (Neetu Singh) | 534 pages, **scanned** | Idioms in stories, theme-based idioms and vocab, root words, foreign words, sentence improvement, cloze tests, spellings, sentence arrangement, comprehension, practice sets, verb as noun, infinitive, participle, inversion, parallelism, superfluous expressions, phrasal verbs, fill in the blanks, preposition, model SSC Tier I/II papers, essays, letters, articles |

## Pipeline

```
PDFs ──► extract.py ──► data/pages.jsonl ──► build_kb.py ──► data/chunks.jsonl
          │                                     │              (BM25 keyword index)
          ├─ blackbook: text layer + OCR of      ├─ embed once (multilingual-e5-base, cached .npy)
          │  broken-font Hindi spans            ├─► Chroma   (data/chroma)
          ├─ plinth: text layer + Chanakya/     └─► pgvector (PG_URL, or embedded Postgres in data/pgdata)
          │  Kruti Dev → Unicode Hindi                         HNSW + JSONB GIN indexes
          └─ vol2: Tesseract OCR (eng+hin)
                                           query.py / kb.BookRetriever:
                                           vector search + BM25 → Reciprocal Rank Fusion
```

Why these choices:

- **Layout-aware extraction** (`layout.py`): table rows (SN | phrase | word | Hindi | #R) stay on one line, and 2–3 column pages (synonym lists, MCQ sets) are read column by column, so a question stays with its options.
- **Hindi fixed, not dropped**: Plinth's Hindi uses the legacy Chanakya font (text reads `dqN vFkZ esa`); `krutidev.py` converts it to Unicode (`कुछ अर्थ में`). Blackbook has Hindi spans with a broken font map; those spans alone are OCR'd.
- **Blackbook is chunked one entry per chunk** (`blackbook_entries.py`): each word / idiom / OWS row is its own chunk with `headword`, `r_ssc` (#R, times asked in SSC) and `r_other` in metadata; each practice-set MCQ is its own chunk with its answer from the answer key appended (where the key is in the PDF). Grammar chapters and Vol 2 use ~1000-character chunks with 150 overlap.
- **Every chunk carries book, chapter and page** both as metadata (for filtering) and in its text (so "idioms" or "antonyms" questions match the right chapter).
- **Hybrid search**: BM25 catches exact words ("antonym of perilous"); vectors catch meaning ("when do we use further instead of farther"). Results are merged with Reciprocal Rank Fusion.
- **Embed once, load anywhere**: vectors are cached on disk, so loading Chroma and pgvector costs one embedding pass.
- **Stable ids**: re-running upserts in place instead of duplicating.

## Setup (already done on this machine)

```
pip install langchain langchain-community langchain-text-splitters langchain-chroma chromadb \
            langchain-postgres "psycopg[binary]" pgserver langchain-huggingface \
            sentence-transformers rank_bm25 pymupdf
winget install UB-Mannheim.TesseractOCR      # OCR engine; eng+hin data is in ./tessdata
```

## Build

```
python ocr_scanned.py "<books>\neetu-singh-english-vol.-2-090c5115.pdf" data/ocr_vol2 --psm 4
python ocr_scanned.py "<books>\neetu-singh-english-vol.-2-090c5115.pdf" data/ocr_vol2_psm3 --psm 3 --skip 1-72,308-326
python extract.py                 # -> data/pages.jsonl
python build_kb.py --reset        # -> Chroma + pgvector  (--store chroma | pgvector)
```

OCR is resumable (finished pages are skipped). Embedding the whole corpus on CPU takes a few minutes.

## Query

```
python query.py "antonym of perilous"
python query.py "difference between farther and further" --store pgvector
python query.py "idioms meaning quarrel" --book vol2 -k 3
python query.py "synonyms" --min-r 5                 # only words asked 5+ times in SSC
python query.py "one word substitution" --kind question   # practice MCQs with answers
python query.py            # interactive
```

In code (any LangChain chain or agent):

```python
from kb import BookRetriever
retriever = BookRetriever(store="chroma", k=6)        # or store="pgvector"
docs = retriever.invoke("one word for a person who renounces his religion")
docs = retriever.invoke("cloze test practice", book="vol2")
docs = retriever.invoke("antonyms", book="blackbook", min_r=5)
docs = retriever.invoke("idioms", kind="question")   # MCQs, answer in metadata["answer"]
```

### pgvector on a real server

By default `build_kb.py` starts an embedded Postgres 16 + pgvector in `data/pgdata` (no install needed). To use your own server (Docker `pgvector/pgvector:pg16`, Supabase, Neon, RDS…):

```
set PG_URL=postgresql+psycopg://user:password@host:5432/dbname
python build_kb.py --store pgvector --reset
```

### Changing the embedding model

`set KB_EMBED_MODEL=BAAI/bge-m3` then `python build_kb.py --reset` – better Hindi/English quality, about 4× slower on CPU.

## Known limits

- Vol 2 is a low-resolution scan (~95 dpi), so its OCR has errors, more in Hindi than English. English words and idioms are mostly right; treat Vol 2 Hindi meanings as approximate.
- Blackbook practice questions carry their answer when the key is in this PDF (221 of 337). This Blackbook PDF is a 126-page cut of the printed book (its index runs to page 614), so some lists and keys are partial.
- In Plinth and Vol 2, answer keys sit on separate pages from the questions, so a question chunk may not include its answer.
