p='split_real_fast.js'; s=open(p,encoding='utf8',newline='').read()
def r(a,b,n=1):
    global s
    assert s.count(a)==n,(s.count(a),a[:90]); s=s.replace(a,b)
# D: the muscles only where they reach: brows and eyes above y 325, mouth and cheeks below y 230 (3 widths away = under 0.001 px) and only when they are used
r("  if(fx>0.&&m>0.){\n","  if(fx>0.&&m>0.){\n  if(p.y<325.){\n")
r("  float ml=g(p,272.,380.,32.,30.)","  d+=vec2(k[10]*8.5,k[11]*4.5)*(g(p,263.,268.,17.,9.)+g(p,377.,268.,17.,9.));}\n  if(p.y>230.&&abs(k[6])+abs(k[7])+abs(k[8])+abs(k[9])>.004){\n  float ml=g(p,272.,380.,32.,30.)")
r("g(p,318.,382.,58.,24.);\n  d+=vec2(k[10]*8.5,k[11]*4.5)*(g(p,263.,268.,17.,9.)+g(p,377.,268.,17.,9.));\n","g(p,318.,382.,58.,24.);}\n")
# B: one canvas size, chosen while the mesh is off, never changed while she is on it
r("  function warm() {","""  /* 2026-12-16 owner "laggy": one canvas for all clips (640 x 892; more only on a card that really shows more pixels, less when all clips are the small ones).
     It is chosen while the mesh is off and stays: no new canvas in the middle of a change. */
  let cW = 0; function size(v) { const need = box.clientWidth * (window.devicePixelRatio || 1), cap = half || need <= 720 ? 640 : Math.min(800, Math.ceil(need / 16) * 16), w = Math.min(cap, Math.max(v.videoWidth, cW < 640 ? cW : 0)); if (!w || w === cv.width && cW) return; cW = w; cv.width = w; cv.height = Math.round(w * H / W); gl.viewport(0, 0, cv.width, cv.height); }
  let half = q.get("half") === "1", halfAt = 0, halfTill = half ? 1e15 : 0, halfN = 0, hm = 17, hs = 0, drawn = 0, acc = 0;
  function warm() {""")
r("if (v.videoWidth && !R.on) { cv.width = v.videoWidth; cv.height = v.videoHeight; gl.viewport(0, 0, cv.width, cv.height); }","if (v.videoWidth && !R.on) size(v);")
r("    if (cv.width !== v.videoWidth || cv.height !== v.videoHeight) { cv.width = v.videoWidth; cv.height = v.videoHeight; gl.viewport(0, 0, cv.width, cv.height); }\n    R.on = true;","    if (half && now > halfTill) half = R.half = false; size(v); hm = 17; hs = 0; drawn = 0; acc = 0;\n    R.on = true;")
r("      if (cv.width !== v.videoWidth || cv.height !== v.videoHeight) { cv.width = v.videoWidth; cv.height = v.videoHeight; gl.viewport(0, 0, cv.width, cv.height); }\n","")
# A + C
i=s.index("    // slow device: measured while it runs;"); j=s.index("\n",s.index("if (!document.hidden && dt < 0.5) { const gap = prev",i)); s=s[:i]+s[j+1:]
r("  function tick(now, dt, x) {","""  /* 2026-12-16 slow laptop. 1) Ticks over 21 ms on average for 0.5 s: the picture is drawn every ~33 ms instead of every tick (even steps, half the work of the card);
     it stays so for a minute at least, then 2, 4 ... and goes back only while the mesh is off, so the rhythm never changes to and fro.
     2) Still over 26 ms for 1 s after that: her head settles and the plain clip goes on for 30 s or more. ?half=1 always, ?half=0 never, ?real=full never falls back. */
  const noHalf = q.get("half") === "0"; R.half = half;
  function pace(now, busy) {
    if (document.hidden) { prev = now; return; } const gap = prev ? now - prev : 17; prev = now; if (gap > 500) return;
    R.ms += (Math.min(120, gap) - R.ms) * Math.min(1, gap / 700); hm += (Math.min(50, gap) - hm) * Math.min(1, gap / 500);
    if (!half && !noHalf) { hs = hm > 21 ? hs + gap : Math.max(0, hs - gap); if (hs > 500) { half = R.half = true; halfAt = now; halfTill = now + 60000 * 2 ** halfN; halfN = Math.min(4, halfN + 1); slowT = 0; R.log.push([Math.round(now), "half", Math.round(hm)]); } }
    slowT = (noHalf || half && now - halfAt > 700) && R.ms > 26 && !R.full ? slowT + gap : Math.max(0, slowT - gap);
    if (busy && !R.slow && slowT > 1000 && now - wantAt > 1200) { R.slow = true; R.log.push([Math.round(now), "slow", Math.round(R.ms)]); }
  }
  function tick(now, dt, x) {""")
r("begin(v, now); }\n    const live = want","begin(v, now); }\n    pace(now, want || pin.h > 0); acc += dt; if (el === v && name === v.dataset.n && now - drawn < (half ? 25 : 12)) return true; dt = acc; acc = 0; drawn = now;   // not yet: the last picture stays\n    const live = want")
r("move(now, dt, x.sp ? x.o : 0, live, film || R.slow);","move(now, dt, x.sp ? x.o : 0, live, film);")
r("if (R.slow && pin.t) pin.t -= dt * 2000;","if (R.slow) pin.t = (pin.t || now) - dt * 1000;")
open(p,'w',encoding='utf8',newline='').write(s)
