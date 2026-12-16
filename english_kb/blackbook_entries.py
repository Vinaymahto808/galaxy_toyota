"""Split Blackbook pages into one chunk per vocabulary entry (or per practice question).

A list page holds 10-30 numbered entries:
    27 Perilous (Adj.) - ( खतरनाक ) | [#R-12 (3)]
    Full of danger or risk
    Syno: Hazardous ( खतरनाक ), Dangerous ...
    Anto: Safe ( सुरक्षित )
or, in the OWS / idiom tables,
    2 | A place where animals are slaughtered Abattoir (N.) | कसाईखाना 4 (1)
    for consumption as food

Each entry becomes its own chunk with metadata:
    kind      "entry" (word list) or "question" (practice-set MCQ)
    headword  the word / idiom, when it can be read reliably ("" otherwise)
    r_ssc     #R: times asked in SSC exams (0 if not marked)
    r_other   times asked in other exams (the number in brackets)

Pages that are not numbered lists (intros, answer keys, the two-column spelling lists)
return no entries and are chunked by page as before.
"""
import re

# "27 Perilous", "112* Capable", "1 | Abide by", "1* | A person"; not "1) Option" or "4 (1)".
ENTRY_START = re.compile(r"^(\d{1,4})\*?\s*\|?\s*(?=[A-Za-z{À-ÿ‘'\"])")
POS = r"(?:N|V|Adj|Adv|Prep|Conj|Pron|Interj|Phr|Det)\.?(?:\s*/\s*(?:N|V|Adj|Adv|Prep)\.?)*"
R_TAG = re.compile(r"\[#R-(\d+)(?:\s*\((\d+)\))?\]")
R_TABLE = re.compile(r"(?<![\d(])(\d{1,2})(?:\s*\((\d{1,2})\))?\s*$")
DEV = r"[ऀ-ॿ]"
PRACTICE_SET = re.compile(r"^Practice Set\s*-?\s*(\d+)\b", re.I)
ANSWER_KEY = re.compile(r"^Answer Key\s*Practice Set\s*-?\s*(\d+)\s*:?", re.I)
KEY_PAIR = re.compile(r"(\d{1,2})\s*-\s*([1-4])\b")
STRONG = re.compile(rf"\({POS}\)|\s-\s|\{{|\[#R|\|.*{DEV}")

# Sections laid out as tables: SN | phrase | word | Hindi | #R
OWS_TABLE = re.compile(r"(?i)\bOWS\b(?!.*(practice|pyq|intro))")
IDIOM_TABLE = re.compile(r"(?i)idioms?\s*(&|and)\s*phrases\s+asked|top 200 idioms")
SKIP = re.compile(r"(?i)intro|front matter|spelling|answer key|E1|E2|root word")


def _kind(section: str) -> str:
    return "question" if re.search(r"(?i)practice|pyq", section) else "entry"


def _headword(text: str, section: str) -> str:
    first = text.split("\n", 1)[0]
    body = ENTRY_START.sub("", first).strip()
    if OWS_TABLE.search(section):
        m = re.search(rf"([A-Z][A-Za-z\-]+(?: [A-Za-z\-]+)?)\s*\({POS}\)", text)
        if m:
            return m.group(1).strip()
        m = re.search(rf"([A-Z][A-Za-z\-]+)\s*\|\s*{DEV}", first)
        return m.group(1) if m else ""
    if IDIOM_TABLE.search(section):
        return body.split(" | ")[0].strip() if " | " in body else ""
    m = re.match(rf"([A-Za-z][A-Za-z'’\- ]*?)\s*\({POS}\)", body)
    if m:
        return m.group(1).strip()
    m = re.match(r"(.+?)\s+(?:-\s|\(|\{|\|)", body)  # "Abide by - ...", "Abhorrence of ( ..."
    return m.group(1).strip() if m and len(m.group(1)) <= 40 else ""


def _r_counts(text: str, section: str) -> tuple[int, int]:
    m = R_TAG.search(text)
    if m:
        return int(m.group(1)), int(m.group(2) or 0)
    if OWS_TABLE.search(section) or IDIOM_TABLE.search(section):
        m = R_TABLE.search(text.split("\n", 1)[0])
        if m:
            return int(m.group(1)), int(m.group(2) or 0)
    return 0, 0


def split_entries(pages: list[dict]) -> tuple[list[dict], set[int]]:
    """pages: Blackbook page records in page order.
    Returns (entries, pdf_pages_handled). An entry: {page, text, kind, headword, r_ssc, r_other}."""
    entries, handled = [], set()
    cur, last_n, prev_page_listed = None, None, False

    def close():
        nonlocal cur
        if cur:
            cur["text"] = cur["text"].strip()
            sec = cur["page"]["section"]
            cur["kind"] = _kind(sec)
            cur["headword"] = _headword(cur["text"], sec) if cur["kind"] == "entry" else ""
            cur["r_ssc"], cur["r_other"] = _r_counts(cur["text"], sec)
            entries.append(cur)
        cur = None

    group, set_no = 0, 0          # practice-set group (one per section) and set number
    answers = {}                  # (group, set) -> {question no: option no}
    key_set = None                # set number while reading an answer-key block

    for p in pages:
        lines = p["text"].split("\n")
        starts = [l for l in lines if ENTRY_START.match(l)]
        listed = not SKIP.search(p["section"]) and len(starts) >= 3
        if listed:
            handled.add(p["pdf_page"])
            if not prev_page_listed:
                close()
                last_n = None
        else:
            close()
            last_n = None
        for line in lines:
            st = line.strip()
            m_set = PRACTICE_SET.match(st)
            if m_set:
                set_no = int(m_set.group(1))
                if set_no == 1:
                    group += 1
                close()
                last_n, key_set = None, None
                continue
            m_key = ANSWER_KEY.match(st)
            if m_key:
                close()
                key_set = int(m_key.group(1))
                st = st[m_key.end():]
            if key_set is not None:
                pairs = KEY_PAIR.findall(st)
                if pairs:
                    answers.setdefault((group, key_set), {}).update(
                        {int(q): int(o) for q, o in pairs})
                    continue
                if st and not m_key:
                    key_set = None
                else:
                    continue
            if not listed:
                continue
            m = ENTRY_START.match(line)
            n = int(m.group(1)) if m else None
            # A new entry must continue the numbering (or restart a list at 1); this keeps
            # stray numbers inside an entry ("4 types of ...") from splitting it.
            # This PDF skips pages of the printed book, so a list can jump (51 -> 943);
            # a forward jump counts only if the line clearly starts an entry.
            if m and (last_n is None or n == 1 or n in (last_n + 1, last_n + 2)
                      or (n > last_n and STRONG.search(line))):
                close()
                cur = {"page": p, "text": line + "\n", "group": group, "set": set_no, "q": n}
                last_n = n
            elif cur is not None:
                cur["text"] += line + "\n"  # continuation (also across a page break)
        prev_page_listed = listed
    close()

    # Attach the answer key to each practice question.
    for e in entries:
        if e["kind"] != "question":
            continue
        opt = answers.get((e["group"], e["set"]), {}).get(e["q"])
        if not opt:
            continue
        m = re.search(rf"(?:^|\s|\|){opt}\)\s*(.+?)(?=\s+\d\)|\s*\||\n|$)", e["text"])
        e["answer"] = f"({opt}) {m.group(1).strip()}" if m else f"({opt})"
        e["text"] += f"\nAnswer: {e['answer']}"
    return [e for e in entries if len(e["text"]) >= 15], handled
