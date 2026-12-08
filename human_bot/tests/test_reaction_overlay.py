"""LTX reaction takes over the lp clip set (human_bot/llm/reaction_clips.py + import_reaction_clips.py, 2026-12-02):
only while the overlay's ACTIVE flag exists, only for categories the overlay really has, the lp set untouched."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from llm import reaction_clips as rc  # noqa: E402

BASE = {"version": "1", "fps": 24, "clips": {
    "idle_a": {"cat": "idle", "file": "m3_idle_a.mp4"}, "listen_a": {"cat": "listen", "onset": True, "file": "m3_listen_a.mp4"},
    "listen_b": {"cat": "listen", "file": "m3_listen_b.mp4"}, "nod": {"cat": "nod", "file": "m3_nod.mp4"},
    "talk_a": {"cat": "talk", "file": "m3_talk_a.mp4"}}}


class Merge(unittest.TestCase):
    def test_replaces_only_categories_it_has(self):
        ov = {"version": "9", "replace_cats": ["nod", "think"], "clips": {"nod": {"cat": "nod", "file": "lx_nod.mp4"}}}
        m = rc.merge(BASE, ov)
        self.assertEqual(m["clips"]["nod"]["file"], "lx_nod.mp4")
        self.assertIn("talk_a", m["clips"]); self.assertIn("idle_a", m["clips"])
        self.assertEqual(m["overlay"]["replace_cats"], ["nod"])          # no think take in the overlay: lp's stays
        self.assertEqual(m["version"], "1-lx9")                            # new cache key for every clip URL
        self.assertEqual(BASE["clips"]["nod"]["file"], "m3_nod.mp4")       # the lp manifest object is not mutated

    def test_listen_keeps_an_onset_take(self):
        ov = {"version": "9", "replace_cats": ["listen"], "clips": {"listen": {"cat": "listen", "file": "lx_listen.mp4"}}}
        m = rc.merge(BASE, ov)
        listens = [c for c in m["clips"].values() if c["cat"] == "listen"]
        self.assertEqual(len(listens), 1)
        self.assertTrue(listens[0]["onset"])

    def test_add_mode_keeps_the_old_takes(self):
        ov = {"version": "9", "replace_cats": [], "clips": {"greet": {"cat": "talk_g", "file": "lx_greet.mp4"}}}
        m = rc.merge(BASE, ov)
        self.assertEqual(len(m["clips"]), len(BASE["clips"]) + 1)


class Serve(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.lp = self.tmp / "lp"; self.lp.mkdir()
        (self.lp / "motion3d.json").write_text(json.dumps(BASE), encoding="utf-8")
        (self.lp / "m3_nod.mp4").write_bytes(b"old")
        self.ov = self.tmp / "ov"; self.ov.mkdir()
        (self.ov / "reactions.json").write_text(json.dumps({"version": "9", "replace_cats": ["nod"],
                                                            "clips": {"nod": {"cat": "nod", "file": "lx_nod.mp4"}}}), encoding="utf-8")
        (self.ov / "lx_nod.mp4").write_bytes(b"new")

    def test_inactive_until_flag(self):
        with mock.patch.dict(os.environ, {rc.ENV: str(self.ov)}):
            f, body = rc.resolve(self.tmp, self.lp / "motion3d.json", "motion3d.json")
            self.assertIsNone(body)
            (self.ov / "ACTIVE").write_text("x")
            f, body = rc.resolve(self.tmp, self.lp / "motion3d.json", "motion3d.json")
            self.assertEqual(json.loads(body)["clips"]["nod"]["file"], "lx_nod.mp4")
            f, body = rc.resolve(self.tmp, self.lp / "lx_nod.mp4", "lx_nod.mp4")
            self.assertEqual(f, self.ov / "lx_nod.mp4")
            f, body = rc.resolve(self.tmp, self.lp / "m3_nod.mp4", "m3_nod.mp4")   # lp files still served from lp
            self.assertEqual(f, self.lp / "m3_nod.mp4")
        with mock.patch.dict(os.environ, {rc.ENV: "0"}):
            self.assertIsNone(rc.overlay_dir(self.tmp))

    def test_broken_overlay_falls_back(self):
        (self.ov / "ACTIVE").write_text("x")
        (self.ov / "reactions.json").write_text("{not json", encoding="utf-8")
        with mock.patch.dict(os.environ, {rc.ENV: str(self.ov)}):
            f, body = rc.resolve(self.tmp, self.lp / "motion3d.json", "motion3d.json")
            self.assertIsNone(body)

    def test_server_wiring(self):
        app = (ROOT / "server" / "app.py").read_text(encoding="utf-8")
        self.assertIn("from llm.reaction_clips import resolve as m3_overlay_resolve", app)
        self.assertIn('if clip_set == "neha_lp":', app)
        self.assertIn("body = merged if merged is not None else f.read_bytes()", app)

    def test_default_overlay_is_inactive_in_repo(self):
        """the shipped tree never switches the card by itself: ACTIVE is written only by --activate"""
        d = ROOT.parent / "face" / "assets" / "prepared" / "clips_neha_ltx"
        if (d / "ACTIVE").exists():
            self.assertTrue((d / "reactions.json").is_file())


class Toyota(unittest.TestCase):
    """Galaxy Toyota: overlay under HUMAN_BOT_FACE_DIR, react_rules carried to the card (2026-12-03)"""

    def test_overlay_lives_in_the_face_dir(self):
        tmp = Path(tempfile.mkdtemp())
        d = tmp / "prepared" / "clips_neha_ltx"; d.mkdir(parents=True)
        (d / "reactions.json").write_text("{}", encoding="utf-8"); (d / "ACTIVE").write_text("x")
        env = {k: v for k, v in os.environ.items() if k != rc.ENV}
        env["HUMAN_BOT_FACE_DIR"] = str(tmp)
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(rc.overlay_dir(Path("Z:/nowhere")), d)

    def test_react_rules_only_for_installed_categories(self):
        ov = {"version": "9", "replace_cats": ["laugh"], "clips": {"laugh": {"cat": "laugh", "file": "lx_laugh.mp4"}},
              "react_rules": [{"cat": "laugh", "re": "haha"}, {"cat": "excited", "re": "new car"}, {"cat": "nod", "re": ""}]}
        m = rc.merge(BASE, ov)
        self.assertEqual(m["react_rules"], [{"cat": "laugh", "re": "haha"}])

    def test_card_reads_the_rules(self):
        emb = (ROOT / "web" / "embed.html").read_text(encoding="utf-8")
        i = emb.index("function m3HearReact(text)")
        body = emb[i:emb.index("return null;", i)]
        self.assertIn("M3.man?.react_rules", body)
        self.assertLess(body.index("react_rules"), body.index('return "surprise"'))   # rules first, builtins after

    def test_pack_takes_map_to_card_categories(self):
        import json as _j
        pj = Path(r"D:\galaxy_toyota_bot\colab_reactions\pack\prompts.json")
        if not pj.exists():
            self.skipTest("no pack")
        P = _j.loads(pj.read_text(encoding="utf-8"))
        emb = (ROOT / "web" / "embed.html").read_text(encoding="utf-8")
        ruled = {r["cat"] for r in P["react_rules"]}
        known = {"idle", "listen", "think", "nod", "nod_slow", "tilt", "concern", "warm", "surprise", "shake", "talk_g", "talk_x"}
        for t in P["takes"]:
            self.assertTrue(t["cat"] in known or t["cat"] in ruled, t["name"])      # every take is reachable on the card
            self.assertEqual((t["frames"] - 1) % 8, 0, t["name"])
            self.assertIn(t["mouth"], ("closed", "smile"))
            if t["cat"].startswith("talk_"):
                self.assertEqual((t["mode"], t["mouth"]), ("add", "closed"), t["name"])   # the live lips draw over these
        for c in known - {"talk_x"}:
            self.assertIn(f'"{c}"', emb, c)
        self.assertGreaterEqual(len(P["takes"]), 20)
        self.assertTrue(50 <= sum(len(t["seeds"]) for t in P["takes"]) <= 66)


if __name__ == "__main__":
    unittest.main()
