/* 2026-12-12 owner "sahi time pe sahi reaction": Neha's own HeyGen takes (face/assets_red/prepared/clips_neha_lp/hg_*.webm,
   made by face/red_work/hg_build.py) play whenever she is NOT giving a free answer: waiting, listening, thinking, happy,
   and the greeting (namaste + exact lip-sync, slaved to its audio). Free answers: one calm body + her live mouth, see below.
   Only in the split card on browsers with transparent video; ?hg=0 off. Every take starts and ends on the same pose. */
(() => {
  const H = document.documentElement.classList, q = new URLSearchParams(location.search);
  if (!H.contains("split") || !H.contains("splita") || q.get("hg") === "0") return;
  const B = document.body, $ = (id) => document.getElementById(id), stage = $("stage"), gest = $("gest"), log = $("log");
  const crown = new Image(); crown.className = "crown"; crown.alt = ""; crown.src = "/avatar_puppet/crown.webp"; gest.append(crown); const box = document.createElement("div"); box.className = "hgw"; gest.append(box);   // the hair above the portrait's cut top edge
  const mk = () => { const v = document.createElement("video"); v.muted = true; v.playsInline = true; v.preload = "auto"; v.className = "hg"; v.setAttribute("aria-hidden", "true"); box.append(v); return v; };
  const V = [mk(), mk(), mk()], S = { cur: "", f: 0, seq: 0, say: null, bad: {}, n: 0, next: 0, wait: 0, log: [] }; window.__hhHG = S;
  /* the line, measured on what has come in so far (KB/s). Fast (or this very computer): the HD clips; else the light set (480 wide,
     ~35 KB/s instead of ~200): a filmed answer then plays on an office upload of 100 KB/s too (2026-12-13, face/red_work/conv.sh, lite.sh) */
  const tier = {}, LOCAL = /^(localhost|127\.|\[::1\])/.test(location.hostname), FORCE = q.get("hgq");
  const rate = (since = 0) => { const e = [...performance.getEntriesByType("navigation"), ...performance.getEntriesByType("resource")].filter((x) => x.responseEnd > since && x.transferSize > 3e4 && x.initiatorType !== "video").map((x) => [x.responseStart || x.startTime, x.responseEnd, x.transferSize]).sort((x, y) => x[0] - y[0]);
    let n = 0, ms = 0, end = 0; for (const [b, f, z] of e) { n += z; ms += Math.max(0, f - Math.max(b, end)); end = Math.max(end, f); } if (!since) S.seen = n; return n ? n / Math.max(1, ms) : 0; };
  const hi = () => FORCE ? FORCE === "hd" : LOCAL || (rate() > 700 && S.seen > 1.5e6); S.rate = rate; S.tier = tier;
  const url = (n) => "/avatar_clips/hg_" + (tier[n] ||= hi() ? "hd" : "lo") + "_" + n + ".webm?set=neha_lp&v=" + (n[1] === "_" && n[0] === "x" ? "x" + BV : 4);
  V[0].dataset.n = "idle"; V[0].loop = true; V[0].src = url("idle");   // the calm face first of all
  // 2026-12-15: her own calm take opens the transparent stage; it used to wait for an older take (embed.html m3Init) that it then covered
  V[0].addEventListener("loadeddata", () => { if (H.contains("splita")) stage.classList.add("m3a"); }, { once: true });
  V[0].addEventListener("error", () => { S.bad.idle = 1; }, { once: true });
  // the greeting take: where each of its sentences starts (s)
  const norm = (s) => String(s || "").trim().toLowerCase().replace(/\s+/g, " ").replace(/[\s.,!?;:।]+$/, "");
  /* 2026-12-16 owner "starting me namaste wala webm video": her filmed namaste opens the talk again. The take has today's whole greeting (all four sentences, same voice clips), so one
     video runs from the folded hands to the end. The lag of before came from loading it at the click: now it lies decoded and parked on its first picture, and is used only then. ?greet=0 = calm clip */
  const GREET = q.get("greet") !== "0", HI = { v: null, ok: () => !!HI.v && HI.v.dataset.n === "greet" && (S.cur === "greet" || HI.v.readyState >= 4 && HI.v.currentTime < 0.05) }; S.HI = HI;
  const SAY = { "namaste ji": [0, 1.248], "main neha, galaxy toyota se bol rahi hoon": [1.248, 3.504], "aapko nayi car leni hai, test drive book karni hai": [4.752, 4.416], "ya service aur insurance mein madad chahiye": [9.168, 3.312] };
  const ok = () => stage.classList.contains("m3a") && !stage.classList.contains("live");
  // 2026-12-16: the old puppet's sway / breathe / lean still moved the box of the FILMED woman, and a question ended them in mid-move: the whole figure jumped 10-20 px.
  // Pinned while a clip is on screen (as in the 3D mode: the animations keep running, so their animationend still drives the card's states)
  { const c = document.createElement("style"); c.textContent = "html.splita .stage.hgon :is(.sway, .breathe, .nod, .gest) { transform:none !important; transition:none !important; }"; document.head.append(c); }
  const show = (on) => { if (on !== stage.classList.contains("hgon")) stage.classList.toggle("hgon", on); if (!on) { for (const v of V) v.classList.remove("on"); S.cur = ""; } };
  const bend = (v, keep) => { if (S.R && S.R.take) S.R.take(v, keep); };   // split_real.js: the next clip starts in the pose now on screen
  S.kick = () => { if (!T.run) { T.run = true; T.at = 0; requestAnimationFrame(frame); } };
  /* cut in her namaste bow (first second of the greeting, head up to 100 px down): no bend or fade can bring that to another clip (two heads of different size, 2026-12-16).
     She finishes the bow without sound, at most ~0.7 s, and only then the picture changes. */
  const BOW = 1.26, bow = () => { const v = V[S.f]; return !!S.bowAt && performance.now() - S.bowAt < 1300 && v.dataset.n === "greet" && v.classList.contains("on") && v.currentTime < BOW; };
  function play(n, loop, at = 0) {
    if (S.bad[n]) return false; if (n !== "greet" && bow()) return true;   // asked again every 80 ms
    let i = n === "idle" ? 0 : S.f === 1 ? 2 : 1; const held = (k) => k && L.prep && L.prep !== n && V[k].dataset.n === L.prep; if (held(i)) { if (S.f === 0 && !held(3 - i)) i = 3 - i; else return false; }   // the answer that is ready stays
    const id = ++S.seq, v = V[i]; S.pv = v;   // the calm loop has its own element, parked at its first frame: no loading when she starts to answer
    S.cur = n; S.log.push([Math.round(performance.now()), n]); if (S.log.length > 100) S.log.shift();
    v.loop = !!loop; v.playbackRate = 1; v.onended = loop ? null : () => { if (S.seq === id && !S.say) play("idle", true); };
    v.onerror = () => { S.bad[n] = 1; if (S.seq === id) show(false); };
    if (v.dataset.n !== n) { v.dataset.n = n; v.src = url(n); }
    const go = () => {
      if (S.seq !== id) return;
      const on = () => { if (S.seq !== id) return; if (V[S.f] !== v && V[S.f].classList.contains("on")) bend(V[S.f]); for (const z of V) z.style.zIndex = z === v ? 4 : 3; v.classList.add("on"); S.f = i; stage.classList.add("hgon"); setTimeout(() => { if (S.seq === id) for (const z of V) if (z !== v) { z.classList.remove("on"); z.pause(); if (z === V[0]) z.currentTime = 0; } }, 100); };
      if (v === V[0] && v.readyState >= 2 && v.paused && v.currentTime < 0.02) { v._mt = 0; v._n = n; on(); }   // parked on its first frame: show it now, it starts to move by itself
      else v.requestVideoFrameCallback ? v.requestVideoFrameCallback(on) : setTimeout(on, 60);
      v.play().catch(() => {});
    };
    const seek = () => { if (Math.abs(v.currentTime - at) < 0.02) return go(); if (v === V[S.f] && v.classList.contains("on")) bend(v, 1500); v.onseeked = () => { v.onseeked = null; go(); }; v.currentTime = at; };
    v.readyState >= 1 ? seek() : v.addEventListener("loadedmetadata", seek, { once: true });
    return true;
  }
  /* embed.html tvStart(): true = this sentence is on the greeting take (its mouth follows the audio clock) */
  S.start = (text, audio) => {
    let p = ""; try { p = new URL(audio.src, location.href).searchParams.get("p"); } catch (e) {}
    if (p === "openai" && S.met !== undefined && libStart(text, audio)) return true;
    const d = SAY[norm(text)];
    if (!GREET || !d || p !== "openai" || S.bad.greet || !ok() || !HI.ok() || (S.cur !== "greet" && d[0] > 0)) { S.say = null; S.met = S.other = 1; return false; }
    S.met = 1; S.other = 0;
    const s = S.say = { text, audio, d };
    if (S.cur !== "greet") play("greet", false, d[0]);
    const tick = () => {
      if (S.say !== s) return;
      if (audio.ended) { S.say = null; return; }
      const v = S.pv && S.pv.dataset.n === "greet" ? S.pv : null;
      if (v && v.readyState >= 2 && !audio.paused && audio.currentTime > 0) {
        const t = d[0] + Math.min(d[1], audio.currentTime), e = v.currentTime - t;
        if (Math.abs(e) > 0.2) v.currentTime = t; else v.playbackRate = (audio.playbackRate || 1) * Math.max(0.85, Math.min(1.15, 1 - e * 1.5));
        if (v.paused) v.play().catch(() => {});
      } else if (v && audio.paused && !audio.ended && audio.currentTime > 0 && !v.paused) v.pause();
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick); return true;
  };
  S.talking = () => !!(T.st && mouths);
  S.stop = () => { const s = S.say; S.say = null; if (!s) return; if (s.lib) return libEnd(s); if (S.cur === "greet" && !s.audio.ended && V[S.f].dataset.n === "greet") {
    const v = V[S.f]; if (v.currentTime >= BOW || v.currentTime < 0.04) return hold(v);
    S.bowAt = performance.now(); v.playbackRate = 1.25; v.play().catch(() => {}); const w = () => { if (bow()) return requestAnimationFrame(w); S.bowAt = 0; if (V[S.f] === v && v.dataset.n === "greet" && !S.say) hold(v); }; requestAnimationFrame(w); } };
  /* 2026-12-16 owner "she jerks at the next question": cut in the middle of a filmed answer she stays in the picture on screen (split_real.js shuts the mouth
     and lets the head settle) and goes straight on to the next clip; the calm loop only when no voice comes soon. */
  const SOON = 600; function hold(v) { v.pause(); S.hold = { v, t: performance.now() }; if (S.R && S.R.shutAt && S.R.shutAt(v)) { S.hold = null; play("idle", true); } else if (S.R && S.R.hold) S.R.hold(v); }
  /* 2026-12-12 owner "har jawab 3D me, 2D hatao": while she ANSWERS, a HeyGen take of her really talking (hands, head, brows;
  /* 2026-12-12 owner "bolte time chehra tedha, smooth karo, HD": while she ANSWERS there is ONE steady closed-mouth body (the calm
     loop, no take that speaks other words underneath, no cut in mid answer). Her own HD mouth + chin (face/red_work/hd_build.py:
     hg_mouths_hd.webp, 7 roundness rows x 29 openings) lies on it through the per-frame head track (hg_steady.json), opened by
     the live voice. The body is the plain video, the mouth a small canvas: light, and full sharpness. */
  const NC = 29, Z = 1.25, CX = 200, CY = 306, CW = 232, CH = 214, cv = document.createElement("canvas"), wrap = document.createElement("div");
  cv.width = CW * Z; cv.height = CH * Z; cv.style.cssText = `position:absolute;left:${CX / 6.4}%;top:${CY / 8.92}%;width:${CW / 6.4}%;height:${CH / 8.92}%;opacity:0`; wrap.className = "hg hgm on"; wrap.style.zIndex = 6; wrap.setAttribute("aria-hidden", "true"); wrap.append(cv); box.append(wrap);
  const T = S.T = { x: cv.getContext("2d"), st: null, on: false, a: 0, e: 0, ve: 0, nod: 0, vn: 0, key: "", c: 0, fr: -1, n: "", shown: 0, paints: 0 };
  let mouths = null;   // decoded ahead (decoding at the first word froze the page for half a second)
  fetch("/avatar_puppet/hg_mouths_" + (hi() ? "hd" : "lo") + ".webp?v=2").then((r) => (r.ok ? r.blob() : null)).then((b) => b && createImageBitmap(b)).then((b) => { if (!b) return; mouths = b; T.x.globalAlpha = 0.01; T.x.drawImage(b, 0, 0, 210, 176, 0, 0, 210, 176); T.x.globalAlpha = 1; T.x.clearRect(0, 0, cv.width, cv.height); }).catch(() => {});
  fetch("/avatar_clips/hg_steady.json?set=neha_lp&v=1").then((r) => (r.ok ? r.json() : null)).then((j) => { T.st = j; return q.get("bodies") === "0" ? null : fetch("/avatar_clips/hg_bodies.json?set=neha_lp&v=" + BV); }).then((r) => (r && r.ok ? r.json() : null)).then((j) => { if (j && T.st) { Object.assign(T.st, j); D.m = j; } }).catch(() => {});
  /* 2026-12-15 owner "audio nahi, khaali expression ke chhote clip, har jawab cover": short silent takes of her really making each expression (x_friendly,
     x_concerned ..., 2-4 s there and back, no sound, mouth closed; face/red_work/xb_build.py). While she speaks a free answer the body under her live
     lips is the one that fits the sentence; split_expr.js names it (S.body). Not loaded yet or a slow line: the body on screen stays. ?bodies=0 off. */
  const BV = 4, D = S.D = { m: null, want: "idle", at: 0, since: 0, log: [] }, isX = (n) => !!n && n.slice(0, 2) === "x_";
  S.hello = true;   // one clip for the whole greeting: no look clip is fetched or shown before her first question is over or the customer speaks
  S.body = (n) => { const w = !S.hello && D.m && D.m["x_" + n] ? "x_" + n : "idle"; if (w !== D.want) { D.want = w; D.since = performance.now(); fetchX(w); } };
  const pt = (m) => [m[0] * 316 + m[2] * 290 + m[4], m[1] * 316 + m[3] * 290 + m[5], m[0] * 316 + m[2] * 400 + m[4], m[1] * 316 + m[3] * 400 + m[5]];   // between the eyes, and the mouth (card px)
  const apart = (a, b) => { const p = pt(a), q = pt(b); return (Math.hypot(p[0] - q[0], p[1] - q[1]) + Math.hypot(p[2] - q[2], p[3] - q[3])) / 2; };
  /* a change of body without two faces in the dissolve: look ahead on both head tracks for the moment and the keyframe (one a second; the calm
     loop only at its start) where her head is at the same place, get the next clip ready there unseen, and swap on that very frame. */
  function look(n) {
    const v = V[S.f], p = rest(v), st = T.st && T.st[n]; if (!p || !st) return null;
    const on3 = !!(S.R && S.R.on && S.R.take && !S.R.slow && q.get("switch") !== "0");   // split_real.js joins any two poses: no need to wait up to 2.5 s for a good moment, the look comes with its sentence
    const A = T.st[v.dataset.n].m, s0 = T.st[v.dataset.n].s || 0, ks = isX(n) ? st.m.map((_, i) => i).filter((i) => i % 25 === 0 && i < st.m.length - 12) : [0]; let b = null;
    for (let f = on3 ? 4 : 7; f < (on3 ? 16 : 62); f++) { const at = p[1] + f < A.length ? p[1] + f : s0 + ((p[1] + f - A.length) % (A.length - s0)), sp = apart(A[at], A[Math.max(0, at - 1)]);   // a head in fast movement is a bad moment too
      for (const k of ks) { const d = apart(A[at], st.m[k]), c = d + sp * 1.5 + f * (on3 ? 0.6 : 0.12); if (!b || c < b.c) b = { c, d, k, f: at, from: v.dataset.n, n, t: performance.now() }; } }
    return b;
  }
  function ready(n, at) {   // the element play() will take, parked on that frame
    const i = n === "idle" ? 0 : S.f === 1 ? 2 : 1, v = V[i]; if (i === S.f || (L.prep && L.prep !== n && v.dataset.n === L.prep)) return true;   // not ours to prepare: play() sorts it out
    if (v.dataset.n !== n) { v.pause(); v.dataset.n = n; v.src = url(n); } if (v.readyState < 1 || v.seeking) return false;
    if (Math.abs(v.currentTime - at) > 0.02) { if (v.classList.contains("on")) return false; v.pause(); v.currentTime = at; return false; } return v.readyState >= 2;
  }
  function swap(n) {   // asked every 80 ms until it is done
    const P = D.plan; if (P && P.n === n && P.from === V[S.f].dataset.n && performance.now() - P.t < 4000) return; const p = D.plan = look(n), t0 = D.ask && D.ask.n === n && performance.now() - D.ask.t < 5000 ? D.ask.t : (D.ask = { n, t: performance.now() }).t;
    const fire = () => { D.plan = D.ask = null; if (play(n, true, p ? p.k / 25 : 0)) { D.at = performance.now(); D.log.push([Math.round(D.at), n, p ? Math.round(p.d) : -1, Math.round(D.at - t0)]); if (D.log.length > 100) D.log.shift(); } };
    if (!p) return fire();
    const tick = () => {
      if (D.plan !== p) return; if (S.say || D.want !== n || V[S.f].dataset.n !== p.from) { D.plan = null; return; }
      const ok = ready(n, p.k / 25), r = rest(V[S.f]), len = T.st[p.from].m.length; if (!r) return fire(); const left = (p.f - r[1] + len) % len;
      if (ok && left <= 2) return fire(); if (left > 70 || performance.now() - p.t > 3500) { if (ok && performance.now() - t0 > 1800) return fire(); D.plan = null; return; }   // passed while loading: plan again
      requestAnimationFrame(tick);
    };
    tick();
  }
  const FILM = q.get("film") === "1";   // 2026-12-16 owner "jaw and lips still too much": the 27 filmed answers have their big mouth baked in, so the same voice clip now plays on her live face. ?film=1 = filmed takes again
  const NOD = q.get("nod") === "1";   // 2026-12-16 owner: no up-down move before an answer, her lips start at once
  const loads = {}; function fetchX(n) { if (!isX(n) || L.got[n] || S.bad[n]) return; return (loads[n] ||= fetch(url(n)).then((r) => { if (!r.ok) throw 0; return r.blob(); }).then(() => { L.got[n] = 1; }).catch(() => { delete loads[n]; })); }
  const loadingX = () => isX(S.cur) && S.pv && S.pv.dataset.n === S.cur && V[S.f] !== S.pv && performance.now() - D.at < 2500;
  function bodies(now) {   // called while she speaks a free answer
    if (!D.m || S.say || loadingX()) return; const n = D.want; if (n === S.cur || S.bad[n]) return;
    if (isX(n) && !L.got[n]) return;
    if (now - D.at < 1300) return;                                         // a look is held, never flickered
    if (now - D.since < 220) return;   // realtime words come in pieces: the look of a half sentence often changes at once
    if (L.prep) L.prep = null;         // a free answer is on: the filmed answer kept ready in the spare element is not coming (it blocked every change in a realtime call)
    swap(n);
  }
  for (const v of V) if (v.requestVideoFrameCallback) { const f = (_, m) => { v._mt = m.mediaTime; v._n = v.dataset.n; v.requestVideoFrameCallback(f); }; v.requestVideoFrameCallback(f); }
  const rest = (v) => { const t = v && T.st && T.st[v.dataset.n]; if (!t || (v._n && v._n !== v.dataset.n)) return null; const f = Math.min(t.m.length - 1, Math.max(0, Math.round((v._mt === undefined ? v.currentTime : v._mt) * 25))); return f >= t.s ? [t.m[f], f] : null; };
  /* Voice -> lips (face/red_work/lipnet.py -> hg_lip.json): a small net trained on HeyGen's own renders of this very voice, so
     a live answer moves her mouth as in the greeting (opening + roundness), instead of by loudness alone. */
  const N = { on: false, h: [], pk: -5, o: 0, w: 0, vo: 0, vw: 0, at: 0, quiet: 0 }; S.N = N;
  fetch("/avatar_clips/hg_lip.json?set=neha_lp&v=4").then((r) => (r.ok ? r.json() : null)).then((m) => { if (m) { N.m = m; N.on = true; } }).catch(() => {});
  const FN = 1024, re = new Float32Array(FN), im = new Float32Array(FN), td = new Float32Array(FN), win = Float32Array.from({ length: FN }, (_, i) => 0.5 - 0.5 * Math.cos((2 * Math.PI * i) / (FN - 1)));
  function fft() {
    for (let i = 1, j = 0; i < FN; i++) { let b = FN >> 1; for (; j & b; b >>= 1) j ^= b; j ^= b; if (i < j) { const t = re[i]; re[i] = re[j]; re[j] = t; } }
    im.fill(0);
    for (let L = 2; L <= FN; L <<= 1) { const a = (-2 * Math.PI) / L, H2 = L >> 1; for (let k = 0; k < H2; k++) { const c = Math.cos(a * k), d = Math.sin(a * k); for (let i = k; i < FN; i += L) { const x = re[i + H2] * c - im[i + H2] * d, y = re[i + H2] * d + im[i + H2] * c; re[i + H2] = re[i] - x; im[i + H2] = im[i] - y; re[i] += x; im[i] += y; } } }
  }
  function bank(sr) {                                                                   // the triangles of lipnet.py at this sample rate
    if (N.fb && N.sr === sr) return; N.sr = sr; const e = N.m.edges, nb = e.length - 2; N.fb = [];
    for (let b = 0; b < nb; b++) { const w = []; let t = 0; for (let i = 0; i <= FN / 2; i++) { const f = (i * sr) / FN, v = Math.min((f - e[b]) / (e[b + 1] - e[b]), (e[b + 2] - f) / (e[b + 2] - e[b + 1])); if (v > 0) { w.push([i, v]); t += v; } } N.fb.push(w.map(([i, v]) => [i, v / t])); }
  }
  const voice = () => { const k = window.__hhSPK; return k && k.el && !k.el.paused && !k.el.ended && window.__hhVoiceEl ? window.__hhVoiceEl : window.__hhVoice; };   // a sentence from /tts, or the realtime voice
  function hear(now) {
    const an = voice(); if (!N.on || !an || now - N.at < 14) return; const dt = Math.min(100, now - N.at); N.at = now;
    an.getFloatTimeDomainData(td); bank(an.context.sampleRate); for (let i = 0; i < FN; i++) re[i] = td[i] * win[i]; fft();
    const p = new Float32Array(FN / 2 + 1); let tot = 0; for (let i = 0; i <= FN / 2; i++) { p[i] = (re[i] * re[i] + im[i] * im[i]) / FN; tot += p[i]; }
    const e = Math.log10(tot / (FN / 2 + 1) + 1e-9); N.pk = Math.max(e, N.pk - 0.004 * (dt / 20), -4.5);
    const f = N.fb.map((w) => { let v = 0; for (const [i, c] of w) v += p[i] * c; return Math.max(-5, Math.min(1.5, Math.log10(v + 1e-9) - N.pk)); }); f.push(Math.max(-5, Math.min(0.5, e - N.pk)));
    N.h.push([now, f]); if (N.h.length > 40) N.h.shift();
    const m = N.m, x = []; for (const c of m.ctx) { const t = now - c * 20; let b = N.h[0]; for (let i = N.h.length - 1; i >= 0; i--) if (N.h[i][0] <= t + 8) { b = N.h[i]; break; } x.push(...b[1]); }
    const z = m.b1.slice(); for (let i = 0; i < x.length; i++) { const v = (x[i] - m.mu[i]) / m.sd[i], r0 = m.w1[i]; for (let k = 0; k < z.length; k++) z[k] += v * r0[k]; }
    let o = m.b2[0], w = m.b2[1]; for (let i = 0; i < x.length; i++) { const v = (x[i] - m.mu[i]) / m.sd[i]; o += v * m.lin[i][0]; w += v * m.lin[i][1]; } for (let k = 0; k < z.length; k++) { const t = Math.tanh(z[k]); o += t * m.w2[k][0]; w += t * m.w2[k][1]; }
    N.quiet = f[f.length - 1] < -2.6 ? N.quiet + dt : 0; const shut = Math.max(0, Math.min(1, (N.quiet - 280) / 220));   // a real pause shuts the lips softly
    N.ro = o; N.to = Math.max(0, Math.min(1, m.mean[0] + (o - m.mean[0]) * m.gain[0])) * (1 - shut); N.tw = Math.max(0, Math.min(1, m.mean[1] + (w - m.mean[1]) * m.gain[1])) * (1 - 0.7 * shut);
  }
  const lip = () => {                                                                    // [opening 0..1, roundness 0..1], on soft springs
    const now = performance.now(), dt = Math.min(50, now - (N.la || now)) / 1000, sp = B.classList.contains("speaking"), L = window.__hhLIP || { o: 0, w: 0 }; N.la = now; hear(now);
    const live = N.on && voice() && now - N.at < 120, to = !sp ? 0 : live ? N.to || 0 : Math.max(0, Math.min(1, (L.o || 0) * 1.25)), tw = !sp ? 0.2 : live ? N.tw || 0 : L.w <= -0.4 ? 0.9 : 0.15;
    const spring = (x, v, t, wn) => { const q = x - t, c = v + wn * q, e = Math.exp(-wn * dt); return [t + (q + c * dt) * e, (v - wn * c * dt) * e]; };
    [N.o, N.vo] = spring(N.o, N.vo, to, sp ? 42 : 24); [N.w, N.vw] = spring(N.w, N.vw, tw, 36);
    return [Math.max(0, Math.min(1, N.o)), Math.max(0, Math.min(1, N.w))];
  };
  // the net speaks in real lip height (0 shut .. 1 widest): the grid column that has it
  /* 2026-12-15: the mouth picture, in ONE place. paint(ctx, o, w, now) draws her mouth for opening o / roundness w (0..1) into a canvas of W x H px that lies
     on box [x, y, w, h] of the calm face (card px, head track undone) and returns a key: the same key = the same picture. jaw = how much the renderer
     (split_real.js) lets jaw, chin and neck follow the opening on top of what the picture itself shows. A better mouth
     replaces S.lips (lips.js); if it knows the opening better it keeps it in .open (0..1) for the jaw. S.x.voice() = the analyser of the sound now playing. */
  S.lips = { W: 210, H: 176, box: [232, 329.6, 168, 140.8], jaw: 0.45, c: 0, ready: () => !!mouths,
    paint(x, o, w) { const r = Math.round(w * 6), c = this.c = Math.round(this.c + Math.max(-5, Math.min(5, col(o) - this.c))); T.ci = c; const k = c + "," + r; if (k !== this.k) { x.clearRect(0, 0, 210, 176); x.drawImage(mouths, c * 210, r * 176, 210, 176, 0, 0, 210, 176); } return this.k = k; } };
  const lipc = document.createElement("canvas"), lipx = lipc.getContext("2d"); let lipOf = null;
  const oldLips = S.lips; function paintLips(o, w, now) {
    let l = S.lips; if (l !== oldLips && (S.lipErr || !l || typeof l.paint !== "function" || !(l.W > 0 && l.H > 0) || !Array.isArray(l.box) || l.box.length !== 4 || (l.ready && !l.ready()))) l = oldLips;   // a new mouth that is not there yet or not whole: the old one speaks
    if (lipOf !== l) { lipOf = l; l.k = null; lipc.width = l.W; lipc.height = l.H; } S.lipNow = l; if (l === oldLips) return "0|" + l.paint(lipx, o, w, now);
    try { const k = l.paint(lipx, o, w, now); if (k === undefined || k === null) throw new Error("no key"); return "1|" + k; } catch (e) { S.lipErr = String(e); console.warn("lips.js off:", e); return paintLips(o, w, now); } }
  const col = (o) => { const h = N.m && N.m.H && N.m.H[0]; if (!h) return Math.round(o * (NC - 1)); let j = 0; while (j < NC - 1 && h[j] < o) j++; return j > 0 && o - h[j - 1] < h[j] - o ? j - 1 : j; };
  const ease = (x, v, t, wn, dt) => { const q = x - t, c = v + wn * q, e = Math.exp(-wn * dt); return [t + (q + c * dt) * e, (v - wn * c * dt) * e]; };
  function frame(now) {
    if (!T.on && T.a <= 0 && T.e < 0.002 && (T.l || 0) < 0.002 && (T.h || 0) < 0.002 && now - (T.t0 || -1e9) > 1100 && !(S.R && S.R.on)) { T.run = false; cv.style.opacity = 0; box.style.transform = ""; return; }
    requestAnimationFrame(frame);
    const dt = Math.min(0.05, (now - (T.at || now)) / 1000); T.at = now; const sp = B.classList.contains("speaking") && T.on, [o0, w] = lip(), o = o0 * 0.94, v = V[S.f]; let p = rest(v); if (p) T.lp = p; else if (T.on && T.lp && T.st[v.dataset.n]) p = T.lp;   // a seek that takes long: her head stays where it is, the mouth stays on
    if (sp) T.spAt = now;
    const want = p && T.on && now - (T.spAt || 0) < 320; const GT = S.lips !== oldLips && !S.lipErr && window.__hhMouth, fm = S.R && S.R.fm ? S.R.fm(now, v) : null;
    if (GT && GT.step) { const a0 = T.a; T.a = GT.step(want, T.a, dt, fm ? fm.own : 1); if (fm && !fm.idle) { if (fm.snap >= 0) GT.snap = fm.snap; else if (want && a0 <= 0) GT.snap = -1; if (fm.mode) { GT.mode = fm.mode; GT.cell = fm.cell; } } }   // 2026-12-16: never two lip shapes on top of each other (lips.js)
    else T.a = Math.max(0, Math.min(1, T.a + (want ? dt / 0.07 : -dt / (p || (S.R && S.R.on) ? 0.12 : 0.03))));
    // a little life with the voice: the whole figure leans a hair and dips on the stressed words (never the face alone)
    [T.e, T.ve] = ease(T.e, T.ve, sp ? 1 : 0, 2.2, dt); [T.nod, T.vn] = ease(T.nod, T.vn, sp ? o : 0, 5, dt); const s = now / 1000;
    if (sp && S.nod) { S.nod = 0; T.t0 = now; }   // once per customer message: a nod as she starts (worry: one slow, deep one); then she leans in (worry) or sits up (happy)
    [T.l, T.vl] = ease(T.l || 0, T.vl || 0, sp && S.mood === "sad" ? 1 : 0, 2.6, dt); [T.h, T.vh] = ease(T.h || 0, T.vh || 0, sp && S.mood === "happy" ? 1 : 0, 3.2, dt);
    const g = S.R ? 1 - S.R.g : 1;   // split_real.js moves the head itself: the whole figure no longer leans and dips
    const sad = S.mood === "sad", u = (now - (T.t0 || -1e9)) / (sad ? 1100 : 900), nd = u > 0 && u < 1 ? (sad ? 7 * Math.sin(Math.PI * u) ** 2 : 5 * Math.sin(2 * Math.PI * u) ** 2 * (1 - 0.45 * u)) : 0;
    box.style.transform = `translateY(${(g * (T.e * T.nod * (isX(S.cur) ? 1 : 2.4) + nd + 4 * T.l - 0.5 * T.h)).toFixed(2)}px) rotate(${(g * (T.e * (isX(S.cur) ? 0.3 : 1) * (0.3 * Math.sin(s * 0.95) + 0.14 * Math.sin(s * 1.7 + 1)) * (1 - 0.5 * T.l) + 1.1 * T.l - 0.5 * T.h)).toFixed(3)}deg) scale(${(1 + 0.006 * T.e + 0.004 * T.l + 0.004 * T.h).toFixed(4)})`;
    const lk = T.a > 0 || T.on || S.hold || fm && !fm.idle ? paintLips(o, w, now) : ""; T.nd = nd;
    if (S.R && S.R.tick(now, dt, { v, p, o, w, sp, lips: lipc, lk })) { cv.style.opacity = 0; T.key = ""; return; }   // body, mouth, jaw, eyes and head in one picture
    cv.style.opacity = T.a.toFixed(2); if (!p || T.a <= 0) return;
    const key = v.dataset.n + p[1] + "," + lk; if (key === T.key) return; T.key = key; T.paints++;
    const m = p[0], x = T.x; x.setTransform(1, 0, 0, 1, 0, 0); x.clearRect(0, 0, cv.width, cv.height); x.setTransform(Z * m[0], Z * m[1], Z * m[2], Z * m[3], Z * (m[4] - CX), Z * (m[5] - CY));
    x.drawImage(lipc, ...S.lipNow.box);
  }
  /* 2026-12-12 owner "har jawab me proper reaction, HeyGen se": the most asked questions have a fixed answer in a fixed voice clip, so
     HeyGen rendered her really saying exactly that (hg_lib.json: clip -> [sentence, start, length]...; face/red_work/mklib.py, libjson.py).
     The take follows the sentence's audio clock. Until it is loaded the calm body answers, and it dissolves in, in step. A changed
     answer (new price) has other words: no take matches and the calm body speaks it. */
  // too slow even for the light clips (or nothing has come in yet): her voice goes first, the calm body answers with her live mouth
  const slow = S.slow = () => { if (LOCAL) return false; const k = rate(performance.now() - 30000) || rate(); return k ? k < 35 : performance.now() > 6000; };
  const L = S.L = { c: {}, used: [], got: {} }, bare = (t) => norm(t).replace(/[^\p{L}\p{N}]+/gu, " ").trim().replace(/^ji /, "");
  fetch("/avatar_clips/hg_lib.json?set=neha_lp").then((r) => (r.ok ? r.json() : null)).then((j) => { if (!j) return; for (const c in j) L.c[c] = j[c].map((x) => [bare(x[0]), x[1], x[2], x[0]]);
    const all = Object.keys(L.c), pre = !FILM || navigator.connection && navigator.connection.saveData ? [] : ["a0", "a2", "a3", "a1", "a4"].concat(hi() ? [] : all).filter((c, i, A) => L.c[c] && A.indexOf(c) === i);
    const busy = () => slow() || B.classList.contains("speaking") && !LOCAL && rate() < 110 || performance.now() - (L.need || -1e5) < 5000 || GREET && !L.got.greet;
    (async () => { for (const c of pre) for (let t = 0; !(hi() && pre.indexOf(c) > 4) && t < 4 && !L.got[c]; t++) { while (busy()) await new Promise((d) => setTimeout(d, 400)); L.pre = new AbortController(); await fetch(url(c), { priority: "low", signal: L.pre.signal }).then((r) => r.blob()).then(() => { L.got[c] = 1; }).catch(() => {}); } })(); }).catch(() => {});   // the suggested topics first
  // spoken questions whose data answer is worded differently from the typed card's: the same filmed first reply, for short plain questions only
  const ASK = [["a4", /^(?!.*\b(ghar|home|door\w*|kab|kitn\w*|time|free|charges?|licen\w*|documents?|kagaz\w*|kya chahiye|sakt\w*|cancel|when|how|can)\b).*\b(test|taste)[ -]?drive\b/i, 9], ["a1", /^(?!.*\b(kitn\w*|kab|kms?|time|documents?|kagaz\w*|kya chahiye|when|how)\b).*\b(service|servicing)\b.*\b(book|booking|karwa\w*|karva\w*|karani|karana|karni)\b/i, 9], ["a30", /(band ho|kharab ho|start nahi|chal nahi|breakdown|break down|raaste m|raste m)/i, 16],
    ["a3", /(kaun ?si|konsi|kon si|which) (car|gaadi|gadi|toyota)|sahi rahegi/i, 9], ["a26", /^(?!.*\b(kitn\w*|kab|kms?|time|documents?|kagaz\w*|kya chahiye|when|how)\b).*\binsurance\b.*\b(karwa\w*|karva\w*|karana|karani|chahiye|lena|leni)\b/i, 7]], MODEL = /fortuner|hyryder|innova|hycross|crysta|glanza|taisor|rumion|hilux|camry|vellfire|legender|ebella|cruiser|lakh|budget|seater|diesel|petrol|cng|claim|renew|okhla|nagar|azadpur|narela|dwarka|shalimar/i;
  S.lib = (answer, asked) => { const t = bare(answer), q0 = String(asked || "").trim();
    for (const [c, re, n] of ASK) if (L.c[c] && q0 && re.test(q0) && !MODEL.test(q0) && q0.split(/\s+/).length <= n && !(L.said || {})[c]) { (L.said ||= {})[c] = 1; return L.c[c].map((x) => x[3]); } for (const c in L.c) if (L.c[c].map((x) => x[0]).join(" ") === t) return L.c[c].map((x) => x[3]); for (const c in L.c) { const x = L.c[c].find((x) => x[0] === t); if (x) return [x[3]]; } return null; };   // the sentences of a whole answer (realtime route)
  const CAR = [[/hycross/, 9, 10], [/crysta/, 11, 12], [/hyryder|hayrider|high ?rider/, 5, 6], [/fortuner/, 7, 8], [/glanza/, 13, 14], [/taisor/, 15, 16], [/rumion/, 17, 18], [/camry/, 21, 0]];
  const TOPIC = [[/test ?drive/, 4], [/kharch|service.*(cost|charge|price)/, 28], [/service|servicing/, 1], [/raste|raaste|breakdown|band ho|start nahi/, 30], [/timing|khula|khulta/, 29], [/showroom|kahan|address/, 2], [/warranty/, 31], [/exchange|purani/, 27], [/insurance/, 26], [/emi|loan|finance/, 25], [/kaun ?si|konsi|sahi rahegi|best/, 3], [/price|kimat|keemat|daam|rate/, 0]];
  const guess = (x) => { const t = norm(x), m = CAR.find((z) => z[0].test(t)), n = m ? (/price|kimat|keemat|daam|rate|kitne/.test(t) && m[2]) || m[1] : (TOPIC.find((z) => z[0].test(t)) || [])[1]; return n === undefined || !L.c["a" + n] ? null : "a" + n; };
  function prep(c) {   // parked on its first word in the element nobody uses: it is on screen with her first sound
    if (!FILM || !c || S.bad[c] || slow()) return; L.need = performance.now(); if (L.pre && !L.got[c]) L.pre.abort();
    const v = [V[1], V[2]].find((z) => z !== V[S.f] && (z !== S.pv || S.cur === "idle")); if (!v) return void fetch(url(c)).then((r) => r.blob()).then(() => { L.got[c] = 1; }).catch(() => {});
    v.pause(); v.loop = false; v.onended = null; v.onseeked = null; v.onerror = null; L.prep = c; if (v.dataset.n !== c) { v.dataset.n = c; v.src = url(c); }
    const at = () => { if (L.prep === c && v.dataset.n === c && v !== V[S.f] && v.paused) v.currentTime = L.c[c][0][1] + 0.08; }; v.readyState >= 1 ? at() : v.addEventListener("loadedmetadata", at, { once: true });
  }
  S.prep = (x) => prep(guess(x));
  const vis = () => V[S.f], onLib = () => L.c[S.cur] && vis().dataset.n === S.cur;
  function libStart(text, audio) {
    if (!FILM) { L.next = null; L.prep = null; L.miss = true; return false; }
    if (!ok() || !T.st || !mouths) return false; const t = bare(text), cur = L.next && performance.now() - L.at < 1500 ? L.next : null; let c = null, k = 0;
    const on = cur ? L.c[cur[0]].findIndex((x, i) => i >= cur[1] && x[0] === t) : -1;   // the bot leaves out a line it has already said: go on with the later one
    if (on >= 0) { c = cur[0]; k = on; } else for (const n in L.c) if (L.c[n][0][0] === t && !S.bad[n]) { c = n; break; }
    if (!c && (!T.on || performance.now() - (S.spAt || 0) < 700)) for (const n in L.c) { const i = S.bad[n] ? -1 : L.c[n].findIndex((x) => x[0] === t); if (i > 0) { c = n; k = i; break; } }   // a filmed line that opens another answer
    if (!c || S.bad[c] || (S.cur !== c && !L.got[c] && !V.some((v) => v.dataset.n === c) && slow())) { L.next = null; L.prep = null; L.miss = true; return false; }   // other words than the take goes on with: the calm body at once
    const d = L.c[c][k], s = S.say = { text, audio, lib: c, k, up: S.cur === c && onLib() && !!cur && k === cur[1], at: performance.now() }; L.miss = false; L.prep = null; L.need = performance.now(); let v = s.up ? vis() : null; L.next = null; S.met = 1;
    if (!v) {
      v = V.find((z, i) => i && i !== S.f && z.dataset.n === c) || V[S.f === 1 ? 2 : 1]; v.loop = false; v.onended = null; v.onseeked = null; v.onerror = () => { S.bad[c] = 1; if (S.say === s) { S.say = null; } };
      if (v.dataset.n !== c) { if (L.pre && !L.got[c]) L.pre.abort();   /* the line belongs to the take she needs now */ v.dataset.n = c; v.src = url(c); }
    }
    s.v = v; let seekAt = 0, lead = 0.35, wasSeek = false;
    const tick = () => {
      if (S.say !== s) return; requestAnimationFrame(tick);
      if (audio.duration && isFinite(audio.duration) && Math.abs(audio.duration - d[2]) > 0.25) { S.say = null; if (s.up) play("idle", true); L.log = "other audio " + c; return; }   // not the clip she was filmed on
      if (v.readyState < 1) return; if ((audio.currentTime || 0) < (s.ct || 0) - 0.3) return; s.ct = audio.currentTime || 0;   // cut: the clock falls to 0, the take is not thrown back to its first word
      const t2 = d[1] + Math.min(d[2], audio.currentTime || 0), e = v.currentTime - t2, go = !audio.paused && audio.currentTime > 0, now = performance.now();
      if (s.up && go && e < -0.5 && v.readyState < 3) { if (!s.lag) s.lag = now; if (now - s.lag > 500) { S.say = null; L.miss = true; L.log = "line too slow " + c; play("idle", true); return; } } else s.lag = 0;   // the clip ran dry: no frozen face, the calm one goes on speaking
      if (v.seeking) { wasSeek = true; return; }
      if (wasSeek) { wasSeek = false; lead = Math.max(0.35, Math.min(3, ((now - seekAt) / 1000) * 1.2 + 0.15)); }
      if (!s.up && go && !(v.readyState >= 3 && e > -0.3 && e < 0.12)) {                                                                                  // late (still loading): jump AHEAD of the voice, wait there for it, then go on together
        if (e < -0.05 || e > 3.5) { seekAt = now; v.pause(); v.currentTime = t2 + lead; return; }
        if (e > 0.07) { if (!v.paused) v.pause(); return; }
      } else if (Math.abs(e) > (s.up ? 0.25 : 0.12) && now - seekAt > 400) { seekAt = now; if (s.up) bend(v, 1500); v.currentTime = Math.max(0, t2); return; }
      if (go) { v.playbackRate = (audio.playbackRate || 1) * Math.max(0.8, Math.min(1.2, 1 - e * 2)); if (v.paused) v.play().catch(() => {}); } else if (!v.paused && audio.currentTime > 0) v.pause();
      if (!s.up && go && v.readyState >= 3 && e > -0.3 && e < 0.12 && !bow()) {                                         // loaded and in step: show it
        s.up = true; if (V[S.f] !== v && V[S.f].classList.contains("on")) bend(V[S.f]); const id = ++S.seq; S.f = V.indexOf(v); S.cur = c; S.log.push([Math.round(now), c]); for (const z of V) z.style.zIndex = z === v ? 4 : 3; v.classList.add("on"); stage.classList.add("hgon");
        setTimeout(() => { if (S.seq === id) for (const z of V) if (z !== v) { z.classList.remove("on"); z.pause(); if (z === V[0]) z.currentTime = 0; } }, 110);
      }
    };
    requestAnimationFrame(tick); return true;
  }
  function libEnd(s) {                                                                                      // a sentence is over, or she was interrupted
    const a = s.audio, done = a.ended || (a.duration && a.duration - a.currentTime < 0.1), more = !!L.c[s.lib][s.k + 1];
    if (done && more) { L.next = [s.lib, s.k + 1]; L.at = performance.now(); if (s.up) s.v.pause(); return; }
    if (!s.up) { s.v.pause(); return; }
    if (!done) return void hold(s.v);
    s.v.playbackRate = 1; s.v.onended = () => { if (S.cur === s.lib && !S.say) play("idle", true); }; if (s.v.ended) play("idle", true); else s.v.play().catch(() => {});   // her own calm ending
  }
  function talkOn() {
    if (!T.st || !T.st.idle || !mouths || S.bad.idle) return false;
    if (!T.on) { T.on = true; T.at = 0; if (!T.run) { T.run = true; requestAnimationFrame(frame); } }
    if (S.cur !== "idle" && !loadingX() && !(S.cur && rest(V[S.f]) && S.cur === V[S.f].dataset.n)) play("idle", true);   // a nod that still moves gives way to the calm loop
    return true;
  }
  const talkOff = () => { T.on = false; };
  // optional better mouth: /lips.js sets S.lips (see there). Missing, broken or ?lips=0: the old mouth goes on
  if (q.get("lips") !== "0") { const s = document.createElement("script"); s.src = "/lips.js?v=1"; s.onerror = () => { S.lipErr = "no lips.js"; s.remove(); };
    s.onload = () => { if (S.lips !== oldLips || !window.NehaLips) return; const a = document.createElement("script"); a.src = "/lips_adapter.js?v=1"; a.onerror = () => { S.lipErr = "no lips_adapter.js"; a.remove(); }; document.body.append(a); };   // lips.js = the model, lips_adapter.js puts it on S.lips
    document.body.append(s); }
  if (q.get("real") !== "0") { const s = document.createElement("script"); s.src = "/split_real.js?v=1"; document.body.append(s); }   // 2026-12-15: filmed head movement on the live face
  S.x = { V, T, box, rest, voice, mouth: { cv, x: CX, y: CY, w: CW, h: CH } };   // split_expr.js: her expressions, drawn on this body
  const HAPPY = /thank|shukriya|dhanyavaad|dhanyawad|badhiya|bahut accha|bahut achha|great|perfect|book kar do|le li|kharid li|congrat|धन्यवाद|शुक्रिया|बढ़िया/i;
  // 2026-12-15 owner "reaction are not work properly": a fixed answer starts 0.1-0.2 s after the words, so the nod / smile take was cut at once.
  // The customer's words now also set a mood, which the whole figure carries while she speaks (frame() above): no take, no credit.
  const SAD = /accident|takkar|thuk ga|nuksa+n|damage|kharab|problem|pareshan|dikkat|complain|shikayat|breakdown|start nahi|band ho ga|chori|worst|bekaar|bekar|naraaz|gussa|दुर्घटना|एक्सीडेंट|ऐक्सिडेंट|टक्कर|नुकसान|ख़राब|खराब|परेशान|दिक्कत|शिकायत|समस्या|चोरी/i;
  const HELLO = /^\W*(hi+|hey+|hello+|namaste|namaskar|नमस्ते|नमस्कार|हेलो|हाय)(\s+(ji|neha|जी|नेहा))*\W*$/i;
  const IN = { listen1: 1.28, r_happy: 1.36 };   // 2026-12-15: the still frame right before the nod (head within 2 px of the calm pose); 0.64 / 1.6 were mid-movement, so the 0.1 s dissolve showed two faces
    // the takes begin chin-up; from here on they start at the calm pose: one nod / nod + smile
  const once = (n) => { if ((!L.got[n] && slow()) || S.say || B.classList.contains("speaking") || !ok()) return; S.rAt = performance.now(); S.next = S.rAt + 5200; play(n, false, IN[n] || 0); };
  new MutationObserver((ms) => { for (const m of ms) {
    const el = m.target.nodeType === 3 ? m.target.parentElement : [...m.addedNodes].find((x) => x.classList && x.classList.contains("user")) || m.target;
    if (!el || !el.classList || !el.classList.contains("user") || el.dataset.hg || (el.textContent.trim().length < 3 && !HELLO.test(el.textContent))) continue;
    el.dataset.hg = 1; S.met = 1; S.hello = false; const w = el.textContent; S.mood = SAD.test(w) ? "sad" : HAPPY.test(w) || HELLO.test(w) ? "happy" : ""; S.nod = NOD ? 1 : 0; S.ask = NOD ? { n: S.mood === "happy" ? "r_happy" : "listen1", t: performance.now() } : null; S.prep(el.textContent);   // her face answers the customer's words at once
  } }).observe(log, { childList: true, subtree: true, characterData: true });
  const beat = () => {
    const now = performance.now(), sp = B.classList.contains("speaking");
    if (stage.classList.contains("hgon") && stage.classList.contains("puppet")) { const p = $("poster"); if (p && !p.classList.contains("gone")) p.classList.add("gone"); }   // the first still holds the body motion while it is there
    if (!ok()) { talkOff(); S.ask = S.hold = null; if (S.cur) { S.seq++; show(false); } return; }
    if (sp || S.say) S.ask = null; else if (S.ask && now - S.ask.t > SOON) { const n = S.ask.n; S.ask = null; talkOff(); once(n); if (S.cur === n) { S.hold = null; return; } }   // the nod only when no voice has come: it was cut 0.1-0.2 s later, in mid-move
    if (S.say && (!S.say.lib || S.say.up)) return talkOff();
    if (S.say && S.say.lib && !S.say.up && (!S.say.audio.currentTime || S.cur !== "idle") && now - S.say.at < (S.say.audio.currentTime ? 200 : 900)) return talkOff();   // her voice is about to start: no calm face in between
    if (sp && onLib()) { const wait = S.say ? now - S.say.at < 900 : !L.miss && (!L.next || now - L.at < 600); if (wait) return talkOff(); if (!S.say) L.next = null; }                   // between two sentences of one take
    if (sp) {   // a free answer (a short grace between two greeting sentences)
      if (!S.spAt) S.spAt = now;
      if (now - S.spAt > (S.cur === "greet" && !S.other ? 500 : S.met ? 0 : 2500)) { if (!talkOn()) { if (stage.classList.contains("hgon")) { S.seq++; show(false); } } else bodies(now); }
      D.quiet = 0; return;
    }
    S.spAt = 0; talkOff(); if (S.hold) { if (now - S.hold.t < SOON + 100) return; S.hold = null; }
    if (isX(S.cur)) { D.quiet ||= now; D.want = "idle"; if (now - D.quiet > 250) swap("idle"); return; }   // she is done: back to the calm face
    if (!S.cur || ((S.cur === "greet" || (onLib() && !S.say)) && V[S.f].paused)) return void play("idle", true);
    if (S.cur !== "idle") return;
    S.hear = B.classList.contains("hearing") ? S.hear || now : 0;
    if (NOD && S.hear && now - S.hear > 700 && now > S.next) once("listen1");            // the customer is talking: she nods along
  };
  setInterval(beat, 80); let spk = false; new MutationObserver(() => { const s = B.classList.contains("speaking"); if (s && !spk && q.get("lipin") !== "0") setTimeout(beat, 0); spk = s; }).observe(B, { attributes: true, attributeFilter: ["class"] });   // her closed live mouth lies ready before the first sound
  (async () => {   // one after the other: the calm loop, the greeting, the nod, the smile
    await new Promise((d) => { const t = setInterval(() => { if (V[0].readyState >= 4 || performance.now() > 8000) { clearInterval(t); d(); } }, 100); });
    for (const n of [GREET && "greet", NOD && "listen1", NOD && "r_happy"].filter(Boolean)) { while (n !== "greet" && slow()) await new Promise((d) => setTimeout(d, 5000)); if (n === "greet") { if (S.met || navigator.connection && navigator.connection.saveData) continue; const v = HI.v = V[1]; v.loop = false; v.dataset.n = n; v.src = url(n); v.load(); for (let t = 0; t < 150 && v.readyState < 4 && !S.met; t++) await new Promise((d) => setTimeout(d, 100)); if (v.readyState >= 4) L.got[n] = 1; continue; }
      await fetch(url(n), { priority: "low" }).then((x) => x.blob()).then(() => { L.got[n] = 1; }).catch(() => {}); }
    for (let t = 0, calm = 0; t < 80 && calm < 4; t++) { calm = S.met && !B.classList.contains("speaking") ? calm + 1 : 0; await new Promise((d) => setTimeout(d, 400)); } S.hello = false;   // the look clips only after the greeting: their download and decoding ran under "Namaste"
    for (let t = 0; !D.m && t < 20; t++) await new Promise((d) => setTimeout(d, 300));
    for (const n of ["explaining", "friendly", "enthusiastic", "curious", "reassuring", "concerned", "check", "happy", "proud", "serious", "apologetic"].slice(0, hi() && !LOCAL ? 3 : 11)) { if (!D.m || !D.m["x_" + n]) continue; while (slow() || (B.classList.contains("speaking") && !LOCAL)) await new Promise((d) => setTimeout(d, 1500)); await fetchX("x_" + n); }   // the daily ones first; the big files only when needed
  })();
})();
