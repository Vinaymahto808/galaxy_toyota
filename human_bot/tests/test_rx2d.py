"""rx2d pass (2026-12-07): extra takes for the 2D Neha card (face/tools/m3_rx2d_gt.py -> clips_neha_rx2d overlay) and the
card's rx2d switch (embed.html M3_RX2D). The overlay checks run when the folder exists."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMBED = (ROOT / "web" / "embed.html").read_text(encoding="utf-8")
RX = ROOT.parent / "face" / "assets" / "prepared" / "clips_neha_rx2d"
CUTS = ROOT.parent / "face" / "assets" / "prepared" / "clips_neha_lp_cuts"


class CardSwitch(unittest.TestCase):
    def test_switch_defined_before_init_and_filters_manifest(self):
        m = re.search(r"const M3_RX2D = (.+?);", EMBED)
        self.assertTrue(m)
        self.assertIn('q.get("rx2d")', m.group(1))
        self.assertLess(EMBED.index("const M3_RX2D ="), EMBED.index("async function m3Init()"))
        self.assertIn("if (!M3_RX2D) for (const [k, c] of Object.entries(man.clips)) if (c?.rx2d) delete man.clips[k];", EMBED)
        # default on; the behaviour (acks on pauses, faster acks, smiling listen, listen_e onset) only with the takes
        self.assertIn('const M3_RX2D = q.get("rx2d") !== "0";', EMBED)
        self.assertIn("M3.rx2d = Object.values(man.clips).some((c) => c?.rx2d);", EMBED)
        self.assertNotRegex(EMBED, r"M3_RX2D (\?|&&)")

    def test_listen_s_is_rest_and_falls_back(self):
        self.assertIn('cat === "idle" || cat === "listen" || cat === "listen_s" ? "rest"', EMBED)
        self.assertIn('cat === "listen_s" ? m3Pick("listen") : null', EMBED)
        # smiling listen take only after a smile line, never over a serious turn / bad news
        self.assertIn("M3.rx2d && performance.now() - (M3.smileAt || -1e9) < 20000 && !M3.turnSerious && !M3.turnConcern && !PUP.turnMood", EMBED)
        self.assertIn("M3.smileAt = 0;", EMBED)

    def test_lazy_prefetch(self):
        self.assertIn("if (!M3.greetDone) { qi = q2.findIndex((x) => !m3Clip(x)?.rx2d);", EMBED)
        self.assertIn("key.get(n) >= 4 || m3Clip(n)?.rx2d", EMBED)

    def test_small_acks_while_hearing(self):
        self.assertIn('if (cat === "nod" && (HEAR.on || performance.now() - (HEAR.offAt || -1e9) < 2000))', EMBED)
        self.assertIn('if (M3.rx2d && M3.on && kind === "pause"', EMBED)
        # onset: listen_e (cut points) so the acks can follow
        self.assertIn('M3.rx2d && M3.cached.has("listen_e") && ["listen_e"]', EMBED)


@unittest.skipUnless((RX / "reactions.json").is_file(), "rx2d overlay not built")
class Overlay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ov = json.loads((RX / "reactions.json").read_text(encoding="utf-8"))
        cls.cuts = json.loads((CUTS / "reactions.json").read_text(encoding="utf-8"))

    def test_superset_of_cut_overlay(self):
        for k, v in self.cuts["clips"].items():
            self.assertIn(k, self.ov["clips"])
            self.assertEqual(self.ov["clips"][k]["kb"], v["kb"])
            self.assertEqual((RX / v["file"]).stat().st_size, (CUTS / v["file"]).stat().st_size)

    def test_new_takes_complete(self):
        new = {k: v for k, v in self.ov["clips"].items() if v.get("rx2d")}
        self.assertGreaterEqual(len(new), 15)
        for k, v in new.items():
            for f in ("file", "alpha", "track"):
                self.assertTrue((RX / v[f]).is_file(), (k, f))
            tr = json.loads((RX / v["track"]).read_text(encoding="utf-8"))
            self.assertEqual(len(tr["m"]), tr["frames"])
            self.assertEqual(len(tr["b"]), tr["frames"])
            # first / last frame are the photo: identity lip affine
            for m in (tr["m"][0], tr["m"][-1]):
                self.assertAlmostEqual(m[0], 1, places=2); self.assertAlmostEqual(m[3], 1, places=2)
                self.assertLess(abs(m[4]) + abs(m[5]), 1.0)
            if v.get("cutv"):
                fps = tr["fps"]
                for c in v["cuts"]:
                    m = tr["m"][round(c * fps)]
                    self.assertLess(abs(m[4]) + abs(m[5]) + abs(m[0] - 1) * 600, 1.0, (k, c))

    def test_listen_s_and_cut_takes(self):
        cats = {v["cat"] for v in self.ov["clips"].values() if v.get("rx2d")}
        self.assertIn("listen_s", cats)
        for k, v in self.ov["clips"].items():
            if v.get("rx2d") and (v["cat"].startswith("talk") or v["cat"] in ("idle", "listen", "listen_s")):
                self.assertEqual(v.get("cutv"), 2, k)
                self.assertGreaterEqual(len(v["cuts"]), 1, k)

    def test_active(self):
        self.assertTrue((RX / "ACTIVE").is_file())


if __name__ == "__main__":
    unittest.main()
