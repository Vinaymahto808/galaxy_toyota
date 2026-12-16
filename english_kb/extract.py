"""Step 1: turn the three books into clean per-page records -> data/pages.jsonl

Each book needs different handling:
  * Blackbook of English Vocabulary (Nikhil Gupta) - digital PDF. English text is fine,
    but some Hindi set in Mukta has a broken ToUnicode map (comes out as "संҳदͩ"). Those
    spans are re-read by OCR-ing just the span's box.
  * English from Plinth to Paramount (Neetu Singh) - digital PDF; Hindi is in the legacy
    Walkman-Chanakya font (Kruti Dev layout) and is converted to Unicode.
  * English for General Competition Vol 2 (Neetu Singh) - scanned images, no text
    layer. Text comes from ocr_scanned.py output (data/ocr_vol2/page_NNNN.txt).

    python extract.py            # writes data/pages.jsonl
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pymupdf

from krutidev import is_legacy_font, kruti_to_unicode
from layout import page_text

HERE = Path(__file__).resolve().parent
SRC = Path(os.environ.get("BOOKS_DIR", r"C:\Users\Galaxy\Desktop\acr\script"))
DATA = HERE / "data"
TESSERACT = os.environ.get("TESSERACT_EXE", r"C:\Program Files\Tesseract-OCR\tesseract.exe")
TESSDATA = str(HERE / "tessdata")

BOOKS = {
    "blackbook": {
        "file": "blackbook-of-english-vocabulary-may-2024-by-nikhil-gupta.pdf",
        "title": "Blackbook of English Vocabulary (Nikhil Gupta, May 2024)",
    },
    "plinth": {
        "file": "english-plinth-to-paramount-by-neetu-singh-pdf-sscstudy.com_-34bcf4b6.pdf",
        "title": "English for General Competitions - from Plinth to Paramount Vol 1 (Neetu Singh)",
    },
    "vol2": {
        "file": "neetu-singh-english-vol.-2-090c5115.pdf",
        "title": "English for General Competition Vol 2 (Neetu Singh)",
    },
}

# Vol 2 table of contents (printed page numbers). Printed page = PDF page - 3.
VOL2_OFFSET = 3
VOL2_CHAPTERS = [
    (1, 30, "Ch 1 Idioms in Stories"), (31, 44, "Ch 2 Theme based Idioms"),
    (45, 50, "Ch 3 Vocabularies from Root Words"), (51, 53, "Ch 4 Commonly Used Foreign Words"),
    (54, 69, "Ch 5 Theme based Vocabularies"), (70, 94, "Ch 6 Sentence Improvement"),
    (95, 122, "Ch 7 Cloze Test"), (123, 139, "Ch 8 Spellings"),
    (140, 166, "Ch 9 Sentence Arrangement"), (167, 204, "Ch 10 Comprehension"),
    (205, 277, "Ch 11 English Practice Sets"), (278, 281, "Ch 12 Verb as a Noun"),
    (282, 288, "Ch 13 Infinitive"), (289, 291, "Ch 14 Participle"), (292, 295, "Ch 15 Inversion"),
    (296, 298, "Ch 16 Parallelism"), (299, 304, "Ch 17 Superfluous Expressions"),
    (305, 323, "Ch 18 Phrasal Verbs"), (324, 351, "Ch 19 Fill in the blanks"),
    (352, 372, "Ch 20 Preposition"),
    (373, 399, "Ch 21 Basic Grammar (Verb, Tense, Subject-Verb Agreement, Conditionals)"),
    (400, 412, "Ch 22 Model Paper SSC Tier-I"), (413, 481, "Ch 22 Model Paper SSC Tier-II"),
    (482, 489, "Ch 23 Essays"), (490, 498, "Ch 24 Letter Writing"), (499, 530, "Ch 25 Articles"),
]

# Plinth chapters come from the PDF outline ("adj.pdf (p.192-208)").
PLINTH_NAMES = {
    "f": "Front matter", "pref": "Preface", "Verb": "Verb (Basic)", "tense": "Tense",
    "paasive": "Passive Voice", "narr": "Narration (Direct & Indirect Speech)",
    "qt": "Question Tag", "sub": "Subject-Verb Agreement", "cond": "Conditional Sentences",
    "vad": "Verb (Advanced)", "noun": "Noun", "pron": "Pronoun", "adj": "Adjective",
    "conj": "Conjunction", "art": "Article", "prep": "Preposition", "adv": "Adverb",
    "word": "Word Usage", "voc": "Vocabulary", "syn": "Synonyms", "ant": "Antonyms",
    "ows": "One Word Substitution", "owsp": "One Word Substitution - Practice",
    "idiom1": "Idioms & Phrases (1)", "idiom2": "Idioms & Phrases (2)",
    "idiom p": "Idioms & Phrases - Practice", "b": "Back cover",
}

# Characters that only appear when the Mukta ToUnicode map is broken.
GARBLED = re.compile(r"[\u0180-\u036F\u0370-\u03FF\u0400-\u052F]")
DEVANAGARI = re.compile(r"[\u0900-\u097F]")


def clean(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\t", " ")
    text = re.sub(r"[ ]{2,}", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def ocr_clip(page: pymupdf.Page, rect: pymupdf.Rect, lang: str = "hin") -> str:
    pix = page.get_pixmap(dpi=400, clip=rect + (-2, -2, 2, 2), colorspace=pymupdf.csGRAY)
    with tempfile.TemporaryDirectory() as td:
        img = Path(td) / "c.png"
        pix.save(img)
        r = subprocess.run([TESSERACT, str(img), "stdout", "-l", lang, "--psm", "7",
                            "--tessdata-dir", TESSDATA],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    return r.stdout.strip()


# ---------------------------------------------------------------- Blackbook
def extract_blackbook():
    meta = BOOKS["blackbook"]
    doc = pymupdf.open(SRC / meta["file"])
    toc = [(p, t) for lvl, t, p in doc.get_toc()
           if lvl == 1 and p > 0 and t != "Blank Page" and not t.endswith(".pdf")]

    def section_from_toc(pno):
        name = None
        for p, t in toc:
            if p <= pno:
                name = t
        return re.sub(r"^[\d.]+\s*|\s*DTP word file|\.pdf$", "", name or "Front matter").strip()

    # Collect every garbled Hindi span first, OCR them in parallel, then rebuild pages.
    jobs = {}
    for i, page in enumerate(doc):
        for b in page.get_text("dict", sort=True)["blocks"]:
            for line in b.get("lines", []):
                for s in line["spans"]:
                    if GARBLED.search(s["text"]) and DEVANAGARI.search(s["text"]):
                        jobs[(i, tuple(round(x, 1) for x in s["bbox"]))] = s["bbox"]
    print(f"blackbook: {len(jobs)} garbled Hindi spans (OCR, cached)", flush=True)

    def run(key):
        i, _ = key
        return key, ocr_clip(doc_local()[i], pymupdf.Rect(jobs[key]))

    _tl = __import__("threading").local()

    def doc_local():
        if not hasattr(_tl, "doc"):
            _tl.doc = pymupdf.open(SRC / meta["file"])
        return _tl.doc

    cache_file = DATA / "blackbook_span_ocr.json"
    cache = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.exists() else {}
    fixed = {k: cache[repr(k)] for k in jobs if repr(k) in cache}
    todo = [k for k in jobs if k not in fixed]
    with ThreadPoolExecutor(6) as ex:
        for key, txt in ex.map(run, todo):
            fixed[key] = txt
    cache_file.write_text(json.dumps({repr(k): v for k, v in fixed.items()}, ensure_ascii=False),
                          encoding="utf-8")

    for i, page in enumerate(doc):
        def span_text(s, i=i):
            t = s["text"]
            if GARBLED.search(t):
                key = (i, tuple(round(x, 1) for x in s["bbox"]))
                if key in fixed:
                    return fixed[key]
                return GARBLED.sub("", t)  # non-Hindi garbage (e.g. cover page): drop bad chars
            return t

        text = page_text(page, span_text)
        lines = text.strip().split("\n")  # keep blank lines: they separate entries
        section = section_from_toc(i + 1)
        # Running header "Blackbook of English Vocabulary: <section>" -> use as section, strip.
        # On two-column pages it is split: "<section>" / "Blackbook" / "Blackbook of ... :".
        top = [j for j, l in enumerate(lines[:6])
               if l.strip().lower().startswith("blackbook of english vocabulary")]
        if top:
            j = top[0]
            head = lines[j].split(":", 1)
            drop = {j}
            if len(head) == 2 and head[1].strip():
                section = head[1].strip()
            else:
                # the header text sits on its own line; accept it only if it reads like one
                for k, l in enumerate(lines[:6]):
                    if (k != j and re.search(r"(?i)\b(exams?|list|practice|words|phrases)\b", l)
                            and not re.match(r"\s*(\d|Syno|Anto|Answer Key)", l)):
                        section = l.strip()
                        drop.add(k)
                        break
            drop |= {k for k, l in enumerate(lines[:6]) if l.strip() == "Blackbook"}
            lines = [l for k, l in enumerate(lines) if k not in drop]
        yield {"book": "blackbook", "book_title": meta["title"], "pdf_page": i + 1,
               "printed_page": None, "section": section, "source": "text",
               "text": clean("\n".join(lines))}


# ---------------------------------------------------------------- Plinth to Paramount
def extract_plinth():
    meta = BOOKS["plinth"]
    doc = pymupdf.open(SRC / meta["file"])
    ranges = []
    for lvl, title, p in doc.get_toc():
        m = re.match(r"(.+?)\.pdf \(p\.(\d+)(?:-(\d+))?\)", title)
        if m:
            ranges.append((int(m[2]), int(m[3] or m[2]), PLINTH_NAMES.get(m[1], m[1])))

    for i, page in enumerate(doc):
        pno = i + 1
        section = next((n for s, e, n in ranges if s <= pno <= e), "")

        def span_text(s):
            return kruti_to_unicode(s["text"]) if is_legacy_font(s["font"]) else s["text"]

        text = page_text(page, span_text)
        # Running header/footer: site watermark and "English – from Plinth to Paramount <n>"
        text = re.sub(r"(?m)^.*(sscstudy\.com|from Plinth to Paramount).*$", "", text)
        lines = text.split("\n")
        if lines and lines[0].strip() == section:  # chapter name repeated as page header
            lines = lines[1:]
        printed = pno - 6 if pno > 6 else None  # printed numbering starts 6 PDF pages in
        yield {"book": "plinth", "book_title": meta["title"], "pdf_page": pno,
               "printed_page": printed, "section": section, "source": "text",
               "text": clean("\n".join(lines))}


# ---------------------------------------------------------------- Vol 2 (OCR)
def extract_vol2():
    meta = BOOKS["vol2"]
    ocr_dir = DATA / "ocr_vol2"
    n = pymupdf.open(SRC / meta["file"]).page_count
    missing = 0
    for pno in range(1, n + 1):
        # Multi-column pages were re-OCR'd with automatic layout (psm 3); table pages
        # (word | meaning | Hindi) keep the psm 4 output.
        f = DATA / "ocr_vol2_psm3" / f"page_{pno:04d}.txt"
        if not f.exists():
            f = ocr_dir / f"page_{pno:04d}.txt"
        if not f.exists():
            missing += 1
            continue
        printed = pno - VOL2_OFFSET
        if printed < 1:
            section = "Front matter / Contents"
        else:
            section = next((name for s, e, name in VOL2_CHAPTERS if s <= printed <= e), "Back matter")
        text = f.read_text(encoding="utf-8")
        # Drop the running footer "English for general competition, volume - 2"
        text = re.sub(r"(?im)^.*english\s+for\s+general\s+competition.*$", "", text)
        yield {"book": "vol2", "book_title": meta["title"], "pdf_page": pno,
               "printed_page": printed if printed >= 1 else None, "section": section,
               "source": "ocr", "text": clean(text)}
    if missing:
        print(f"WARNING vol2: {missing} pages have no OCR text yet - run ocr_scanned.py", flush=True)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    DATA.mkdir(exist_ok=True)
    out = DATA / "pages.jsonl"
    stats = {}
    with out.open("w", encoding="utf-8") as fh:
        for gen in (extract_blackbook, extract_plinth, extract_vol2):
            for rec in gen():
                if len(rec["text"]) < 40:  # blank / image-only pages
                    continue
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                s = stats.setdefault(rec["book"], [0, 0])
                s[0] += 1
                s[1] += len(rec["text"])
    for b, (pages, chars) in stats.items():
        print(f"{b:10s} pages={pages:4d} chars={chars:,}")
    print("wrote", out)


if __name__ == "__main__":
    main()
