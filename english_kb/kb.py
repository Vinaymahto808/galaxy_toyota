"""Step 3: hybrid retriever over the books (vector search + BM25 keyword search, fused).

Vocabulary questions often hinge on one exact word ("antonym of Perilous", "meaning of
'bone of contention'"), which keyword search finds reliably; conceptual questions
("when to use farther vs further") need semantic search. Both are run and merged with
Reciprocal Rank Fusion. A Blackbook entry whose headword appears in the question is
put first.

    from kb import BookRetriever
    r = BookRetriever(store="chroma")                  # or "pgvector"
    r.invoke("synonym of perilous")
    r.invoke("idioms about quarrel", book="vol2")      # one book
    r.invoke("antonyms", min_r=5)                      # Blackbook words asked >= 5 times in SSC
    r.invoke("one word substitution", kind="question") # practice MCQs (with answers)

It is a LangChain BaseRetriever, so it plugs into any chain / agent as a retriever.
"""
import re
from typing import Any, Optional

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import ConfigDict, PrivateAttr
from rank_bm25 import BM25Okapi

from kb_common import get_store, load_chunks

_TOKEN = re.compile(r"[\wऀ-ॿ]+", re.UNICODE)
_STOP = set("a an the of to in on for and or is are be what which who how meaning give "
            "me tell explain with from by as at that this word words synonym synonyms antonym "
            "antonyms opposite similar idiom idioms phrase one substitution".split())


def _tok(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


def _matches(meta: dict, book, min_r, kind) -> bool:
    return ((not book or meta.get("book") == book)
            and (not min_r or meta.get("r_ssc", 0) >= min_r)
            and (not kind or meta.get("kind") == kind))


def _store_filter(book, min_r, kind) -> Optional[dict]:
    """Same filter in the Chroma / PGVector filter syntax (both accept this form)."""
    conds = []
    if book:
        conds.append({"book": {"$eq": book}})
    if min_r:
        conds.append({"r_ssc": {"$gte": min_r}})
    if kind:
        conds.append({"kind": {"$eq": kind}})
    if not conds:
        return None
    return conds[0] if len(conds) == 1 else {"$and": conds}


class BookRetriever(BaseRetriever):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    store: str = "chroma"
    k: int = 6                # results returned
    fetch_k: int = 25         # candidates taken from each search before fusion
    rrf_k: int = 60           # standard RRF constant
    keyword_weight: float = 1.0
    vector_weight: float = 1.0

    _vs: Any = PrivateAttr()
    _docs: list = PrivateAttr()
    _bm25: Any = PrivateAttr()
    _by_headword: dict = PrivateAttr()

    def __init__(self, **kw):
        super().__init__(**kw)
        self._vs = get_store(self.store)
        self._docs = load_chunks()
        self._bm25 = BM25Okapi([_tok(d.page_content) for d in self._docs])
        self._by_headword = {}
        for d in self._docs:
            hw = d.metadata.get("headword", "").lower().strip()
            if hw:
                self._by_headword.setdefault(hw, []).append(d)

    def _exact(self, query: str, flt) -> list[Document]:
        q = " " + " ".join(_TOKEN.findall(query.lower())) + " "
        hits = [d for hw, docs in self._by_headword.items() if f" {hw} " in q for d in docs]
        hits = [d for d in hits if _matches(d.metadata, *flt)]
        # longer headwords first ("bone of contention" before "bone")
        return sorted(hits, key=lambda d: -len(d.metadata["headword"]))

    def _keyword(self, query: str, flt) -> list[Document]:
        scores = self._bm25.get_scores(_tok(query))
        order = sorted(range(len(scores)), key=lambda i: -scores[i])
        out = []
        for i in order:
            if scores[i] <= 0:
                break
            if _matches(self._docs[i].metadata, *flt):
                out.append(self._docs[i])
                if len(out) >= self.fetch_k:
                    break
        return out

    def _vector(self, query: str, flt) -> list[Document]:
        return self._vs.similarity_search(query, k=self.fetch_k, filter=_store_filter(*flt))

    def search(self, query: str, book: Optional[str] = None, min_r: int = 0,
               kind: Optional[str] = None) -> list[Document]:
        flt = (book, min_r, kind)
        fused: dict[str, float] = {}
        keep: dict[str, Document] = {}
        for weight, docs in ((3.0, self._exact(query, flt)),
                             (self.vector_weight, self._vector(query, flt)),
                             (self.keyword_weight, self._keyword(query, flt))):
            for rank, d in enumerate(docs):
                key = d.id or d.page_content[:200]
                fused[key] = fused.get(key, 0.0) + weight / (self.rrf_k + rank + 1)
                keep.setdefault(key, d)
        best = sorted(fused, key=lambda k: -fused[k])[: self.k]
        out = []
        for key in best:
            d = keep[key]
            out.append(Document(id=d.id, page_content=d.page_content,
                                metadata={**d.metadata, "score": round(fused[key], 5)}))
        return out

    def _get_relevant_documents(self, query: str, *,
                                run_manager: CallbackManagerForRetrieverRun) -> list[Document]:
        return self.search(query)

    def invoke(self, input: str, config=None, *, book: Optional[str] = None, min_r: int = 0,
               kind: Optional[str] = None, **kw):
        if book or min_r or kind:
            return self.search(input, book=book, min_r=min_r, kind=kind)
        return super().invoke(input, config, **kw)
