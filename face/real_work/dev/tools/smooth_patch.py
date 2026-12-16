def load(a): return open(a,encoding='utf8',newline='').read()
def rep(s,a,b,n=1):
    assert s.count(a)==n,(s.count(a),a[:100]); return s.replace(a,b)
# ---------------- split_real_smooth.js
s=load('split_real_fast.js')
R=lambda a,b,n=1: globals().__setitem__('s',rep(s,a,b,n))
R("  const cv = document.createElement(\"canvas\"); cv.className = \"hg hgr on\";","""  /* 2026-12-16 owner "reactions smoother and more real". Each has its own switch: ?body=0 collar, shoulders and hair follow the head, breath; ?blink=0 one clock for
     filmed and drawn blinks; ?hold=0 head movement by phrases with small rests (the looks: split_expr.js); ?mouth=0 calmer mouth (lips.js). */
  const on = (k) => q.get(k) !== "0", BODY = on("body"), BLINK1 = on("blink"), CALM = on("hold");
  const cv = document.createElement("canvas"); cv.className = "hg hgr on";""")
# 1 body: only in the vertex shader
R("uniform vec4 c0,c1,e0,e1,far;uniform vec2 yw;","uniform vec4 c0,c1,e0,e1,far,bd;uniform vec2 yw;")
R("gl_Position=vec4(p.x/320.-1.,1.-p.y/446.,0.,1.);}`;","""
  float sx=abs(a.x-318.),b=max(smoothstep(400.,570.,a.y),smoothstep(95.,165.,sx)*smoothstep(250.,470.,a.y))*(1.-smoothstep(760.,884.,a.y)),ed=smoothstep(0.,48.,min(a.x,640.-a.x));vec2 bw=vec2(b*ed,b);p+=bw*bd.xy;fo+=bw*bd.zw;
  gl_Position=vec4(p.x/320.-1.,1.-p.y/446.,0.,1.);}`;""")
R('"far", "yw",','"far", "bd", "yw",')
R("let wasLive = false, v0 = 0,","const BD = { x: [0, 0], y: [0, 0], px: 0, py: 0, ox: 0, oy: 0, t: 0 };   // body: spring x, y | shown | shown in the picture before a change\n  let wasLive = false, v0 = 0,")
R("gl.uniform2f(U.yw, M.y, dCtl ? dCtl.y : 0);","gl.uniform2f(U.yw, M.y, dCtl ? dCtl.y : 0); gl.uniform4f(U.bd, BD.px, BD.py, BD.ox, BD.oy);")
R("    paint(dt, jaw * (LP.jaw === undefined","""    if (chg) { BD.ox = BD.px; BD.oy = BD.py; }
    if (BODY) {   // 15 % of her head's way sideways, 12 % up and down, ~0.2 s behind; in a filmed take her body moves by itself
      const own = live && steady(name) && !heldEl; BD.x = spring(BD.x[0], BD.x[1], own ? lm(c[0] * 0.15, 3) : 0, 10, dt); BD.y = spring(BD.y[0], BD.y[1], own ? lm(c[1] * 0.12, 3) : 0, 10, dt);
      BD.t += dt; BD.px = BD.x[0]; BD.py = BD.y[0] - R.g * 0.5 * (1 - Math.cos((2 * Math.PI * BD.t) / 4)); }   // breath: 1 px, 4 s
    paint(dt, jaw * (LP.jaw === undefined""")
R("z = Math.max(z, Math.abs(c[6]) * 10);","z = Math.max(z, Math.abs(c[6]) * 10, Math.abs(BD.px), Math.abs(BD.py));")
R("pin.h = 0; sf.fill(0);","pin.h = 0; sf.fill(0); BD.x = [0, 0]; BD.y = [0, 0]; BD.px = BD.py = BD.ox = BD.oy = BD.t = 0; M.lx.fill(0); M.lv.fill(0); M.run = 1;")
# 4 head by phrases
R("x: new Float32Array(7), v: new Float32Array(7), since: 0,","x: new Float32Array(7), v: new Float32Array(7), lx: new Float32Array(7), lv: new Float32Array(7), run: 1, rest: 0, since: 0,")
R("M.next = now + 1500 + 1500 * Math.random();","M.next = now + (CALM ? 3000 + 1800 * Math.random() : 1500 + 1500 * Math.random());")
R("if (loud && M.was > 220 && age > 300) match","if (loud && M.was > (CALM ? 320 : 220) && age > (CALM ? 900 : 300)) match")
R("else if (R.phrase !== M.ph && age > 900) match","else if (R.phrase !== M.ph && age > (CALM ? 1500 : 900)) match")
R("M.at = Math.min(endAt[Math.floor(s0)] - 1.01, s0 + dt * 25);","""if (CALM) { if (R.phrase !== M.lp) { M.lp = R.phrase; M.rest = now + 300; } M.run += ((M.quiet > 180 || now < M.rest ? 0 : 1) - M.run) * Math.min(1, dt / 0.12); }   // a small rest where a phrase ends
      M.at = Math.min(endAt[Math.floor(s0)] - 1.01, s0 + dt * 25 * (CALM ? 0.85 * M.run : 1));""")
R("M.x[k] = x; }\n      [M.yo","M.x[k] = x; }\n      [M.yo")
i=s.index("  function tick(now, dt, x) {"); h,t=s[:i],s[i:]
def T(a,b,n=1):
    global t; t=rep(t,a,b,n)
T("live, film);\n","""live, film);
    if (CALM) for (let k = 0; k < 7; k++) [M.lx[k], M.lv[k]] = spring(M.lx[k], M.lv[k], M.x[k], live ? 7.5 : 14, dt); const mx = CALM ? M.lx : M.x, mv = CALM ? M.lv : M.v;   // the quick to and fro is taken out, the slow way stays
""")
T("+ Q.v[k] + M.v[k])","+ Q.v[k] + mv[k])"); T("c[k] = M.x[k] * calm;","c[k] = mx[k] * calm;"); T("- M.v[k]));","- mv[k]));"); T("Math.abs(M.v[k]) * 0.05","Math.abs(mv[k]) * 0.05"); T("chg ? bodyM : M.x[6]","chg ? bodyM : mx[6]"); T("Math.abs(M.x[1]) < 1.5) v0","Math.abs(mx[1]) < 1.5) v0")
s=h+t
# 3 blinks: one clock
R("function eyes(now, dt, n, f, live) {\n","""const LIDS = (n, f) => { const L = D.lids[n]; let g = 1e9; if (L) for (const [a, b] of L) if (f >= a && f - b < g) g = Math.max(0, f - b); return g * 40; };   // ms since the last filmed blink of this clip ended
  function eyes(now, dt, n, f, live) {
    if (BLINK1) { if (!live) { const g = LIDS(n, f); if (g < 1800) E.t = Math.max(E.t, now - g - 300); E.next = 0; } else if (!E.next) { const g = LIDS(n, f); if (g < 1800) E.t = Math.max(E.t, now - g - 300); E.next = Math.max(now + 1300 + 1500 * Math.random(), E.t + 2300); } }
""")
R("now - E.t > 1900 && Math.random() < 0.5)","now - E.t > (BLINK1 ? 2300 : 1900) && Math.random() < 0.5 && (!BLINK1 || v0 > 0 && now - v0 > 900))")
R("if (live && now - E.t > 1500) { if (steady(name)) blink(now);","if (BLINK1 ? live && !steady(name) : live && now - E.t > 1500) { if (!BLINK1 && steady(name)) blink(now);")
R("E.next = now + 1900 + 2600 * Math.random(); }","E.next = now + (BLINK1 ? 2300 : 1900) + 2600 * Math.random(); }")
open('split_real_smooth.js','w',encoding='utf8',newline='').write(s)
# ---------------- split_expr_smooth.js, from the LIVE file (it has the insurance rules)
s=load('../../../human_bot/web/split_expr.js')
R("  const arr = new Float32Array(12); const X = {};","""  /* 2026-12-16 owner "looks do not hold": ease in ~0.35 s, stay for the phrase (at least 0.9 s), ease out ~0.6 s; the light brow beats are softer. ?hold=0 as before */
  const HOLD = q.get("hold") !== "0", SLOW = { inner: 1, brow: 1, furrow: 1, brow1: 1, wide: 1, squint: 1, up: 1, down: 1 }, held = {};
  const keep = (n, t, now) => { const h = (held[n] ||= { t: 0, at: 0, ph: -1 }); if ((t * h.t >= 0 && Math.abs(t) >= Math.abs(h.t) * 0.98) || (now - h.at > 900 && (W.i !== h.ph || now - h.at > 2600))) { if (Math.abs(t - h.t) > 0.02) { h.at = now; h.ph = W.i; } h.t = t; } return h.t; };
  const arr = new Float32Array(12); const X = {};""")
R("b = env(u, 150, 430) * a,","b = (HOLD ? env(u, 280, 600) : env(u, 150, 430)) * a,")
R("let t = (e[n] || 0) * w * (xb ? 0.2 : 1);","let t = (e[n] || 0) * w * (xb ? (HOLD && SLOW[n] ? 0.35 : 0.2) : 1); if (HOLD && SLOW[n]) t = sp ? keep(n, t, now) : (held[n] = null, t);")
R(": sp ? 5.5 : Math.abs(t)",": HOLD && SLOW[n] ? (Math.abs(t) > Math.abs(M[n][0]) ? 9.5 : 5.6) : sp ? 5.5 : Math.abs(t)")
open('split_expr_smooth.js','w',encoding='utf8',newline='').write(s)
