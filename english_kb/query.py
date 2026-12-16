"""Search the knowledge base from the command line.

    python query.py "antonym of perilous"
    python query.py "difference between farther and further" --store pgvector
    python query.py "idioms in stories bone of contention" --book vol2 -k 3
    python query.py "synonyms" --min-r 5            # Blackbook words asked >= 5 times in SSC
    python query.py "one word substitution" --kind question   # practice MCQs with answers
    python query.py                                  # interactive prompt
"""
import argparse
import sys

from kb import BookRetriever


def show(docs):
    for n, d in enumerate(docs, 1):
        m = d.metadata
        page = m["printed_page"] or f"pdf {m['pdf_page']}"
        extra = []
        if m.get("headword"):
            extra.append(f"word: {m['headword']}")
        if m.get("r_ssc"):
            extra.append(f"#R {m['r_ssc']}" + (f" ({m['r_other']})" if m.get("r_other") else ""))
        print(f"\n#{n}  {m['book_title']}  |  {m['section']}  |  page {page}"
              + (f"  |  {', '.join(extra)}" if extra else ""))
        body = d.page_content.split("\n", 1)[-1]
        print("    " + body[:700].replace("\n", "\n    "))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="*")
    ap.add_argument("--store", choices=["chroma", "pgvector"], default="chroma")
    ap.add_argument("--book", choices=["blackbook", "plinth", "vol2"])
    ap.add_argument("--min-r", type=int, default=0, help="only Blackbook entries with #R >= N")
    ap.add_argument("--kind", choices=["entry", "question", "page"])
    ap.add_argument("-k", type=int, default=5)
    a = ap.parse_args()

    r = BookRetriever(store=a.store, k=a.k)

    def ask(q):
        show(r.search(q, book=a.book, min_r=a.min_r, kind=a.kind))

    if a.question:
        ask(" ".join(a.question))
        return
    while True:
        try:
            q = input("\nquestion> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if q:
            ask(q)


if __name__ == "__main__":
    main()
