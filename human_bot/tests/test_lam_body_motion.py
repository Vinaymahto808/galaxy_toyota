import json
import shutil
import subprocess
import unittest
from pathlib import Path


SOURCE = (Path(__file__).resolve().parents[1] / "web" / "lam_stage.js").read_text(encoding="utf-8")


def _function_source(name):
    start = SOURCE.index(f"function {name}(")
    opening = SOURCE.index("{", start)
    depth = 0
    for index in range(opening, len(SOURCE)):
        if SOURCE[index] == "{":
            depth += 1
        elif SOURCE[index] == "}":
            depth -= 1
            if depth == 0:
                return SOURCE[start:index + 1]
    raise AssertionError(f"Unclosed function: {name}")


class LamBodyMotionTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_talking_body_motion_is_visible_and_stronger_than_idle(self):
        body_motion = _function_source("bodyMotion")
        script = r"""
const F = { body: true };
const S = { level: 0, t0: 0 };
const BM = { amp: 0, lvl: 0, last: 0 };
const node = { clientHeight: 620, style: {} };
""" + body_motion + r"""
function measure(amp, lvl, speaking) {
  let maxRotation = 0, maxBob = 0;
  for (let ms = 0; ms <= 8000; ms += 25) {
    BM.amp = amp; BM.lvl = lvl; BM.last = ms; S.level = lvl;
    bodyMotion(ms, speaking);
    const values = node.style.transform.match(/translate\(0px,\s*(-?[\d.]+)px\) rotate\((-?[\d.]+)deg\)/);
    if (!values) throw new Error("Body transform was not produced");
    maxBob = Math.max(maxBob, Math.abs(Number(values[1])));
    maxRotation = Math.max(maxRotation, Math.abs(Number(values[2])));
  }
  return { maxRotation, maxBob };
}
console.log(JSON.stringify({ idle: measure(0, 0, false), talking: measure(1, 1, true) }));
"""
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        motion = json.loads(result.stdout)
        self.assertGreater(motion["idle"]["maxRotation"], 0.6)
        self.assertGreater(motion["talking"]["maxRotation"], 1.5)
        self.assertGreater(motion["talking"]["maxBob"], 10)
        self.assertGreater(motion["talking"]["maxBob"], motion["idle"]["maxBob"] * 1.7)


if __name__ == "__main__":
    unittest.main()
