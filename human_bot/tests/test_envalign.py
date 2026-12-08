"""llm/envalign.py: syllable alignment of known text to a clip's loudness (OpenAI voice, no word timing)."""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from llm import envalign  # noqa: E402


def _env(syllables, gap_after=(), rate=0.2, lead=0.15, pause=0.3):
    """synthetic loudness: one raised-cosine bump per syllable (rate s each), a pause after the given indexes"""
    out, peaks, t = [0.0] * int(lead / 0.01), [], lead
    for i in range(syllables):
        n = int(rate / 0.01)
        for k in range(n):
            out.append(0.05 + 0.95 * math.sin(math.pi * (k + 0.5) / n) ** 2)
        peaks.append(t + rate / 2)
        t += rate
        if i in gap_after:
            out += [0.0] * int(pause / 0.01)
            t += pause
    out += [0.0] * 30
    return out, peaks


def _vowel_at(cues, t):
    c = next((c for c in cues if c["s"] <= t < c["e"]), None)
    return c and c["v"] not in ("X", "A")


def test_vowels_sit_on_the_loudness_peaks():
    # "kal subah das baje": 1 + 2 + 1 + 2 = 6 syllables
    env, peaks = _env(6)
    cues = envalign.cues("kal subah das baje", env)
    assert cues and cues[-1]["v"] == "X"
    assert all(_vowel_at(cues, p) for p in peaks)
    assert next(c for c in cues if c["v"] != "X")["s"] >= 0.1   # no shape before the voice starts


def test_pause_is_a_rest_and_takes_the_comma():
    env, peaks = _env(5, gap_after=(1,))             # "Bilkul ji, main aapki": pause after the 2nd syllable
    cues = envalign.cues("Bilkul, ji main aapki", env)
    gap_mid = peaks[1] + 0.1 + 0.15
    c = next(c for c in cues if c["s"] <= gap_mid < c["e"])
    assert c["v"] == "X"
    wt = envalign.word_times("Bilkul, ji main aapki".split(), env)
    assert wt[1][0] > peaks[1] + 0.1                 # "ji" starts after the pause, not inside it


def test_lip_closure_comes_before_its_vowel():
    env, peaks = _env(2)
    cues = envalign.cues("ma ma", env)
    closures = [c for c in cues if c["v"] == "A"]
    assert len(closures) == 2
    for c, p in zip(closures, peaks):
        assert c["e"] <= p + 1e-6                    # the lips shut before the vowel's peak, not on it


def test_devanagari_and_cues_are_ordered():
    env, _ = _env(7)
    cues = envalign.cues("क्या आप अपना नंबर बता", env)
    assert cues
    assert all(a["e"] <= b["s"] + 1e-6 for a, b in zip(cues, cues[1:]))
    assert all(c["e"] > c["s"] for c in cues)


def test_env_codec_and_silence():
    assert envalign.decode_env("0Ab") == [0.0, 10 / 40, 37 / 40]
    assert envalign.cues("haan ji", [0.0] * 80) == []
    try:
        envalign.decode_env("0!")
        raise AssertionError("bad char accepted")
    except ValueError:
        pass


def test_more_syllables_than_peaks_still_covers_the_words():
    env, peaks = _env(3)
    wt = envalign.word_times("aapki gaadi ki service".split(), env)
    assert len(wt) == 4
    assert all(d > 0 for _s, d, _w in wt)
    assert wt[0][0] <= peaks[0] and wt[-1][0] + wt[-1][1] >= peaks[-1] - 0.05
