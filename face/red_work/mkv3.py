p=r'D:\galaxy_toyota_bot\face\red_work\t\split_hg_v2.js'; L=open(p,encoding='utf-8').read().split('\n')
a='\n'.join(L[:57]); n='\n'.join(L[82:118])
def r(s,x,y,c=1):
    assert s.count(x)==c,(s.count(x),x); return s.replace(x,y)
a=r(a,'sorry, and the greeting (namaste + exact lip-sync, slaved to its audio). Free answers stay on the card\'s lip-synced face.','and the greeting (namaste + exact lip-sync, slaved to its audio). Free answers: one calm body + her live mouth, see below.')
a=r(a,'gest.append(crown);','gest.append(crown); const box = document.createElement("div"); box.className = "hgw"; gest.append(box);')
a=r(a,'gest.append(v); return v;','box.append(v); return v;')
a=r(a,'"/avatar_clips/hg_" + n + ".webm?set=neha_lp&v=2"','"/avatar_clips/hg_" + (tier[n] ||= hi() ? "hd" : "lo") + "_" + n + ".webm?set=neha_lp&v=4"')
a=r(a,'  const url = (n) =>',"""  /* the line, measured on what has come in so far (KB/s). Fast (or this very computer): the HD clips; else the light set (480 wide,
     ~35 KB/s instead of ~200): a filmed answer then plays on an office upload of 100 KB/s too (2026-12-13, face/red_work/conv.sh, lite.sh) */
  const tier = {}, LOCAL = /^(localhost|127\\.|\\[::1\\])/.test(location.hostname), FORCE = q.get("hgq");
  const rate = (since = 0) => { const e = [...performance.getEntriesByType("navigation"), ...performance.getEntriesByType("resource")].filter((x) => x.responseEnd > since && x.transferSize > 3e4 && x.initiatorType !== "video").map((x) => [x.responseStart || x.startTime, x.responseEnd, x.transferSize]).sort((x, y) => x[0] - y[0]);
    let n = 0, ms = 0, end = 0; for (const [b, f, z] of e) { n += z; ms += Math.max(0, f - Math.max(b, end)); end = Math.max(end, f); } if (!since) S.seen = n; return n ? n / Math.max(1, ms) : 0; };
  const hi = () => FORCE ? FORCE === "hd" : LOCAL || (rate() > 700 && S.seen > 1.5e6); S.rate = rate; S.tier = tier;
  const url = (n) =>""")
a=r(a,'S.bad.greet || !ok())','S.bad.greet || !ok() || (S.cur !== "greet" && !L.got.greet && slow()))')   # slow line: the calm body greets
a=r(a,'  // the greeting take: where each','  V[0].dataset.n = "idle"; V[0].loop = true; V[0].src = url("idle");   // the calm face first of all\n  // the greeting take: where each')
a=r(a,'S.talking = () => !!(S.K && S.K.tr);','S.talking = () => !!(T.st && mouths);')
k=n.index('  // the net speaks in real lip height'); n=n[:k]+'''  // the net speaks in real lip height (0 shut .. 1 widest): the grid column that has it
  const col = (o) => { const h = N.m && N.m.H && N.m.H[0]; if (!h) return Math.round(o * (NC - 1)); let j = 0; while (j < NC - 1 && h[j] < o) j++; return j > 0 && o - h[j - 1] < h[j] - o ? j - 1 : j; };'''
a=r(a,'const V = [mk(), mk()]','const V = [mk(), mk(), mk()]')   # 0 = the calm loop, always loaded; 1/2 = the other takes
a=r(a,'const id = ++S.seq, i = 1 - S.f, v = V[i], o = V[S.f];','let i = n === "idle" ? 0 : S.f === 1 ? 2 : 1; const held = (k) => k && L.prep && L.prep !== n && V[k].dataset.n === L.prep; if (held(i)) { if (S.f === 0 && !held(3 - i)) i = 3 - i; else return false; }   // the answer that is ready stays\n    const id = ++S.seq, v = V[i]; S.pv = v;   // the calm loop has its own element, parked at its first frame: no loading when she starts to answer')
a=r(a,'v.style.zIndex = 4; o.style.zIndex = 3; v.classList.add("on"); S.f = i; stage.classList.add("hgon"); setTimeout(() => { if (S.seq === id) { o.classList.remove("on"); o.pause(); } }, 100); };','for (const z of V) z.style.zIndex = z === v ? 4 : 3; v.classList.add("on"); S.f = i; stage.classList.add("hgon"); setTimeout(() => { if (S.seq === id) for (const z of V) if (z !== v) { z.classList.remove("on"); z.pause(); if (z === V[0]) z.currentTime = 0; } }, 100); };')
a=r(a,'const v = V.find((x) => x.dataset.n === "greet");','const v = S.pv && S.pv.dataset.n === "greet" ? S.pv : null;')
a=r(a,'v.requestVideoFrameCallback ? v.requestVideoFrameCallback(on)','if (v === V[0] && v.readyState >= 2 && v.paused && v.currentTime < 0.02) { v._mt = 0; v._n = n; on(); }   // parked on its first frame: show it now, it starts to move by itself\n      else v.requestVideoFrameCallback ? v.requestVideoFrameCallback(on)')
n=r(n,'const an = window.__hhVoice; if','const an = voice(); if')
n=r(n,'N.on && window.__hhVoice && now','N.on && voice() && now')
n=r(n,'  function hear(now) {','  const voice = () => { const k = window.__hhSPK; return k && k.el && !k.el.paused && !k.el.ended && window.__hhVoiceEl ? window.__hhVoiceEl : window.__hhVoice; };   // a sentence from /tts, or the realtime voice\n  function hear(now) {')
a=r(a,'const d = SAY[norm(text)]; let p = "";','let p = "";')
a=r(a,'if (!d || p !== "openai" ||','if (p === "openai" && S.met !== undefined && libStart(text, audio)) return true;\n    const d = SAY[norm(text)];\n    if (!d || p !== "openai" ||')
a=r(a,'S.stop = () => { S.say = null; };','S.stop = () => { const s = S.say; S.say = null; if (s && s.lib) libEnd(s); };')
mid='''  /* 2026-12-12 owner "bolte time chehra tedha, smooth karo, HD": while she ANSWERS there is ONE steady closed-mouth body (the calm
     loop, no take that speaks other words underneath, no cut in mid answer). Her own HD mouth + chin (face/red_work/hd_build.py:
     hg_mouths_hd.webp, 7 roundness rows x 29 openings) lies on it through the per-frame head track (hg_steady.json), opened by
     the live voice. The body is the plain video, the mouth a small canvas: light, and full sharpness. */
  const NC = 29, Z = 1.25, CX = 212, CY = 310, CW = 208, CH = 180, cv = document.createElement("canvas"), wrap = document.createElement("div");
  cv.width = CW * Z; cv.height = CH * Z; cv.style.cssText = `position:absolute;left:${CX / 6.4}%;top:${CY / 8.92}%;width:${CW / 6.4}%;height:${CH / 8.92}%;opacity:0`; wrap.className = "hg hgm on"; wrap.style.zIndex = 6; wrap.setAttribute("aria-hidden", "true"); wrap.append(cv); box.append(wrap);
  const T = S.T = { x: cv.getContext("2d"), st: null, on: false, a: 0, e: 0, ve: 0, nod: 0, vn: 0, key: "", c: 0, fr: -1, n: "", shown: 0, paints: 0 };
  let mouths = null;   // decoded ahead (decoding at the first word froze the page for half a second)
  fetch("/avatar_puppet/hg_mouths_" + (hi() ? "hd" : "lo") + ".webp?v=2").then((r) => (r.ok ? r.blob() : null)).then((b) => b && createImageBitmap(b)).then((b) => { if (!b) return; mouths = b; T.x.globalAlpha = 0.01; T.x.drawImage(b, 0, 0, 210, 176, 0, 0, 210, 176); T.x.globalAlpha = 1; T.x.clearRect(0, 0, cv.width, cv.height); }).catch(() => {});
  fetch("/avatar_clips/hg_steady.json?set=neha_lp&v=1").then((r) => (r.ok ? r.json() : null)).then((j) => { T.st = j; }).catch(() => {});
  for (const v of V) if (v.requestVideoFrameCallback) { const f = (_, m) => { v._mt = m.mediaTime; v._n = v.dataset.n; v.requestVideoFrameCallback(f); }; v.requestVideoFrameCallback(f); }
  const rest = (v) => { const t = v && T.st && T.st[v.dataset.n]; if (!t || (v._n && v._n !== v.dataset.n)) return null; const f = Math.min(t.m.length - 1, Math.max(0, Math.round((v._mt === undefined ? v.currentTime : v._mt) * 25))); return f >= t.s ? [t.m[f], f] : null; };
'''
end='''  const ease = (x, v, t, wn, dt) => { const q = x - t, c = v + wn * q, e = Math.exp(-wn * dt); return [t + (q + c * dt) * e, (v - wn * c * dt) * e]; };
  function frame(now) {
    if (!T.on && T.a <= 0 && T.e < 0.002) { T.run = false; cv.style.opacity = 0; box.style.transform = ""; return; }
    requestAnimationFrame(frame);
    const dt = Math.min(0.05, (now - (T.at || now)) / 1000); T.at = now; const sp = B.classList.contains("speaking") && T.on, [o0, w] = lip(), o = o0 * 0.94, v = V[S.f], p = rest(v);
    if (sp) T.spAt = now;
    const want = p && T.on && now - (T.spAt || 0) < 320; T.a = Math.max(0, Math.min(1, T.a + (want ? dt / 0.07 : -dt / (p ? 0.12 : 0.03))));
    // a little life with the voice: the whole figure leans a hair and dips on the stressed words (never the face alone)
    [T.e, T.ve] = ease(T.e, T.ve, sp ? 1 : 0, 2.2, dt); [T.nod, T.vn] = ease(T.nod, T.vn, sp ? o : 0, 5, dt); const s = now / 1000;
    box.style.transform = `translateY(${(T.e * T.nod * 2.4).toFixed(2)}px) rotate(${(T.e * (0.3 * Math.sin(s * 0.95) + 0.14 * Math.sin(s * 1.7 + 1))).toFixed(3)}deg) scale(${(1 + 0.006 * T.e).toFixed(4)})`;
    cv.style.opacity = T.a.toFixed(2); if (!p || T.a <= 0) return;
    const r0 = Math.round(w * 6), ci = T.c = Math.round(T.c + Math.max(-5, Math.min(5, col(o) - T.c))), key = v.dataset.n + p[1] + "," + ci + "," + r0; T.ci = ci; if (key === T.key) return; T.key = key; T.paints++;
    const m = p[0], x = T.x; x.setTransform(1, 0, 0, 1, 0, 0); x.clearRect(0, 0, cv.width, cv.height); x.setTransform(Z * m[0], Z * m[1], Z * m[2], Z * m[3], Z * (m[4] - CX), Z * (m[5] - CY));
    x.drawImage(mouths, ci * 210, r0 * 176, 210, 176, 232, 329.6, 168, 140.8);
  }
  /* 2026-12-12 owner "har jawab me proper reaction, HeyGen se": the most asked questions have a fixed answer in a fixed voice clip, so
     HeyGen rendered her really saying exactly that (hg_lib.json: clip -> [sentence, start, length]...; face/red_work/mklib.py, libjson.py).
     The take follows the sentence's audio clock. Until it is loaded the calm body answers, and it dissolves in, in step. A changed
     answer (new price) has other words: no take matches and the calm body speaks it. */
  // too slow even for the light clips (or nothing has come in yet): her voice goes first, the calm body answers with her live mouth
  const slow = S.slow = () => { if (LOCAL) return false; const k = rate(performance.now() - 30000) || rate(); return k ? k < 35 : performance.now() > 6000; };
  const L = S.L = { c: {}, used: [], got: {} }, bare = (t) => norm(t).replace(/[^\p{L}\p{N}]+/gu, " ").trim().replace(/^ji /, "");
  fetch("/avatar_clips/hg_lib.json?set=neha_lp").then((r) => (r.ok ? r.json() : null)).then((j) => { if (!j) return; for (const c in j) L.c[c] = j[c].map((x) => [bare(x[0]), x[1], x[2], x[0]]);
    const all = Object.keys(L.c), pre = navigator.connection && navigator.connection.saveData ? [] : ["a0", "a2", "a3", "a1", "a4"].concat(hi() ? [] : all).filter((c, i, A) => L.c[c] && A.indexOf(c) === i);
    const busy = () => slow() || B.classList.contains("speaking") && !LOCAL && rate() < 110 || performance.now() - (L.need || -1e5) < 5000 || !L.got.greet;
    (async () => { for (const c of pre) for (let t = 0; t < 4 && !L.got[c]; t++) { while (busy()) await new Promise((d) => setTimeout(d, 400)); L.pre = new AbortController(); await fetch(url(c), { priority: "low", signal: L.pre.signal }).then((r) => r.blob()).then(() => { L.got[c] = 1; }).catch(() => {}); } })(); }).catch(() => {});   // the suggested topics first
  // spoken questions whose data answer is worded differently from the typed card's: the same filmed first reply, for short plain questions only
  const ASK = [["a4", /\\b(test|taste)[ -]?drive\\b/i, 9], ["a1", /\\b(service|servicing)\\b.*\\b(book|booking|karwa\\w*|karva\\w*|karani|karana|karni)\\b/i, 9], ["a30", /(band ho|kharab ho|start nahi|chal nahi|breakdown|break down|raaste m|raste m)/i, 16],
    ["a3", /(kaun ?si|konsi|kon si|which) (car|gaadi|gadi|toyota)|sahi rahegi/i, 9], ["a26", /\\binsurance\\b.*\\b(karwa\\w*|karva\\w*|karana|karani|chahiye|lena|leni)\\b/i, 7]], MODEL = /fortuner|hyryder|innova|hycross|crysta|glanza|taisor|rumion|hilux|camry|vellfire|legender|ebella|cruiser|lakh|budget|seater|diesel|petrol|cng|claim|renew|okhla|nagar|azadpur|narela|dwarka|shalimar/i;
  S.lib = (answer, asked) => { const t = bare(answer), q0 = String(asked || "").trim();
    for (const [c, re, n] of ASK) if (L.c[c] && q0 && re.test(q0) && !MODEL.test(q0) && q0.split(/\\s+/).length <= n && !(L.said || {})[c]) { (L.said ||= {})[c] = 1; return L.c[c].map((x) => x[3]); } for (const c in L.c) if (L.c[c].map((x) => x[0]).join(" ") === t) return L.c[c].map((x) => x[3]); for (const c in L.c) { const x = L.c[c].find((x) => x[0] === t); if (x) return [x[3]]; } return null; };   // the sentences of a whole answer (realtime route)
  const CAR = [[/hycross/, 9, 10], [/crysta/, 11, 12], [/hyryder|hayrider|high ?rider/, 5, 6], [/fortuner/, 7, 8], [/glanza/, 13, 14], [/taisor/, 15, 16], [/rumion/, 17, 18], [/camry/, 21, 0]];
  const TOPIC = [[/test ?drive/, 4], [/kharch|service.*(cost|charge|price)/, 28], [/service|servicing/, 1], [/raste|raaste|breakdown|band ho|start nahi/, 30], [/timing|khula|khulta/, 29], [/showroom|kahan|address/, 2], [/warranty/, 31], [/exchange|purani/, 27], [/insurance/, 26], [/emi|loan|finance/, 25], [/kaun ?si|konsi|sahi rahegi|best/, 3], [/price|kimat|keemat|daam|rate/, 0]];
  const guess = (x) => { const t = norm(x), m = CAR.find((z) => z[0].test(t)), n = m ? (/price|kimat|keemat|daam|rate|kitne/.test(t) && m[2]) || m[1] : (TOPIC.find((z) => z[0].test(t)) || [])[1]; return n === undefined || !L.c["a" + n] ? null : "a" + n; };
  function prep(c) {   // parked on its first word in the element nobody uses: it is on screen with her first sound
    if (!c || S.bad[c] || slow()) return; L.need = performance.now(); if (L.pre && !L.got[c]) L.pre.abort();
    const v = [V[1], V[2]].find((z) => z !== V[S.f] && (z !== S.pv || S.cur === "idle")); if (!v) return void fetch(url(c)).then((r) => r.blob()).then(() => { L.got[c] = 1; }).catch(() => {});
    v.pause(); v.loop = false; v.onended = null; v.onseeked = null; v.onerror = null; L.prep = c; if (v.dataset.n !== c) { v.dataset.n = c; v.src = url(c); }
    const at = () => { if (L.prep === c && v.dataset.n === c && v !== V[S.f] && v.paused) v.currentTime = L.c[c][0][1] + 0.08; }; v.readyState >= 1 ? at() : v.addEventListener("loadedmetadata", at, { once: true });
  }
  S.prep = (x) => prep(guess(x));
  const vis = () => V[S.f], onLib = () => L.c[S.cur] && vis().dataset.n === S.cur;
  function libStart(text, audio) {
    if (!ok() || !T.st || !mouths) return false; const t = bare(text), cur = L.next && performance.now() - L.at < 1500 ? L.next : null; let c = null, k = 0;
    const on = cur ? L.c[cur[0]].findIndex((x, i) => i >= cur[1] && x[0] === t) : -1;   // the bot leaves out a line it has already said: go on with the later one
    if (on >= 0) { c = cur[0]; k = on; } else for (const n in L.c) if (L.c[n][0][0] === t && !S.bad[n]) { c = n; break; }
    if (!c && (!T.on || performance.now() - (S.spAt || 0) < 700)) for (const n in L.c) { const i = S.bad[n] ? -1 : L.c[n].findIndex((x) => x[0] === t); if (i > 0) { c = n; k = i; break; } }   // a filmed line that opens another answer
    if (!c || S.bad[c] || (S.cur !== c && !L.got[c] && !V.some((v) => v.dataset.n === c) && slow())) { L.next = null; L.prep = null; L.miss = true; return false; }   // other words than the take goes on with: the calm body at once
    const d = L.c[c][k], s = S.say = { text, audio, lib: c, k, up: S.cur === c && onLib() && !(cur && k !== cur[1]), at: performance.now() }; L.miss = false; L.prep = null; L.need = performance.now(); let v = s.up ? vis() : null; L.next = null; S.met = 1;
    if (!v) {
      v = V.find((z, i) => i && i !== S.f && z.dataset.n === c) || V[S.f === 1 ? 2 : 1]; v.loop = false; v.onended = null; v.onseeked = null; v.onerror = () => { S.bad[c] = 1; if (S.say === s) { S.say = null; } };
      if (v.dataset.n !== c) { if (L.pre && !L.got[c]) L.pre.abort();   /* the line belongs to the take she needs now */ v.dataset.n = c; v.src = url(c); }
    }
    s.v = v; let seekAt = 0, lead = 0.35, wasSeek = false;
    const tick = () => {
      if (S.say !== s) return; requestAnimationFrame(tick);
      if (audio.duration && isFinite(audio.duration) && Math.abs(audio.duration - d[2]) > 0.25) { S.say = null; if (s.up) play("idle", true); L.log = "other audio " + c; return; }   // not the clip she was filmed on
      if (v.readyState < 1) return; const t2 = d[1] + Math.min(d[2], audio.currentTime || 0), e = v.currentTime - t2, go = !audio.paused && audio.currentTime > 0, now = performance.now();
      if (s.up && go && e < -0.5 && v.readyState < 3) { if (!s.lag) s.lag = now; if (now - s.lag > 500) { S.say = null; L.miss = true; L.log = "line too slow " + c; play("idle", true); return; } } else s.lag = 0;   // the clip ran dry: no frozen face, the calm one goes on speaking
      if (v.seeking) { wasSeek = true; return; }
      if (wasSeek) { wasSeek = false; lead = Math.max(0.35, Math.min(3, ((now - seekAt) / 1000) * 1.2 + 0.15)); }
      if (!s.up && go && !(v.readyState >= 3 && e > -0.3 && e < 0.12)) {                                                                                  // late (still loading): jump AHEAD of the voice, wait there for it, then go on together
        if (e < -0.05 || e > 3.5) { seekAt = now; v.pause(); v.currentTime = t2 + lead; return; }
        if (e > 0.07) { if (!v.paused) v.pause(); return; }
      } else if (Math.abs(e) > (s.up ? 0.25 : 0.12) && now - seekAt > 400) { seekAt = now; v.currentTime = Math.max(0, t2); return; }
      if (go) { v.playbackRate = (audio.playbackRate || 1) * Math.max(0.8, Math.min(1.2, 1 - e * 2)); if (v.paused) v.play().catch(() => {}); } else if (!v.paused && audio.currentTime > 0) v.pause();
      if (!s.up && go && v.readyState >= 3 && e > -0.3 && e < 0.12) {                                         // loaded and in step: show it
        s.up = true; const id = ++S.seq; S.f = V.indexOf(v); S.cur = c; S.log.push([Math.round(now), c]); for (const z of V) z.style.zIndex = z === v ? 4 : 3; v.classList.add("on"); stage.classList.add("hgon");
        setTimeout(() => { if (S.seq === id) for (const z of V) if (z !== v) { z.classList.remove("on"); z.pause(); if (z === V[0]) z.currentTime = 0; } }, 110);
      }
    };
    requestAnimationFrame(tick); return true;
  }
  function libEnd(s) {                                                                                      // a sentence is over, or she was interrupted
    const a = s.audio, done = a.ended || (a.duration && a.duration - a.currentTime < 0.1), more = !!L.c[s.lib][s.k + 1];
    if (done && more) { L.next = [s.lib, s.k + 1]; L.at = performance.now(); if (s.up) s.v.pause(); return; }
    if (!s.up) { s.v.pause(); return; }
    if (!done) return void play("idle", true);
    s.v.playbackRate = 1; s.v.onended = () => { if (S.cur === s.lib && !S.say) play("idle", true); }; if (s.v.ended) play("idle", true); else s.v.play().catch(() => {});   // her own calm ending
  }
  function talkOn() {
    if (!T.st || !T.st.idle || !mouths || S.bad.idle) return false;
    if (!T.on) { T.on = true; T.at = 0; if (!T.run) { T.run = true; requestAnimationFrame(frame); } }
    if (S.cur !== "idle" && !(S.cur && rest(V[S.f]) && S.cur === V[S.f].dataset.n)) play("idle", true);   // a nod that still moves gives way to the calm loop
    return true;
  }
  const talkOff = () => { T.on = false; };
  const HAPPY = /thank|shukriya|dhanyavaad|dhanyawad|badhiya|bahut accha|bahut achha|great|perfect|book kar do|le li|kharid li|congrat|धन्यवाद|शुक्रिया|बढ़िया/i;
  const IN = { listen1: 0.64, r_happy: 1.6 };   // the takes begin chin-up; from here on they start at the calm pose: one nod / nod + smile
  const once = (n) => { if ((!L.got[n] && slow()) || S.say || B.classList.contains("speaking") || !ok()) return; S.rAt = performance.now(); S.next = S.rAt + 5200; play(n, false, IN[n] || 0); };
  new MutationObserver((ms) => { for (const m of ms) {
    const el = m.target.nodeType === 3 ? m.target.parentElement : [...m.addedNodes].find((x) => x.classList && x.classList.contains("user")) || m.target;
    if (!el || !el.classList || !el.classList.contains("user") || el.dataset.hg || el.textContent.trim().length < 3) continue;
    el.dataset.hg = 1; S.met = 1; once(HAPPY.test(el.textContent) ? "r_happy" : "listen1"); S.prep(el.textContent);   // her face answers the customer's words at once
  } }).observe(log, { childList: true, subtree: true, characterData: true });
  setInterval(() => {
    const now = performance.now(), sp = B.classList.contains("speaking");
    if (!ok()) { talkOff(); if (S.cur) { S.seq++; show(false); } return; }
    if (S.say && (!S.say.lib || S.say.up)) return talkOff();
    if (S.say && S.say.lib && !S.say.up && !S.say.audio.currentTime && now - S.say.at < 900) return talkOff();   // her voice is about to start: no calm face in between
    if (sp && onLib()) { const wait = S.say ? now - S.say.at < 900 : !L.miss && (!L.next || now - L.at < 600); if (wait) return talkOff(); if (!S.say) L.next = null; }                   // between two sentences of one take
    if (sp) {   // a free answer (a short grace between two greeting sentences)
      if (!S.spAt) S.spAt = now;
      if (now - S.spAt > (S.cur === "greet" ? 500 : S.met ? 0 : 2500)) { if (!talkOn() && stage.classList.contains("hgon")) { S.seq++; show(false); } }
      return;
    }
    S.spAt = 0; talkOff();
    if (!S.cur || ((S.cur === "greet" || (onLib() && !S.say)) && V[S.f].paused)) return void play("idle", true);
    if (S.cur !== "idle") return;
    S.hear = B.classList.contains("hearing") ? S.hear || now : 0;
    if (S.hear && now - S.hear > 700 && now > S.next) once("listen1");            // the customer is talking: she nods along
  }, 80);
  (async () => {   // one after the other: the calm loop, the greeting, the nod, the smile
    await new Promise((d) => { const t = setInterval(() => { if (V[0].readyState >= 4 || performance.now() > 8000) { clearInterval(t); d(); } }, 100); });
    for (const n of ["greet", "listen1", "r_happy"]) { while (n !== "greet" && slow()) await new Promise((d) => setTimeout(d, 5000)); await fetch(url(n), { priority: "low" }).then((x) => x.blob()).then(() => { L.got[n] = 1; }).catch(() => {}); }
  })();
})();
'''
open(r'D:\galaxy_toyota_bot\face\red_work\t\split_hg_v3.js','w',encoding='utf-8',newline='\n').write(a+'\n'+mid+n+'\n'+end)
c=open(r'D:\galaxy_toyota_bot\face\red_work\t\split_ui_v2.css',encoding='utf-8',newline='').read()
c=r(c,'.gest > :not(.hg):not(#bodyplate)','.gest > :not(.hg):not(.hgw):not(#bodyplate)')
c=r(c,'.gest .hg, .gest img.crown { display:none; }','.gest .hg, .gest img.crown { display:none; }\nhtml.splita .gest .hgw { position:absolute; inset:0; z-index:3; pointer-events:none; transform-origin:50% 100%; will-change:transform; }')
open(r'D:\galaxy_toyota_bot\face\red_work\t\split_ui_v3.css','w',encoding='utf-8',newline='').write(c)
