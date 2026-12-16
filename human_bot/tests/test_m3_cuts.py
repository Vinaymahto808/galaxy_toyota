"""Cut points in the motion-3D takes (2026-12-05, face/tools/m3_cuts_gt.py + embed.html M3_CUTS).

A take with "cutv" returns exactly to the photo pose at every time in its `cuts`; the card cuts such a take at its next
cut point when the wish changes (and hurries to it at <= 1.4x), ?cuts=0 ignores them, takes without cutv keep the old
rules. The manifest checks run on the new clip folder when it exists.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMBED = (ROOT / "web" / "embed.html").read_text(encoding="utf-8")
CUTS_DIR = ROOT.parent / "face" / "assets" / "prepared" / "clips_neha_lp_cuts"
LIP_JSON = ROOT.parent / "face" / "assets" / "path_b" / "mouths" / "mouths_lp.json"


def _fn_src(name: str) -> str:
    m = re.search(r"\n  function " + name + r"\(.*?\n  }\n", EMBED, re.S)
    assert m, name
    return m.group(0)


class CardCutLogic(unittest.TestCase):
    def test_switch_and_default(self):
        self.assertIn('const M3_CUTS = q.get("cuts") !== "0";', EMBED)
        self.assertIn("const m3Cuts = (c) => (c?.cutv && !M3_CUTS ? [] : c?.cuts || []);", EMBED)

    def test_cut_points_drive_the_switch(self):
        # the mid-clip cut uses m3Cuts (so ?cuts=0 really ignores cutv cut points), with the lead scaled by the rate
        self.assertIn("const leadT = cutTake ? lead * (v.playbackRate || 1) : lead, cl = m3Cuts(c), late = 1.5 / (M3.man.fps || 24);", EMBED)
        # a cut point counts only while the playhead is at it (after a stall it had jumped 6 frames past: eye flash)
        self.assertIn("const cutAt = cl.find((x) => M3.prevT < x - leadT && t >= x - leadT && t <= x + late);", EMBED)
        self.assertIn("cl.some((x) => M3.prevT < x && t >= x && t <= x + late)", EMBED)
        self.assertNotIn("const cutAt = (c.cuts || []).find(", EMBED)
        # a cutv take never runs the old to-the-end tail hurry; it hurries to its next cut point instead
        self.assertIn("const hurry = !cutTake && curFam === \"talk\"", EMBED)
        self.assertIn("m3CutPlan(c, t, true, M3_CUT_NEAR, M3_HURRY_MAX)", EMBED)
        self.assertIn("const rate = hurry ? M3.hurryRate : M3.cutRate ? M3.cutRate : smileTail ? 1.6 : 1;", EMBED)
        # differs is declared once, before the rate decision that needs it
        step = EMBED[EMBED.index("function m3Step()"):EMBED.index("function m3Frame()")]
        self.assertEqual(step.count("const differs ="), 1)
        self.assertLess(step.index("const differs ="), step.index("const rate ="))

    def test_lids_not_cleared_while_a_switch_is_pending(self):
        # the outgoing take stays on screen until m3Commit: its runtime lids are not wiped mid-blink at pend start
        tick = EMBED[EMBED.index("function eyesTick(now)"):]
        gate = tick[:tick.index("eyesDraw(0); } return; }")]
        self.assertNotIn("M3.pend", gate.split("if (!M3.on")[1])

    def test_no_ping_pong_between_talk_takes(self):
        # pilot audit 2026-12-05: a plain talk take serving a topic wish (m3Pick's variety fallback) counted as a
        # mismatch, so cut points swapped talk_a / talk_b every ~1.3 s at 1.4x. The take's own wish is remembered...
        self.assertIn("want !== c.cat && want !== \"talk\" && want !== M3.curWant", EMBED)
        self.assertIn("M3.curWant = M3.backWant;", EMBED)
        # ...and the hurry to a cut point is only for a family change (speech start / end, a reaction)
        self.assertIn("const cp = cutTake && differs && wantFam !== curFam && M3.backReady", EMBED)
        # an early (lead) cut never commits before the outgoing take holds its cut frame (audit: 3 frames early)
        self.assertIn("P.from.currentTime < P.holdAt - 0.02 && mt <= 0.1", EMBED)
        self.assertIn("if (P.parked && P.from.paused) return m3Commit();", EMBED)
        # a reused element never starts its next take at the previous take's hurry rate
        self.assertIn("if (nv.playbackRate !== 1) nv.playbackRate = 1;", EMBED)

    def test_body_track_from_the_take(self):
        self.assertIn("const b = M3.tracks[name]?.b || BODY.tr[name]?.b", EMBED)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_speaking_body_gain_only_amplifies_talk(self):
        body = _fn_src("bodyFollow")
        self.assertIn("m3BodyGain(M3.man?.clips?.[name]?.cat)", body)
        src = _fn_src("m3BodyGain")
        js = src + """
console.log(JSON.stringify({
  plain: m3BodyGain("talk"),
  topic: m3BodyGain("talk_urg"),
  idle: m3BodyGain("idle"),
  listening: m3BodyGain("listen")
}));"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), {"plain": 5, "topic": 5, "idle": 1, "listening": 1})

    def test_talking_sway_targets_only_the_body_plate(self):
        self.assertIn(".stage.m3d .bodyplate { animation:m3BodyIdle 4.6s ease-in-out infinite; }", EMBED)
        self.assertIn(".stage.m3d.talking .bodyplate { animation:m3BodyTalk 2.8s ease-in-out infinite; }", EMBED)
        self.assertIn("@keyframes m3BodyIdle {", EMBED)
        self.assertIn("translateY(-0.22%)", EMBED)
        self.assertIn("@keyframes m3BodyTalk {", EMBED)
        self.assertIn("translate(-0.55%,-0.12%) rotate(-0.45deg)", EMBED)
        reduced = EMBED[EMBED.index("@media (prefers-reduced-motion: reduce)"):]
        self.assertIn(".stage .bodyplate", reduced.split("}", 1)[0])

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_cut_plan_numbers(self):
        src = _fn_src("m3CutPlan")
        js = src + """
const c = { cutv: 2, dur: 5.0, cuts: [1.3333, 2.75, 4.1667] };
const out = {
  old: m3CutPlan({ dur: 5, cuts: [3.0] }, 1.0, true, 0.4, 1.4),
  off: m3CutPlan(c, 1.0, false, 0.4, 1.4),
  near: m3CutPlan(c, 1.0, true, 0.4, 1.4),
  far: m3CutPlan(c, 1.45, true, 0.4, 1.4),
  mid: m3CutPlan(c, 2.25, true, 0.4, 1.4),
  onCut: m3CutPlan(c, 2.74, true, 0.4, 1.4),
  last: m3CutPlan(c, 4.5, true, 0.4, 1.4),
};
console.log(JSON.stringify(out));"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        o = json.loads(r.stdout)
        self.assertIsNone(o["old"])                       # a take without cutv: the old rules
        self.assertIsNone(o["off"])                       # ?cuts=0
        self.assertAlmostEqual(o["near"]["target"], 1.3333)
        self.assertEqual(o["near"]["rate"], 1)            # 0.33 s away: no hurry
        self.assertAlmostEqual(o["far"]["target"], 2.75)
        self.assertEqual(o["far"]["rate"], 1.4)           # 1.3 s away: capped at 1.4x
        self.assertAlmostEqual(o["mid"]["rate"], 1.25, places=2)   # 0.5 s away: 0.5 / 0.4
        self.assertAlmostEqual(o["onCut"]["target"], 4.1667)       # within 20 ms of a cut: the next one
        self.assertAlmostEqual(o["last"]["target"], 5.0)           # after the last cut: the take's end


@unittest.skipUnless((CUTS_DIR / "motion3d.json").exists(), "no clips_neha_lp_cuts folder")
class CutTakes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.man = json.loads((CUTS_DIR / "motion3d.json").read_text(encoding="utf-8"))
        cls.cut = {k: v for k, v in cls.man["clips"].items() if v.get("cutv") == 2}
        cls.lip = json.loads(LIP_JSON.read_text(encoding="utf-8"))["grid"]["box"]

    def _pose_px(self, m, box):
        x, y, w, h = box
        pts = [(x, y), (x + w, y), (x, y + h), (x + w, y + h)]
        a, b, c, d, e, f = m
        return max(((a * px + c * py + e - px) ** 2 + (b * px + d * py + f - py) ** 2) ** 0.5 for px, py in pts)

    def test_cut_takes_present(self):
        self.assertGreaterEqual(len(self.cut), 4)
        for n, c in self.cut.items():
            self.assertTrue((CUTS_DIR / c["file"]).is_file(), n)
            self.assertTrue((CUTS_DIR / c["alpha"]).is_file(), n)
            self.assertTrue((CUTS_DIR / c["track"]).is_file(), n)

    def test_cut_spacing(self):
        for n, c in self.cut.items():
            cuts = c["cuts"]
            self.assertTrue(cuts, n)
            self.assertEqual(cuts, sorted(cuts), n)
            ts = [0.0] + cuts + [c["dur"]]
            gaps = [b - a for a, b in zip(ts, ts[1:])]
            self.assertGreaterEqual(min(gaps), 14 / 24 - 1e-3, n)      # >= 14 frames (m3_cuts_gt.plan_cuts)
            # talk takes every <= 1.5 s; idle / listen (baked blinks) <= 2.5 s
            self.assertLessEqual(max(gaps), (1.5 if c["cat"].startswith("talk") else 2.5) + 1e-6, (n, gaps))

    def test_cut_frames_are_the_photo_pose(self):
        lid = self.man["lids"]["box"]
        for n, c in self.cut.items():
            tr = json.loads((CUTS_DIR / c["track"]).read_text(encoding="utf-8"))
            self.assertEqual(len(tr["b"]), tr["frames"], n)           # its own lower-body track
            for t in c["cuts"]:
                i = round(t * tr["fps"])
                px = max(self._pose_px(tr["m"][i], self.lip), self._pose_px(tr["e"][i], lid))
                self.assertLessEqual(px, 0.5, (n, t, px))

    def test_overlay_lists_the_cut_takes(self):
        ov = json.loads((CUTS_DIR / "reactions.json").read_text(encoding="utf-8"))
        self.assertEqual(set(ov["clips"]), set(self.cut))
        self.assertEqual(ov["replace_cats"], [])


if __name__ == "__main__":
    unittest.main()
