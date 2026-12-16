"""Step 2: chunk data/pages.jsonl, embed once, and load Chroma and/or pgvector.

    python build_kb.py                    # both stores
    python build_kb.py --store chroma     # only Chroma
    python build_kb.py --store pgvector   # only pgvector (PG_URL or local embedded Postgres)
    python build_kb.py --reset            # drop the collection(s) first

Blackbook word lists are chunked one entry per chunk (blackbook_entries.py) with headword,
#R counts and, for practice questions, the answer in metadata; everything else is split
into ~1000-character chunks per page.

Chunk ids are stable, so re-running updates in place (use --reset after re-extracting).
Embeddings are computed once and cached in data/embeddings_<model>.npy, so loading the
second store (or rebuilding after a store reset) costs no extra embedding time.
"""
import argparse
import hashlib
import json
import re
import time

import numpy as np
from langchain_text_splitters import RecursiveCharacterTextSplitter

from blackbook_entries import split_entries
from kb_common import (CHUNKS, COLLECTION, DATA, EMBED_MODEL, PAGES, chroma_store, embeddings,
                       pg_store, pg_url)

CHUNK_SIZE = 1000   # characters; ~250 English tokens, well under the 512-token model limit
CHUNK_OVERLAP = 150


def make_chunks():
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP,
        separators=["\n\n", "\n", "। ", ". ", " ", ""],
    )
    out, seen = [], set()
    pages = [json.loads(line) for line in PAGES.open(encoding="utf-8")]

    def header(p):
        page_label = p["printed_page"] if p["printed_page"] else f"pdf {p['pdf_page']}"
        # Part of the chunk text, so vector and keyword search both see the book and the
        # chapter ("idioms", "antonyms", ...).
        return f"[{p['book_title']} | {p['section']} | page {page_label}]"

    def add(cid_key, p, text, i, **extra):
        norm = re.sub(r"\s+", " ", text.lower())
        if len(norm) < 15 or norm in seen:  # drop fragments and repeated boilerplate
            return
        seen.add(norm)
        out.append({
            "id": hashlib.sha1(cid_key.encode()).hexdigest()[:20],
            "text": f"{header(p)}\n{text}",
            "metadata": {
                "book": p["book"], "book_title": p["book_title"],
                "section": p["section"], "pdf_page": p["pdf_page"],
                "printed_page": p["printed_page"] or 0, "source": p["source"], "chunk": i,
                # Defaults so every chunk has the same fields (Chroma rejects None).
                "kind": "page", "headword": "", "r_ssc": 0, "r_other": 0, "answer": "",
                **extra,
            },
        })

    # Blackbook word lists and practice sets: one chunk per entry / question.
    entries, handled = split_entries([p for p in pages if p["book"] == "blackbook"])
    for n, e in enumerate(entries):
        pieces = splitter.split_text(e["text"]) if len(e["text"]) > CHUNK_SIZE else [e["text"]]
        for j, piece in enumerate(pieces):
            add(f"blackbook:entry:{n}:{j}", e["page"], piece.strip(), j, kind=e["kind"],
                headword=e["headword"], r_ssc=e["r_ssc"], r_other=e["r_other"],
                answer=e.get("answer", ""))

    # Everything else (grammar chapters, OCR'd Vol 2, intros): fixed-size chunks per page.
    for p in pages:
        if p["book"] == "blackbook" and p["pdf_page"] in handled:
            continue
        for i, piece in enumerate(splitter.split_text(p["text"])):
            piece = piece.strip()
            if len(piece) >= 30:
                add(f"{p['book']}:{p['pdf_page']}:{i}", p, piece, i)
    with CHUNKS.open("w", encoding="utf-8") as fh:
        for c in out:
            fh.write(json.dumps(c, ensure_ascii=False) + "\n")
    return out


def embed_all(chunks):
    """Embed every chunk once; reuse the cache while the chunk texts are unchanged."""
    tag = re.sub(r"[^A-Za-z0-9]+", "_", EMBED_MODEL)
    vec_file, key_file = DATA / f"embeddings_{tag}.npy", DATA / f"embeddings_{tag}.key"
    key = hashlib.sha1("\n".join(c["id"] + c["text"] for c in chunks).encode()).hexdigest()
    if vec_file.exists() and key_file.exists() and key_file.read_text() == key:
        print(f"using cached embeddings {vec_file.name}")
        return np.load(vec_file)
    print(f"embedding {len(chunks)} chunks with {EMBED_MODEL} (CPU, takes a while)...", flush=True)
    t = time.time()
    emb = embeddings()
    vecs, B = [], 256
    for s in range(0, len(chunks), B):
        vecs.extend(emb.embed_documents([c["text"] for c in chunks[s:s + B]]))
        print(f"  {min(s + B, len(chunks))}/{len(chunks)}  ({time.time() - t:.0f}s)", flush=True)
    arr = np.asarray(vecs, dtype=np.float32)
    np.save(vec_file, arr)
    key_file.write_text(key)
    return arr


def load_chroma(chunks, vecs, reset):
    store = chroma_store()
    if reset:
        store.delete_collection()
        store = chroma_store()
    col = store._collection  # write precomputed vectors directly
    B = 2000
    for s in range(0, len(chunks), B):
        part = chunks[s:s + B]
        col.upsert(ids=[c["id"] for c in part], documents=[c["text"] for c in part],
                   metadatas=[c["metadata"] for c in part], embeddings=vecs[s:s + B].tolist())
    print(f"chroma: {col.count()} chunks in collection '{COLLECTION}'")


def load_pgvector(chunks, vecs, reset):
    store = pg_store()
    if reset:
        store.delete_collection()
        store = pg_store()
    B = 500
    for s in range(0, len(chunks), B):
        part = chunks[s:s + B]
        store.add_embeddings(texts=[c["text"] for c in part],
                             embeddings=vecs[s:s + B].tolist(),
                             metadatas=[c["metadata"] for c in part],
                             ids=[c["id"] for c in part])
    # HNSW index for fast approximate cosine search, plus a GIN index for metadata filters.
    import sqlalchemy as sa

    eng = sa.create_engine(pg_url())
    with eng.begin() as con:
        con.execute(sa.text(
            "CREATE INDEX IF NOT EXISTS ix_kb_embedding_hnsw ON langchain_pg_embedding "
            "USING hnsw (embedding vector_cosine_ops)"))
        con.execute(sa.text(
            "CREATE INDEX IF NOT EXISTS ix_kb_cmetadata_gin ON langchain_pg_embedding "
            "USING gin (cmetadata jsonb_path_ops)"))
        n = con.execute(sa.text(
            "SELECT count(*) FROM langchain_pg_embedding e JOIN langchain_pg_collection c "
            "ON e.collection_id = c.uuid WHERE c.name = :n"), {"n": COLLECTION}).scalar()
    print(f"pgvector: {n} chunks in collection '{COLLECTION}'")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", choices=["chroma", "pgvector", "both"], default="both")
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args()

    chunks = make_chunks()
    by_book = {}
    for c in chunks:
        by_book[c["metadata"]["book"]] = by_book.get(c["metadata"]["book"], 0) + 1
    print(f"{len(chunks)} chunks {by_book} -> {CHUNKS}")
    vecs = embed_all(chunks)
    if a.store in ("chroma", "both"):
        load_chroma(chunks, vecs, a.reset)
    if a.store in ("pgvector", "both"):
        load_pgvector(chunks, vecs, a.reset)


if __name__ == "__main__":
    main()
