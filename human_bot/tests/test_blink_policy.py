"""Blink budget of the Toyota card (embed.html blinkPolicy, blink pass 2026-12-05; face/halfbody/PROGRESS.md).

The policy is extracted from embed.html (between /*BLINKPOLICY*/ markers) and driven by node through a simulated
conversation: while speaking, candidate moments (pauses, stressed words) come every ~0.8-3 s as the phrase plan offers
them, and a filler fires when none comes; while quiet, the takes' own baked blinks come every ~2.5-3.3 s (listen / idle
takes) and are shown or held open by the policy. Checks the owner's targets: speaking ~14-18 / min, quiet ~10-15 / min,
no two blinks closer than 2.5 s (the double blink's second closure aside), none within 1.5 s after a baked one, slow
closures <= 20 %, jittered (not periodic) gaps."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EMBED = (ROOT / "web" / "embed.html").read_text(encoding="utf-8")
NODE = shutil.which("node")

SIM = r"""
/*POLICY*/
function rng(seed) { let s = seed >>> 0; return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; }; }
const out = [];
for (const seed of [1, 2, 3, 4, 5]) {
  const r = rng(seed * 7919);
  const P = blinkPolicy({ rate: 16, idle: 12, gap: 2.5, after: 1.5, emph: 0.18, dbl: 0.05 }, r);
  const ev = [];            // [t_ms, kind, speaking, baked]
  let now = 0, cand = [], nextCand = 0, nextBaked = 0, active = -1;
  const MIN = 60000, SEG = 10 * MIN;
  // alternate: 40 s speaking, 25 s quiet
  for (; now < SEG; now += 50) {
    const speaking = (now % 65000) < 40000;
    if (now < active) continue;   // a runtime blink is on screen
    if (speaking) {
      if (now >= nextCand) { cand.push({ t: now + 400, kind: r() < 0.45 ? "emph" : "blink" }); nextCand = now + 800 + r() * 2200; }
      cand = cand.filter((c) => c.t >= now - 80);
      if (P.due(now, true)) {
        const c = cand.find((c) => c.t <= now + 700);
        if (c && c.t <= now + 20) { cand.splice(cand.indexOf(c), 1); const f = P.fire(now, c.kind, false); ev.push([now, f.kind, 1, 0]); if (f.dbl) ev.push([now + f.dbl, "dbl", 1, 0]); active = now + 500; }
        else if (!c && now >= P.dueAt(true) + 350) { const f = P.fire(now, "blink", false); ev.push([now, f.kind, 1, 0]); if (f.dbl) ev.push([now + f.dbl, "dbl", 1, 0]); active = now + 500; }
      }
    } else {
      if (now >= nextBaked) {   // a baked blink of the listen / idle take starts now
        if (P.baked(now, false, true)) ev.push([now, "baked", 0, 1]);
        nextBaked = now + 2400 + r() * 900;
      } else if (P.due(now, false) && nextBaked - now > 1300 && now >= P.dueAt(false) + 1200) {
        const f = P.fire(now, r() < 0.25 ? "emph" : "blink", false); ev.push([now, f.kind, 0, 0]); active = now + 500;
      }
    }
  }
  out.push(ev);
}
console.log(JSON.stringify(out));
"""


def _policy_src() -> str:
    m = re.search(r"/\*BLINKPOLICY\*/(.*?)/\*/BLINKPOLICY\*/", EMBED, re.S)
    assert m, "blinkPolicy block missing from embed.html"
    return m.group(1)


@pytest.mark.skipif(not NODE, reason="node not on PATH")
def test_blink_budget_simulated():
    res = subprocess.run([NODE, "-e", SIM.replace("/*POLICY*/", _policy_src())], capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    for seed, ev in enumerate(json.loads(res.stdout)):
        main = [e for e in ev if e[1] != "dbl"]
        print(seed, "speaking/min", round(sum(1 for e in main if e[2]) / 6.25, 1), "quiet/min", round(sum(1 for e in main if not e[2]) / 3.75, 1),
              "emph", sum(1 for e in main if e[1] == "emph"), "of", len(main), "dbl", sum(1 for e in ev if e[1] == "dbl"))
        sp = [e for e in main if e[2]]
        qu = [e for e in main if not e[2]]
        # 10 min: 40 s of every 65 s speaking (~369 s speaking, ~231 s quiet)
        sp_min = sum(min(40000, max(0, 600000 - k * 65000)) for k in range(10)) / 60000
        qu_min = 10 - sp_min
        assert 14 <= len(sp) / sp_min <= 18, len(sp) / sp_min
        assert 10 <= len(qu) / qu_min <= 15, len(qu) / qu_min
        gaps = [b[0] - a[0] for a, b in zip(main, main[1:])]
        assert min(gaps) >= 2500, min(gaps)
        assert all(b[0] - a[0] >= 1500 for a, b in zip(main, main[1:]) if a[3])
        assert sum(1 for e in main if e[1] == "emph") / len(main) <= 0.2
        assert sum(1 for e in ev if e[1] == "dbl") <= 0.1 * len(main)
        # not periodic: the gaps spread (coefficient of variation well above a metronome's)
        mean = sum(gaps) / len(gaps)
        sd = (sum((g - mean) ** 2 for g in gaps) / len(gaps)) ** 0.5
        assert sd / mean > 0.15


def test_blink_wiring():
    # one budget for runtime and baked blinks, a baked one can be held open, tunable by URL and server env
    assert "blinks_lp.json" in EMBED and '_open.png")' in EMBED
    assert "BP.baked(now + " in EMBED and "BP.due(now, true)" in EMBED
    for k in ("blink\" + k", "q.get(\"unblink\")", "/*BLINK_DEFAULT*/\"\""):
        assert k in EMBED, k
    app = (ROOT / "server" / "app.py").read_text(encoding="utf-8")
    assert "HUMAN_BOT_BLINK" in app and "/*BLINK_DEFAULT*/" in app
    # the old free-running cadence (a blink every 2.5-4.5 s, 3.4 s fillers) is gone
    assert "u += 3.4" not in EMBED and "now + 2500 + Math.random() * 2000" not in EMBED
