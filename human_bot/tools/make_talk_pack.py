"""Build the input pack for the lip-synced "Neha talks" videos (D:/neha_video/neha_talk_colab.ipynb, MuseTalk v1.5).

For a prioritised list of the bot's fixed Hinglish sentences it collects the EXACT audio the bot plays (the Edge TTS
disk cache, human_bot/data/tts_cache/<sha1(key)>.mp3, key = "voice|emotion|text"), synthesizing any missing line the
same way the server does (llm.client.edge_voice_and_text + _prosody: hi-IN-SwaraNeural, +2% rate, Hinglish words in
Devanagari), and copies the avatar's LivePortrait source clips. Only the avatar face is used (no real-person video).

    python human_bot/tools/make_talk_pack.py [--max 250] [--out D:/neha_video/pack] [--no-synth] [--lang hinglish]

Output:
    <out>/audio/<id>.mp3          id = sha1(text)[:16]
    <out>/src/<clip>.mp4          LivePortrait source loops (talking loops from manifest.json when present)
    <out>/lines.json              [{"id","text","emotion","source","rank","prio","clip","audio","cache_key"}]
    <out>/../neha_talk_pack.zip   everything above, for Drive / embedding in the notebook
Then: python D:/neha_video/build_notebook.py
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOT = HERE.parent
ROOT = BOT.parent
sys.path.insert(0, str(BOT))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

CACHE = BOT / "data" / "tts_cache"
LINES = BOT / "data" / "spoken_lines.json"
LP_DIR = ROOT / "tran_moment" / "prepared" / "clips_neha_lp"
BASE_PNG = ROOT / "tran_moment" / "path_b" / "mouths" / "base.png"

# Services whose per-service booking lines are worth a video in the demo; every other service's variant is skipped.
DEMO_SERVICES = {"car service", "regular car service", "insurance claim", "denting and painting", "detailing",
                 "car ac service", "ac service", "ac service and repair", "car battery", "emergency services"}
_SERVICE_RE = re.compile(r"(?:^|, |\. )(?:Ji, |Theek hai ji, )?([A-Z][\w&-]*(?: (?:and |&)?[A-Z][\w&-]*)*) "
                         r"ke liye|(?i:screen par) ([A-Z][\w &-]+?) ka page")
# Demo topics the manager will ask about: answers matching these go first among the FAQ answers.
TOPIC_RE = re.compile(r"\b(timing|baje|monday|sunday|khule|band|centre|center|branch|address|location|moti nagar|"
                      r"okhla|noida|gurugram|gurgaon|pickup|pick|drop|price|cost|charge|rs|₹|rupaye|estimate|warranty|"
                      r"insurance|claim|cashless|surveyor|service|servicing|ac|battery|brake|denting|painting|"
                      r"detailing|payment|ghante|din lagte)\b", re.I)

EMO_CLIP = {"neutral": "lp_idle", "warm": "lp_idle", "thinking": "lp_thinking", "enthusiastic": "lp_happy",
            "concerned": "lp_concerned", "empathetic": "lp_empathetic"}


def vid_id(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def services_in(text: str) -> set[str]:
    out = set()
    for m in _SERVICE_RE.finditer(text):
        name = (m.group(1) or m.group(2) or "").strip().lower()
        if name and name not in ("ji", "theek hai ji"):
            out.add(name)
    return out


def prioritise(rows: list[dict], lang: str, limit: int) -> list[dict]:
    rows = [r for r in rows if r.get("lang") == lang]
    seen: set[str] = set()
    buckets: list[list[dict]] = [[] for _ in range(7)]
    for r in sorted(rows, key=lambda r: r.get("rank", 1e9)):
        t = r["text"].strip()
        if not t or t in seen:
            continue
        seen.add(t)
        src = r.get("source")
        svc = services_in(t)
        off_demo = bool(svc) and not (svc & DEMO_SERVICES)
        if src == "greeting":
            b = 0
        elif src == "warm_tts" and len(t.split()) <= 4:
            b = 1                                   # backchannels: "haan ji", "acha", "samajh gayi"
        elif off_demo:
            b = 6                                   # booking line for a service the demo will not touch
        elif src in ("flow", "warm_tts"):
            b = 2                                   # booking flow
        elif src == "fast" and TOPIC_RE.search(t):
            b = 3                                   # timings / location / pickup / price / warranty / insurance
        elif src == "fixed":
            b = 4
        else:
            b = 5                                   # other FAQ answers, popularity order
        buckets[b].append(r)
    ranked = [r for b in buckets for r in b]
    for i, r in enumerate(ranked):
        r["prio"] = i + 1
    return ranked[:limit]


def cache_index() -> dict[str, list[tuple[str, str, Path]]]:
    idx: dict[str, list[tuple[str, str, Path]]] = {}
    for meta in CACHE.glob("*.json"):
        try:
            key = json.loads(meta.read_text(encoding="utf-8"))["key"]
        except Exception:  # noqa: BLE001
            continue
        mp3 = meta.with_suffix(".mp3")
        if not mp3.exists():
            continue
        voice, emo, text = key.split("|", 2)
        idx.setdefault(text, []).append((voice, emo, mp3))
    return idx


def pick_cached(entries, emotion: str):
    """The clip the live server would play: voice None -> 'default', emotion = humanizer.emotion_of(text)."""
    order = [("default", emotion), ("hi-IN-SwaraNeural", emotion), ("default", "neutral"),
             ("hi-IN-SwaraNeural", "neutral")]
    for want in order:
        for v, e, p in entries:
            if (v, e) == want:
                return f"{v}|{e}", p
    return None


def synth(text: str, emotion: str, dst: Path) -> str:
    import edge_tts
    from llm.client import _prosody, edge_voice_and_text
    voice, spoken = edge_voice_and_text(text)
    rate, pitch = _prosody(emotion)

    async def go():
        await edge_tts.Communicate(spoken[:2000], voice, rate=rate, pitch=pitch).save(str(dst))
    asyncio.run(go())
    if dst.stat().st_size < 400:
        raise RuntimeError("edge: empty audio")
    return f"default|{emotion}|{text}"


def talking_clips() -> list[dict]:
    """Talking-body loops another agent lists in clips_neha_lp/manifest.json (any entry whose name/kind says 'talk')."""
    man = LP_DIR / "manifest.json"
    if not man.exists():
        return []
    try:
        data = json.loads(man.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []
    if isinstance(data, dict) and isinstance(data.get("states"), dict):   # {"states": {"talking": [files], ...}}
        return [{"file": Path(f).name, "emotion": ""} for f in data["states"].get("talking") or []
                if str(f).endswith(".mp4") and (LP_DIR / Path(f).name).exists()]
    items = data if isinstance(data, list) else (data.get("clips") or data.get("loops") or
                                                  [dict(v, name=k) if isinstance(v, dict) else {"name": k, "file": v}
                                                   for k, v in data.items()])
    out = []
    for it in items:
        if isinstance(it, str):
            it = {"file": it}
        f = it.get("file") or it.get("path") or it.get("name") or ""
        blob = json.dumps(it).lower()
        if "talk" in blob and str(f).endswith(".mp4") and (LP_DIR / Path(f).name).exists():
            out.append({"file": Path(f).name, "emotion": (it.get("emotion") or "").lower()})
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=250)
    ap.add_argument("--out", default="D:/neha_video/pack")
    ap.add_argument("--lang", default="hinglish")
    ap.add_argument("--no-synth", action="store_true", help="skip lines that are not in the TTS cache")
    a = ap.parse_args()

    from persona.humanizer import emotion_of

    out = Path(a.out)
    (out / "audio").mkdir(parents=True, exist_ok=True)
    (out / "src").mkdir(parents=True, exist_ok=True)
    rows = prioritise(json.loads(LINES.read_text(encoding="utf-8")), a.lang, a.max)
    idx = cache_index()
    talk = talking_clips()
    print(f"{len(rows)} lines, {len(idx)} cached texts, talking loops: {[t['file'] for t in talk] or 'none (LP emotion clips)'}")

    lines, used_clips, n_cache, n_synth, skipped = [], set(), 0, 0, []
    for r in rows:
        t = r["text"].strip()
        emo = emotion_of(t)
        i = vid_id(t)
        dst = out / "audio" / f"{i}.mp3"
        hit = pick_cached(idx.get(t, []), emo)
        try:
            if hit:
                key, p = hit
                shutil.copyfile(p, dst)
                n_cache += 1
            elif a.no_synth:
                skipped.append(t)
                continue
            else:
                key = synth(t, emo, dst)
                n_synth += 1
        except Exception as ex:  # noqa: BLE001
            print(f"  ! {t[:60]}: {ex}")
            skipped.append(t)
            continue
        if talk:
            same = [c for c in talk if c["emotion"] == emo] or talk
            clip = same[len(lines) % len(same)]["file"]
        else:
            clip = ("lp_greeting" if r.get("source") == "greeting" else EMO_CLIP.get(emo, "lp_idle")) + ".mp4"
            if not (LP_DIR / clip).exists():
                clip = "lp_idle.mp4"
        used_clips.add(clip)
        lines.append({"id": i, "text": t, "emotion": emo, "source": r.get("source"), "rank": r.get("rank"),
                      "prio": r["prio"], "clip": clip, "audio": f"audio/{i}.mp3", "cache_key": key})

    for c in used_clips:
        shutil.copyfile(LP_DIR / c, out / "src" / c)
    if BASE_PNG.exists():
        shutil.copyfile(BASE_PNG, out / "src" / "base.png")   # still-image fallback (MuseTalk accepts a png)
    (out / "lines.json").write_text(json.dumps(lines, ensure_ascii=False, indent=1), encoding="utf-8")

    zpath = out.parent / "neha_talk_pack.zip"
    keep = {ln["id"] for ln in lines}
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(out.rglob("*")):
            if f.is_file() and (f.parent.name != "audio" or f.stem in keep) and (f.parent.name != "src" or f.name in used_clips or f.name == "base.png"):
                z.write(f, f.relative_to(out).as_posix())
    print(f"cache {n_cache}, synthesized {n_synth}, skipped {len(skipped)}; clips {sorted(used_clips)}")
    print(f"pack: {out}  zip: {zpath} ({zpath.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
