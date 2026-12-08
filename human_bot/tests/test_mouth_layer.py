"""Mouth pass 2026-12-01 (owner: "lips blurry while they change, you can see the mouth switch, voice and lips a bit
out of time"). Guards the measured fixes in embed.html: the lip cell is resampled once on its own device-pixel canvas,
the speech row's cells are cut first and a missing cell is replaced from the same row, the jaw is a spring, a spread /
round row change goes through a nearly shut jaw, and the moving head has no second (asymmetry) lip draw."""
import re
import unittest
from pathlib import Path

EMBED = (Path(__file__).resolve().parents[1] / "web" / "embed.html").read_text(encoding="utf-8")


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


if __name__ == "__main__":
    unittest.main()
