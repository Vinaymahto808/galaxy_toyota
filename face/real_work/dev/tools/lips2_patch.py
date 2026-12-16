import sys
D='D:/galaxy_toyota_bot/face/real_work/dev/'
def patch(src,dst,R):
    s=open(D+src,encoding='utf8',newline='').read(); crlf='\r\n' in s; s=s.replace('\r\n','\n')
    for a,b in R: assert s.count(a)==1,(dst,s.count(a),a[:100]); s=s.replace(a,b)
    open(D+dst,'w',encoding='utf8',newline='').write(s.replace('\n','\r\n') if crlf else s); print(dst,'ok')
# ---------------------------------------------------------------- the engine: what is SHOWN goes from shape to shape, never a blend of two
patch('tools/lips_smooth.v1.js','lips_smooth.js',[
("  const api = { make, load };","""  const api = { make, load };"""),
("    const show = (j) => { shown = st.cell = j;","""    /* 2026-12-16 owner "the face response while speaking is not right": the live mouth was faded in over the closed lips of the clip while it was already open (two mouths at once).
       Now the closed mouth that equals the clip's lips comes first, then the shown mouth goes through her real mouths in between to the wanted one in PATH ms; the same way back
       before it is taken off. root.__hhMouth (GT): mode free = the voice, rest / film = cell GT.cell; snap = start from this cell at once; done = arrived. ?lipin=0 as before. */
    const GT = IN ? root.__hhMouth ||= { mode: "free", cell: 1, snap: -1, done: true, shown: 0 } : null, PATH = 100; let tgt = 0, from = 0, t0 = -1e9, mode = "free", cold = false, shutAt = -1, freeAt = -1e9;
    if (GT) { GT.gap = shape.gap; GT.n = nc;
      GT.step = (want, a, dt, own) => {   // split_hg.js, every frame: how far the live mouth lies on the clip (0..1)
        if (want) { if (a <= 0) GT.snap = own; a = Math.min(1, a + dt / 0.03); GT.mode = a >= 1 ? "free" : "rest"; } else if (GT.mode !== "rest") { GT.mode = "rest"; GT.done = false; } else if (a > 0 && (a < 1 || GT.done)) a = Math.max(0, a - dt / 0.04);
        GT.cell = own; return a; }; }
    const aim = (j) => { tgt = j; if (!GT) show(j); return j; };
    function put(now) {
      if (!GT) return; if (GT.snap >= 0) { show(from = GT.snap); GT.snap = -1; mode = ""; } if (GT.mode !== mode) { mode = GT.mode; from = shown; t0 = now; cold = mode === "free"; }
      let goal = mode === "free" ? tgt : GT.cell; const sh = M.closed[shown] && mode === "free"; if (!sh) shutAt = -1; else if (shutAt < 0) shutAt = now; else if (now - shutAt > 200) cold = true;   // after a pause she opens the same way
      if (cold && M.closed[goal] && M.closed[shown]) { t0 = now; from = goal = shown; }
      const u = Math.min(1, (now - t0 + 16) / PATH); if (u >= 1) { if (cold && !M.closed[goal]) cold = false; show(goal); } else { let b = goal, bc = 1e9; const gp = shape.gap[from] + (shape.gap[goal] - shape.gap[from]) * u, wd = shape.width[from] + (shape.width[goal] - shape.width[from]) * u; for (let i = 0; i < nc; i++) { const e = (1 - u) * D2[i * nc + from] + u * D2[i * nc + goal] + 0.25 * (shape.gap[i] - gp) ** 2 + 0.06 * (shape.width[i] - wd) ** 2; if (e < bc) { bc = e; b = i; } } show(b); }
      GT.done = u >= 1; GT.shown = shown; GT.at = now; }
    const show = (j) => { shown = st.cell = j;"""),
("if (!shown) { closeAt = now; return; } if (now - closeAt < 40) return;","if (!tgt) { closeAt = now; return; } if (now - closeAt < 40) return;"),
("const e = D2[j * nc] + 0.8 * D2[j * nc + shown]; if (j !== shown && e < bc)","const e = D2[j * nc] + 0.8 * D2[j * nc + tgt]; if (j !== tgt && e < bc)"),
("show(D2[b * nc] < D2[shown * nc] ? b : 0); S.cell = shown;","aim(D2[b * nc] < D2[tgt * nc] ? b : 0); S.cell = tgt;"),
("    function hear(an, now, delay) {\n      if (!an) { if (src) { src = null; S = Object.assign(fresh(), { cell: shown }); } return shut(now); }","    function hear(an, now, delay) { listen(an, now, delay); put(now); }\n    function listen(an, now, delay) {\n      if (!an) { if (src) { src = null; S = Object.assign(fresh(), { cell: tgt }); } return shut(now); }"),
("src = an; S = Object.assign(fresh(), { cell: shown }); own = an;","src = an; S = Object.assign(fresh(), { cell: tgt }); own = an;"),
("step(S, buf, Math.round(buf.length - FN - (t - next) * sr), k); show(S.cell); closeAt = now;","step(S, buf, Math.round(buf.length - FN - (t - next) * sr), k); aim(S.cell); closeAt = now;"),
("if (i < 0 || i >= tr.cells.length) return shut(now); show(tr.cells[i]); closeAt = now; }","if (i < 0 || i >= tr.cells.length) shut(now); else { aim(tr.cells[i]); closeAt = now; } put(now); }"),
("  const FN = 1024, HOP = 0.02;","  const IN = !(typeof location !== \"undefined\" && /[?&]lipin=0(&|$)/.test(location.search));\n  const FN = 1024, HOP = 0.02;"),
])
# const show is used by aim before its line only at run time
# ---------------------------------------------------------------- split_hg: alpha and shape go hand in hand
patch('split_hg.js','split_hg_smooth.js',[
("T.a = Math.max(0, Math.min(1, T.a + (want ? dt / 0.07 : -dt / (p || (S.R && S.R.on) ? 0.12 : 0.03))));",
 """const GT = S.lips !== oldLips && !S.lipErr && window.__hhMouth, fm = S.R && S.R.fm ? S.R.fm(now, v) : null;
    if (GT && GT.step) { const a0 = T.a; T.a = GT.step(want, T.a, dt, fm ? fm.own : 1); if (fm && !fm.idle) { if (fm.snap >= 0) GT.snap = fm.snap; else if (want && a0 <= 0) GT.snap = -1; if (fm.mode) { GT.mode = fm.mode; GT.cell = fm.cell; } } }   // 2026-12-16: never two lip shapes on top of each other (lips.js)
    else T.a = Math.max(0, Math.min(1, T.a + (want ? dt / 0.07 : -dt / (p || (S.R && S.R.on) ? 0.12 : 0.03))));"""),
("  setInterval(() => {\n    const now = performance.now(), sp = B.classList.contains(\"speaking\");\n    if (stage","  const beat = () => {\n    const now = performance.now(), sp = B.classList.contains(\"speaking\");\n    if (stage"),
("    if (NOD && S.hear && now - S.hear > 700 && now > S.next) once(\"listen1\");            // the customer is talking: she nods along\n  }, 80);","    if (NOD && S.hear && now - S.hear > 700 && now > S.next) once(\"listen1\");            // the customer is talking: she nods along\n  };\n  setInterval(beat, 80); let spk = false; new MutationObserver(() => { const s = B.classList.contains(\"speaking\"); if (s && !spk && q.get(\"lipin\") !== \"0\") setTimeout(beat, 0); spk = s; }).observe(B, { attributes: true, attributeFilter: [\"class\"] });   // her closed live mouth lies ready before the first sound"),
("const lk = T.a > 0 || T.on || S.hold ? paintLips(o, w, now) : \"\";","const lk = T.a > 0 || T.on || S.hold || fm && !fm.idle ? paintLips(o, w, now) : \"\";"),
])
# ---------------------------------------------------------------- split_real: the mouth over a change into / out of a filmed clip
patch('tools/split_real_smooth.v1.js','split_real_smooth.js',[
("  const BD = { x: [0, 0],","""  /* 2026-12-16 one mouth during a change: into and out of her filmed talking clips old and new lips were dissolved. hg_mouthof.json tells for every filmed picture which of her
     live mouths it equals (and where it sits). At the change that mouth is laid on, goes through the mouths in between to the one of the new clip (or shuts), and is taken off
     at the picture that fits best. Cut in a filmed answer (hold): the same, then shut. Both clips shut, file missing or ?lipin=0: as before. */
  let MO = null; const FM = { a: 0, t: 0, rel: 0, film: false, hold: false, snap: -1, x: 0, y: 0, n: 0 }, GTM = () => { const G = window.__hhMouth; return MO && G && G.step && S.lips && S.lips.dbg && !S.lipErr && G.n === MO.n ? G : null; };
  const MC = {}, cellOf = (n, f) => { const s = MO && MO.t[n]; if (!s) return null; const a = (MC[n] ||= b64(s)), i = Math.max(0, Math.min(a.length / 4 - 1, f)) * 4; return [a[i], a[i + 1] - 32, a[i + 2] - 32, a[i + 3]]; };
  const shutAt4 = (n, f, G) => { for (let i = 0; i < 9; i++) { const c = cellOf(n, f + i); if (c && G.gap[c[0]] > 3) return false; } return true; };
  function cover(now, n0, f0, n1, f1, hold) {   // clip n0 at f0 -> clip n1 at f1
    const G = GTM(), a = G && cellOf(n0, f0); if (!a || !hold && !cellOf(n1, f1)) return; const film = !steady(n1); if (!hold && steady(n0) && !film) return; if (FM.a <= 0 && !hold && !(T.a > 0 && steady(n0)) && G.gap[a[0]] <= 3 && shutAt4(n1, f1, G)) return;
    if (FM.a <= 0 && !(T.a >= 1 && steady(n0))) { FM.snap = a[0]; FM.x = steady(n0) ? 0 : a[1]; FM.y = steady(n0) ? 0 : a[2]; } FM.a = 1; FM.t = now; FM.film = film; FM.hold = !!hold; FM.n++;
    if (film && !hold) { let b = 1e9; for (let i = 5; i <= 12; i++) { const c = cellOf(n1, f1 + i); if (c && c[3] + i * 3 < b) { b = c[3] + i * 3; FM.rel = f1 + i; } } } }
  R.fm = (now, v) => { if (FM.a <= 0) { const G = v && steady(v.dataset.n) && GTM(), c = G && cellOf(v.dataset.n, now2(v)); return c && G.gap[c[0]] <= 12 ? { own: c[0], idle: 1 } : null; }
    const o = { snap: FM.snap, own: 1 }; FM.snap = -1; if (FM.hold) { o.mode = "rest"; o.cell = 1; } else if (FM.film) { const c = cellOf(name, lastF); o.mode = "film"; o.cell = c ? c[0] : 1; } return o; };
  R.cover = FM; if (q.get("lipin") !== "0") fetch("/avatar_clips/hg_mouthof.json?set=neha_lp&v=1").then((r) => (r.ok ? r.json() : null)).then((j) => { MO = j; }).catch(() => {});
  const BD = { x: [0, 0],"""),
("    pin.h = 0; sf.fill(0); BD.x","    FM.a = 0; FM.snap = -1; FM.hold = false; pin.h = 0; sf.fill(0); BD.x"),
("if (R.on) { heldEl = v; baseV = [0, 0, 0, 0, 0, 0]; } };","if (R.on) { heldEl = v; baseV = [0, 0, 0, 0, 0, 0]; if (!steady(name)) cover(now2t(), name, lastF, name, lastF, true); } };"),
("  const lm = (v, m) =>","  const now2t = () => performance.now();\n  const lm = (v, m) =>"),
("gl.uniform4f(U.lb, ...LP.box);","gl.uniform4f(U.lb, LP.box[0] + FM.x, LP.box[1] + FM.y, LP.box[2], LP.box[3]);"),
("    const lastF0 = lastF, was = name, dr =","    const lastF0 = lastF, was = name; if (chg) cover(now, was, lastF0, n, f, false); const dr ="),
("if ((T.a > 0 || heldEl) && x.lk","if ((T.a > 0 || heldEl || FM.a > 0) && x.lk"),
("la = heldEl ? sh : steady(name) ? T.a : 0;","""la = heldEl ? sh : steady(name) ? T.a : 0;
    if (FM.a > 0) {   // one mouth over the change; the first picture after it is still the old one, whole
      const age = now - FM.t, c0 = FM.film && !FM.hold ? cellOf(name, lastF) : null, k = age < 110 ? Math.min(1, dt / 0.04) : 1; if (!chg) { FM.x += ((c0 ? c0[1] : 0) - FM.x) * k; FM.y += ((c0 ? c0[2] : 0) - FM.y) * k; }
      if (FM.hold && !heldEl && !chg && nu && !v.paused) { FM.hold = false; FM.film = true; FM.rel = lastF + 5; FM.t = now; }   // the take goes on
      la = chg || FM.snap >= 0 ? (FM.hold || chg ? 0 : la) : FM.a;
      if (!chg && !FM.hold) { if (FM.film) { if (xf >= 0.6 && (lastF >= FM.rel || age > 700)) { la = 0; FM.a = 0; FM.x = FM.y = 0; } } else if (T.a >= 1) { if (age > 110) { FM.a = 0; FM.x = FM.y = 0; } } else if (xf >= 1 && T.a <= 0 && window.__hhMouth.done) { FM.a = Math.max(0, FM.a - dt / 0.04); la = FM.a; if (!FM.a) FM.x = FM.y = 0; } } }"""),
("(T.a <= 0 || R.slow || R.until > now) && !heldEl","(T.a <= 0 || R.slow || R.until > now) && FM.a <= 0 && !heldEl"),
])
