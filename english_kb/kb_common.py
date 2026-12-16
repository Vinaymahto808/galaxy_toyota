"""Shared config for the English-books knowledge base: embeddings, vector stores, chunks."""
import json
import os
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
PAGES = DATA / "pages.jsonl"
CHUNKS = DATA / "chunks.jsonl"  # every chunk, also used for the BM25 keyword index
CHROMA_DIR = DATA / "chroma"
PG_DATA_DIR = DATA / "pgdata"  # local embedded Postgres (pgserver) when PG_URL is not set

COLLECTION = "english_books"
# Multilingual (English + Hindi) and small enough for CPU. Override with KB_EMBED_MODEL,
# e.g. BAAI/bge-m3 for higher quality (slower, 1024 dims, no query/passage prefixes).
EMBED_MODEL = os.environ.get("KB_EMBED_MODEL", "intfloat/multilingual-e5-base")


@lru_cache(maxsize=1)
def embeddings():
    from langchain_huggingface import HuggingFaceEmbeddings

    e5 = "e5" in EMBED_MODEL.lower()  # e5 models expect "query: " / "passage: " prefixes
    doc_kw = {"normalize_embeddings": True, "batch_size": 32}
    query_kw = {"normalize_embeddings": True}
    if e5:
        doc_kw["prompt"] = "passage: "
        query_kw["prompt"] = "query: "
    return HuggingFaceEmbeddings(model_name=EMBED_MODEL, encode_kwargs=doc_kw,
                                 query_encode_kwargs=query_kw)


def embedding_dim() -> int:
    return len(embeddings().embed_query("dimension probe"))


def chroma_store():
    from langchain_chroma import Chroma

    return Chroma(collection_name=COLLECTION, embedding_function=embeddings(),
                  persist_directory=str(CHROMA_DIR),
                  collection_metadata={"hnsw:space": "cosine"})


def pg_url() -> str:
    """SQLAlchemy URL for Postgres+pgvector. Uses PG_URL if set (any server with the
    vector extension, e.g. postgresql+psycopg://user:pass@host:5432/db), otherwise starts
    a local embedded Postgres in data/pgdata via pgserver."""
    url = os.environ.get("PG_URL")
    if url:
        return url
    import pgserver

    srv = pgserver.get_server(str(PG_DATA_DIR), cleanup_mode=None)
    srv.psql("CREATE EXTENSION IF NOT EXISTS vector;")
    return srv.get_uri().replace("postgresql://", "postgresql+psycopg://", 1)


def pg_store():
    from langchain_postgres import PGVector

    return PGVector(embeddings=embeddings(), collection_name=COLLECTION, connection=pg_url(),
                    embedding_length=embedding_dim(), use_jsonb=True)


def get_store(name: str):
    if name == "chroma":
        return chroma_store()
    if name == "pgvector":
        return pg_store()
    raise ValueError(f"unknown store {name!r} (use chroma or pgvector)")


def load_chunks():
    from langchain_core.documents import Document

    docs = []
    with CHUNKS.open(encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            docs.append(Document(id=r["id"], page_content=r["text"], metadata=r["metadata"]))
    return docs
