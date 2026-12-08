"""LTX-Video reaction takes laid over the card's motion-3D clip set (neha_lp), switched by a flag file.

human_bot/tools/import_reaction_clips.py writes the new takes into tran_moment/prepared/clips_neha_ltx/ with
reactions.json ({"version", "replace_cats", "clips": {name: motion3d clip entry}}); `--activate` adds the ACTIVE file.
While ACTIVE exists, /avatar_clips/motion3d.json?set=neha_lp is the lp manifest with the takes of every replaced
category swapped for the LTX ones, and their files are served from the overlay folder. The lp set itself is never
changed, so deleting ACTIVE (or --deactivate) is the instant way back. HUMAN_BOT_M3_OVERLAY: another overlay folder
(test servers), "0" = off.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ENV = "HUMAN_BOT_M3_OVERLAY"
FOLDER = ("tran_moment", "prepared", "clips_neha_ltx")
# Galaxy Toyota: the asset tree is HUMAN_BOT_FACE_DIR (default <repo>/face/assets), so the overlay folder is
# <face dir>/prepared/clips_neha_ltx (D:/galaxy_toyota_bot/colab_reactions/tools/import_reaction_clips.py writes it)


def overlay_dir(root: Path) -> Path | None:
    env = os.getenv(ENV, "").strip()
    if env == "0":
        return None
    face = Path(os.getenv("HUMAN_BOT_FACE_DIR") or root / "face" / "assets")
    d = Path(env) if env else face / "prepared" / "clips_neha_ltx"
    return d if (d / "ACTIVE").is_file() and (d / "reactions.json").is_file() else None


def merge(base: dict, ov: dict) -> dict:
    """the lp manifest with the overlay's takes; a category is replaced only if the overlay really has takes for it"""
    oc = {k: v for k, v in (ov.get("clips") or {}).items() if isinstance(v, dict) and v.get("cat")}
    have = {v["cat"] for v in oc.values()}
    rep = set(ov.get("replace_cats") or []) & have
    clips = {k: v for k, v in (base.get("clips") or {}).items() if v.get("cat") not in rep}
    clips.update(oc)
    # the customer's voice onset asks for a listen take with "onset": keep one whenever listen was replaced
    if "listen" in rep and not any(v.get("onset") for v in clips.values() if v.get("cat") == "listen"):
        first = next(k for k, v in clips.items() if v.get("cat") == "listen")
        clips[first] = dict(clips[first], onset=True)
    out = dict(base)
    out["clips"] = clips
    out["version"] = f"{base.get('version', '')}-lx{ov.get('version', '')}"
    out["overlay"] = {"set": "ltx", "version": ov.get("version"), "replace_cats": sorted(rep)}
    # customer words -> reaction category (embed.html m3HearReact), only for categories that have takes
    cats = {v.get("cat") for v in clips.values()}
    out["react_rules"] = [r for r in (ov.get("react_rules") or []) if isinstance(r, dict) and r.get("cat") in cats and r.get("re")]
    return out


def resolve(root: Path, f: Path, name: str) -> tuple[Path, bytes | None]:
    """(file to serve, merged manifest bytes or None) for /avatar_clips/<name>?set=neha_lp"""
    ov = overlay_dir(root)
    if ov is None:
        return f, None
    if name == "motion3d.json":
        try:
            base = json.loads(f.read_text(encoding="utf-8"))
            over = json.loads((ov / "reactions.json").read_text(encoding="utf-8"))
            return f, json.dumps(merge(base, over), separators=(",", ":")).encode("utf-8")
        except (OSError, ValueError, StopIteration):
            return f, None                      # a broken overlay never takes the card down: the lp set as is
    alt = ov / name
    return (alt, None) if alt.is_file() else (f, None)
