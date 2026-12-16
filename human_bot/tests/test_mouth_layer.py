"""Mouth pass 2026-12-01 (owner: "lips blurry while they change, you can see the mouth switch, voice and lips a bit
out of time"). Guards the measured fixes in embed.html: the lip cell is resampled once on its own device-pixel canvas,
the speech row's cells are cut first and a missing cell is replaced from the same row, the jaw is a spring, a spread /
round row change goes through a nearly shut jaw, and the moving head has no second (asymmetry) lip draw."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

EMBED = (Path(__file__).resolve().parents[1] / "web" / "embed.html").read_text(encoding="utf-8")
WIDGET = (Path(__file__).resolve().parents[1] / "web" / "widget.js").read_text(encoding="utf-8")
NODE = shutil.which("node")


class LipLayer(unittest.TestCase):
    def test_own_canvas_at_device_pixels(self):
        self.assertIn('cv.className = "liplayer"', EMBED)
        self.assertIn("const bw = Math.round(W * dpr), bh = Math.round(H * dpr);", EMBED)
        # no CSS scaling on the layer: object-fit / transform are applied in the draw transform instead
        css = re.search(r"\.stage canvas\.liplayer \{([^}]*)\}", EMBED).group(1)
        self.assertNotIn("transform", css)
        self.assertNotIn("object-fit", css)
        self.assertIn("LIPL.geo = [dpr * k * s,", EMBED)

    def test_puppet_canvas_skips_lips_when_layer_is_used(self):
        self.assertIn("if (gridOn && !lipUse) m3Lips(", EMBED)
        self.assertIn("lipLayerDraw(lipUse && gridOn);", EMBED)
        self.assertIn('LIPL = { on: q.get("liplayer") !== "0"', EMBED)


class FaceV2Widget(unittest.TestCase):
    def test_widget_defaults_to_full_face_with_legacy_opt_out(self):
        self.assertIn("var FACE_V2 = true;", WIDGET)
        self.assertIn('if (face === "v1" || (!face && dataFace === "v1")) FACE_V2 = false;', WIDGET)
        self.assertIn("if (FACE_V2) p.set(\"face\", \"v2\");", WIDGET)
        self.assertIn('var srcs = FACE_V2 ? ["/avatar_clips/bubble_v2.webm?set=neha_lp", "/avatar_bubble_v2.mp4", "/avatar_bubble.mp4"] : ["/avatar_bubble.mp4"]', WIDGET)

    def test_face_v2_preserves_server_selected_live_avatar(self):
        self.assertIn('if (clips !== "neha" && clips !== "did") { s.delete("clips"); ch = true; }', EMBED)


class Cells(unittest.TestCase):
    def test_speech_row_first_and_same_row_fallback(self):
        self.assertIn("for (const r of [rowOf(LP_ROW), rowOf(-0.95)])", EMBED)
        self.assertIn("Math.abs(a - ci) + Math.abs(b - ri) * 100", EMBED)
        self.assertNotIn("Math.abs(a - ci) * 4 + Math.abs(b - ri)", EMBED)

    def test_no_asymmetry_double_draw_on_moving_head(self):
        self.assertIn("const side = M3.on ? 0 : PUP.asym || 0", EMBED)


class Jaw(unittest.TestCase):
    def test_spring_and_row_dip(self):
        self.assertIn("LIP.o = to + (x0 + c * t) * e; LIP.v = (v0 - wn * c * t) * e;", EMBED)
        self.assertIn("const rowCut = rowWant && (LIP.o <= LIP_ROW_CUT_O || now - LIP.dipAt > 90);", EMBED)
        m = re.search(r"LIP_W_UP = (\d+) \* LIP_JAWK, LIP_W_DN = (\d+) \* LIP_JAWK", EMBED)
        self.assertTrue(m and 30 <= int(m.group(2)) <= int(m.group(1)) <= 80)


@unittest.skipUnless(NODE, "node not on PATH")
class LiveRoundness(unittest.TestCase):
    def test_s2s_round_shape_transitions_within_120ms_at_20ms_updates(self):
        helper = re.search(r"/\*S2SROUNDNESS\*/(.*?)/\*/S2SROUNDNESS\*/", EMBED, re.S)
        self.assertIsNotNone(helper, "live S2S roundness helper missing")
        self.assertIn("updateLiveRoundness(width, PUP, tNow);", EMBED)
        sim = r"""
/*HELPER*/
const state = { width: 1, rnd: false, rndAt: 0 };
let changedAt = null;
const transitions = [];
for (let now = 20; now <= 120; now += 20) {
  const before = state.rnd;
  updateLiveRoundness(now === 120 ? 1 : -1, state, now);
  if (state.rnd && changedAt === null) changedAt = now;
  if (state.rnd !== before) transitions.push(now);
}
for (let now = 140; now <= 180; now += 20) {
  const before = state.rnd;
  updateLiveRoundness(-1, state, now);
  if (state.rnd !== before) transitions.push(now);
}
console.log(JSON.stringify({ changedAt, rnd: state.rnd, transitions }));
"""
        res = subprocess.run([NODE, "-e", sim.replace("/*HELPER*/", helper.group(1))],
                             capture_output=True, text=True, timeout=10)
        self.assertEqual(res.returncode, 0, res.stderr)
        result = json.loads(res.stdout)
        self.assertTrue(result["rnd"])
        self.assertLessEqual(result["changedAt"], 120)
        self.assertEqual(result["transitions"], [result["changedAt"]])


if __name__ == "__main__":
    unittest.main()
