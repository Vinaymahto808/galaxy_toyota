p='split_real.js'; s=open(p,encoding='utf8',newline='').read()
def r(a,b):
    global s
    assert s.count(a)==1,(s.count(a),a[:80]); s=s.replace(a,b)
r("let wasLive = false, v0 = 0, soft = 0,","const PIN = q.has(\"pin\") ? +q.get(\"pin\") : 0.93, pin = { h: 0, t: 0, at: 0, a: [0, 0, 0, 0, 0, 0] }, sf = [0, 0, 0, 0, 0, 0];   // ?pin=0 old\n  let wasLive = false, v0 = 0, soft = 0,")
r("baseV.map((b, k) => b * (1 - soft) + Q.v[k] + M.v[k])","baseV.map((b, k) => b * (1 - sf[k]) + Q.v[k] + M.v[k])")
r("if (soft) for (let k = 0; k < 6; k++) c[k] -= soft * base[k];","""if (soft) for (let k = 0; k < 6; k++) c[k] -= soft * base[k];
    /* 2026-12-16 owner "no up-down at the start of an answer": a filmed answer lifts her head 15-29 px with its first words. Its height is pinned to the pose at the
       cut until ~0.5 s after her first sound and goes over into the filmed movement by ~1.6 s. Lips, side movement and tilt stay as filmed. The same when a live
       answer starts while she is still in the pose of a cut filmed one. */
    if (chg) { const a = /^a\\d+$/.test(name), st = !!steady(name); if (a && (other || f < lastF0 - 9) || st && live && pin.h <= 0 && Math.abs(shown[1]) > 3) { pin.h = PIN; pin.t = 0; pin.at = now; pin.a = shown.slice(); pin.a[1] = Math.max(-28, Math.min(10, shown[1])); } else if (!a && !(st && live)) pin.h = 0; }
    if (pin.h > 0) { if (!pin.t && !heldEl && (x.o > 0.06 || now - pin.at > 700)) pin.t = now; if (heldEl && pin.t) pin.t += dt * 1000; if (R.slow && pin.t) pin.t -= dt * 2000;
      pin.h = pin.t ? PIN * (1 - sm((now - pin.t - 550) / 1150)) : PIN; if (pin.h > 0) R.keep = Math.max(R.keep, now + 200); for (const k of [1, 5]) c[k] += pin.h * (pin.a[k] - base[k]); }
    for (let k = 0; k < 6; k++) sf[k] = Math.max(soft, k === 1 || k === 5 ? pin.h : 0);""")
r("shownV[k] - baseV[k] * (1 - soft) - M.v[k]","shownV[k] - baseV[k] * (1 - sf[k]) - M.v[k]")
r("heldEl ? Math.max(-25, Math.min(25, -0.45 * base[k])) : 0, heldEl ? 4","heldEl ? Math.max(-25, Math.min(25, -0.45 * base[k] * (1 - sf[k]))) : 0, heldEl ? 4")
r("const dr = eyes(now, dt, el && !nu ? name : n, f, live);","const lastF0 = lastF, dr = eyes(now, dt, el && !nu ? name : n, f, live);")
r("Q.x.fill(0); Q.v.fill(0); R.pose.fill(0);","pin.h = 0; sf.fill(0); Q.x.fill(0); Q.v.fill(0); R.pose.fill(0);")
open(p,'w',encoding='utf8',newline='').write(s)
