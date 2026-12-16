"""Convert legacy Kruti Dev / Chanakya (Walkman-Chanakya905) encoded Hindi to Unicode.

Plinth-to-Paramount stores its Hindi in the Walkman-Chanakya font, which uses the
Kruti Dev 010 keyboard layout: the PDF text layer reads like "dqN vFkZ esa" for
"कुछ अर्थ में". Only spans set in such a font should be passed through here.
"""
import re

# Order matters: multi-character sequences must come before their parts.
_MAP = [
    ("ñ", "॰"), (")Z", "र्द्ध"),
    ("‘", "\""), ("’", "\""), ("“", "'"), ("”", "'"),
    ("å", "०"), ("ƒ", "१"), ("„", "२"), ("…", "३"), ("†", "४"), ("‡", "५"),
    ("ˆ", "६"), ("‰", "७"), ("Š", "८"), ("‹", "९"),
    ("¶+", "फ़्"), ("d+", "क़"), ("[+k", "ख़"), ("[+", "ख़्"), ("x+", "ग़"), ("T+", "ज़्"),
    ("t+", "ज़"), ("M+", "ड़"), ("<+", "ढ़"), ("Q+", "फ़"), (";+", "य़"), ("j+", "ऱ"), ("u+", "ऩ"),
    ("Ùk", "त्त"), ("Ù", "त्त्"), ("ä", "क्त"), ("–", "दृ"), ("—", "कृ"), ("é", "न्न"), ("™", "न्न्"),
    ("à", "ह्न"), ("á", "ह्य"), ("â", "हृ"), ("ã", "ह्म"), ("ºz", "ह्र"), ("º", "ह्"), ("í", "द्द"),
    ("{k", "क्ष"), ("{", "क्ष्"), ("=", "त्र"), ("«", "त्र्"),
    ("Nî", "छ्य"), ("Vî", "ट्य"), ("Bî", "ठ्य"), ("Mî", "ड्य"), ("<î", "ढ्य"), ("|", "द्य"),
    ("K", "ज्ञ"), ("}", "द्व"), ("J", "श्र"), ("Vª", "ट्र"), ("Mª", "ड्र"), ("<ª", "ढ्र"), ("Nª", "छ्र"),
    ("Ø", "क्र"), ("Ý", "फ्र"), ("nzZ", "र्द्र"), ("æ", "द्र"), ("ç", "प्र"), ("Á", "प्र"), ("xz", "ग्र"),
    ("#", "रु"), (":", "रू"),
    ("v‚", "ऑ"), ("vks", "ओ"), ("vkS", "औ"), ("vk", "आ"), ("v", "अ"),
    ("b±", "ईं"), ("Ã", "ई"), ("bZ", "ई"), ("b", "इ"), ("m", "उ"), ("Å", "ऊ"),
    (",s", "ऐ"), (",", "ए"), ("_", "ऋ"),
    ("ô", "क्क"), ("d", "क"), ("Dk", "क"), ("D", "क्"), ("[k", "ख"), ("[", "ख्"),
    ("x", "ग"), ("Xk", "ग"), ("X", "ग्"), ("Ä", "घ"), ("?k", "घ"), ("?", "घ्"), ("³", "ङ"),
    ("pkS", "चै"), ("p", "च"), ("Pk", "च"), ("P", "च्"), ("N", "छ"), ("t", "ज"), ("Tk", "ज"), ("T", "ज्"),
    (">", "झ"), ("÷", "झ्"), ("¥", "ञ"),
    ("ê", "ट्ट"), ("ë", "ट्ठ"), ("V", "ट"), ("B", "ठ"), ("ì", "ड्ड"), ("ï", "ड्ढ"), ("M", "ड"), ("<", "ढ"),
    (".k", "ण"), (".", "ण्"),
    ("r", "त"), ("Rk", "त"), ("R", "त्"), ("Fk", "थ"), ("F", "थ्"), ("n", "द"),
    ("/", "ध"), ("èk", "ध"), ("è", "ध्"), ("u", "न"), ("Uk", "न"), ("U", "न्"),
    ("i", "प"), ("Ik", "प"), ("I", "प्"), ("Q", "फ"), ("¶", "फ्"), ("c", "ब"), ("Ck", "ब"), ("C", "ब्"),
    ("Hk", "भ"), ("H", "भ्"), ("e", "म"), ("Ek", "म"), ("E", "म्"), (";", "य"), ("¸", "य्"),
    ("j", "र"), ("y", "ल"), ("Yk", "ल"), ("Y", "ल्"), ("G", "ळ"), ("o", "व"), ("Ok", "व"), ("O", "व्"),
    ("'k", "श"), ("'", "श्"), ("\"k", "ष"), ("\"", "ष्"), ("l", "स"), ("Lk", "स"), ("L", "स्"), ("g", "ह"),
    ("È", "ीं"), ("z", "्र"), ("ª", "्र"),
    ("Ì", "द्ध"), (")", ")"), ("Í", "ट्ट"), ("Î", "ट्ठ"), ("Ï", "ड्ड"), ("Ñ", "कृ"), ("Ò", "भ"), ("Ó", "्य"),
    ("Ô", "ड्ढ"), ("Ö", "झ्"), ("Û", "र"), ("Ü", "ञ"),
    ("‚", "ॉ"), ("ks", "ो"), ("kS", "ौ"), ("k", "ा"), ("h", "ी"), ("q", "ु"), ("w", "ू"), ("`", "ृ"),
    ("s", "े"), ("S", "ै"), ("a", "ं"), ("¡", "ँ"), ("%", ":"), ("W", "ॅ"), ("•", "ऽ"), ("·", "ऽ"),
    ("∙", "ऽ"), ("~", "्"), ("+", "़"), ("A", "।"), ("-", "."), ("&", "-"), ("^", "‘"), ("*", "’"),
    ("¼", "("), ("½", ")"), ("@", "/"), ("¿", "{"), ("À", "}"), ("Þ", "ऋ"),
]

# Single-pass longest-match tokenizer built from the table above.
_KEYS = sorted({k for k, _ in _MAP}, key=len, reverse=True)
_LOOKUP = {}
for k, v in _MAP:
    _LOOKUP.setdefault(k, v)  # first entry wins, as in the ordered table
_PATTERN = re.compile("|".join(re.escape(k) for k in _KEYS))

_CONS = "कखगघङचछजझञटठडढणतथदधनपफबभमयरलळवशषसहक़ख़ग़ज़ड़ढ़फ़य़ऱऩ"
_MATRAS = "ािीुूृेैोौंँःॅ़"


def _fix_i_matra(s: str) -> str:
    # 'f' precedes the consonant (cluster) it belongs to: move "ि" after it.
    out = re.sub(
        rf"f((?:[{_CONS}]़?्)*[{_CONS}]़?)",
        lambda m: m.group(1) + "ि",
        s,
    )
    return out.replace("f", "ि")


def _fix_reph(s: str) -> str:
    # 'Z' (reph) is typed after the syllable; Unicode wants "र्" before its cluster.
    while "Z" in s:
        i = s.index("Z")
        j = i - 1
        while j >= 0 and s[j] in _MATRAS:
            j -= 1
        while j - 2 >= 0 and s[j - 1] == "्" and s[j - 2] in _CONS:
            j -= 2
        if j < 0:
            s = s[:i] + s[i + 1:]
            continue
        s = s[:j] + "र्" + s[j:i] + s[i + 1:]
    return s


# Typing quirks normalised before mapping.
_PRE = [("Q+Z", "QZ+"), ("sas", "sa"), ("aa", "a"), ("ZZ", "Z"), ("=kk", "=k"), ("f=k", "f=")]


def kruti_to_unicode(text: str) -> str:
    for a, b in _PRE:
        text = text.replace(a, b)
    s = _PATTERN.sub(lambda m: _LOOKUP[m.group(0)], text)
    s = _fix_i_matra(s)
    s = _fix_reph(s)
    # ा + े → ो etc. after reordering
    s = s.replace("ाे", "ो").replace("ाै", "ौ").replace("अा", "आ").replace("अो", "ओ").replace("अौ", "औ")
    return s


def is_legacy_font(font_name: str) -> bool:
    f = font_name.lower()
    return any(x in f for x in ("chanakya", "kruti", "krutidev", "walkman"))


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    for t in ["dqN", "vFkZ esa confusing gksrs gSA", "tSls%", "budk iz;ksx lko/kuhiwoZd djuk pkfg,A",
              "nwjh esa vkSj vf/d", "vkf[kjh", "ifjofrZr djsa"]:
        print(t, "->", kruti_to_unicode(t))
