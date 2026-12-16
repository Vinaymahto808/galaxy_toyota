/* Neha's live mouth: voice -> which REAL filmed mouth to show (face/real_work/lips, 2026-12-15).
   const lips = await NehaLips.load({ model: "/…/neha_lips.json", sprite: "/…/neha_mouths_hd.webp" });   // null when a file is missing: keep the old mouth
   NehaLips.make({ model, sprite }) -> same, from a parsed json and an ImageBitmap / <img>.
   lips.hear(analyser, now, delay)  every animation frame while she speaks; delay = seconds the SOUND is held back behind that analyser (0, 0.08, 0.12 ...)
   lips.hear(null, now)             nobody speaks / no voice: the mouth closes
   lips.draw(ctx, now)              one drawImage in card px (640 x 892); the caller has set the head-track transform. Box: lips.box
   lips.state  { cell, gap, width, chin, open, closed }   chin = card px the chin is below its place at rest
   lips.analyse(samples, rate)      whole clip ahead of time -> track; lips.follow(track, seconds, now) instead of hear(): no sound delay needed */
(function (root) {
  "use strict";
  /* 2026-12-16 owner: the mouth ~15 % calmer, softer peaks. ?mouth=0 as before */
  const SOFT = typeof location !== "undefined" && /[?&]mouth=0(&|$)/.test(location.search) ? { soft: 1, fg: 0, g0: 99, fw: 0, w0: 99, cb: 0 } : { soft: 0.85, fg: 4, g0: 22, fw: 1, w0: 6, cb: 0.3 };
  const FN = 1024, HOP = 0.02;
  const dec = ([k, s]) => { const b = typeof atob === "function" ? atob(s) : Buffer.from(s, "base64").toString("binary"), u = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) u[i] = b.charCodeAt(i); return Float32Array.from(new Int16Array(u.buffer), (v) => v * k); };
  const WIN = Float64Array.from({ length: FN }, (_, i) => 0.5 - 0.5 * Math.cos((2 * Math.PI * i) / (FN - 1)));
  const TW = []; for (let L = 2; L <= FN; L <<= 1) { const h = L >> 1, c = new Float64Array(h), s = new Float64Array(h); for (let k = 0; k < h; k++) { c[k] = Math.cos((-2 * Math.PI * k) / L); s[k] = Math.sin((-2 * Math.PI * k) / L); } TW.push([L, h, c, s]); }
  const re = new Float64Array(FN), im = new Float64Array(FN), pw = new Float64Array(FN / 2 + 1);
  function spectrum(x, at) {
    for (let i = 0; i < FN; i++) { const j = at + i; re[i] = j >= 0 && j < x.length ? x[j] * WIN[i] : 0; } im.fill(0);
    for (let i = 1, j = 0; i < FN; i++) { let b = FN >> 1; for (; j & b; b >>= 1) j ^= b; j ^= b; if (i < j) { const t = re[i]; re[i] = re[j]; re[j] = t; } }
    for (const [L, h, c, s] of TW) for (let k = 0; k < h; k++) { const a = c[k], d = s[k]; for (let i = k; i < FN; i += L) { const x1 = re[i + h] * a - im[i + h] * d, y1 = re[i + h] * d + im[i + h] * a; re[i + h] = re[i] - x1; im[i + h] = im[i] - y1; re[i] += x1; im[i] += y1; } }
    let t = 0; for (let i = 0; i <= FN / 2; i++) t += pw[i] = (re[i] * re[i] + im[i] * im[i]) / FN; return t / (FN / 2 + 1);
  }
  function make({ model: M, sprite }) {
    if (!M || M.v !== 1 || (sprite && sprite.width && Math.round(sprite.width / M.cols) < 8)) return null;
    const nb = M.edges.length - 2, C = nb + 1, W = M.width, dil = M.dil, conv = M.conv.map((l) => ({ w: dec(l.w), b: dec(l.b) })), head = { w: dec(M.head.w), b: dec(M.head.b) }, mm = dec(M.mm), ss = dec(M.ss), dim = M.dim, nc = M.closed.length;
    const cells = dec(M.cells), cal = M.leads.map((l) => ({ lead: l.lead, at: l.at, mean: dec(l.mean), gain: dec(l.gain), clo: l.clo })), P = Object.assign({}, M.p, SOFT, root.NEHA_SOFT || {}), shape = M.shape, cw = sprite ? sprite.width / M.cols : 0, ch = sprite ? sprite.height / Math.ceil(nc / M.cols) : 0;
    const ws = Array.from(shape.width).sort((a, b) => a - b), wm = ws[nc >> 1]; const D2 = new Float32Array(nc * nc); for (let a = 0; a < nc; a++) for (let b = 0; b < nc; b++) { let t = 0; for (let k = 0; k < dim; k++) t += (cells[a * dim + k] - cells[b * dim + k]) ** 2; D2[a * nc + b] = t; }
    const far = Float32Array.from({ length: nc }, (_, j) => M.closed[j] ? -(P.cb || 0) : P.fg * Math.max(0, (shape.gap[j] - P.g0) / 10) ** 2 + P.fw * Math.max(0, (Math.abs(shape.width[j] - wm) - P.w0) / 10) ** 2);   // the widest and the most pursed mouths cost more, the closed ones nothing
    let fb = null, fsr = 0;
    const bank = (sr) => { if (fsr === sr) return; fsr = sr; const e = M.edges; fb = []; for (let b = 0; b < nb; b++) { const w = []; let t = 0; for (let i = 0; i <= FN / 2; i++) { const f = (i * sr) / FN, v = Math.min((f - e[b]) / (e[b + 1] - e[b]), (e[b + 2] - f) / (e[b + 2] - e[b + 1])); if (v > 0) { w.push(i, v); t += v; } } if (!w.length) { w.push(Math.max(1, Math.round((e[b + 1] * FN) / sr)), 1); t = 1; } for (let i = 1; i < w.length; i += 2) w[i] /= t; fb.push(w); } };
    // ---- one stream = its own memory: conv rings, loudness peak, chosen mouth
    const fresh = () => { const n = dil.map((d, i) => ({ d, c: i ? W : C, r: Array.from({ length: 2 * d + 1 }, () => new Float32Array(i ? W : C)), p: 0 })); const s = { n, pk: -4.5, cell: 0, hold: 9, first: true, quiet: 0 }; return s; };
    function feat(s, x, at) {
      const mean = spectrum(x, at), e = Math.log10(mean + 1e-9); s.pk = Math.max(e, s.pk - 0.004, -4.5); const f = new Float32Array(C);
      for (let b = 0; b < nb; b++) { const w = fb[b]; let v = 0; for (let i = 0; i < w.length; i += 2) v += pw[w[i]] * w[i + 1]; f[b] = Math.max(-5, Math.min(1.5, Math.log10(v + 1e-9) - s.pk)); } f[nb] = Math.max(-5, Math.min(0.5, e - s.pk)); s.e = f[nb]; return f;
    }
    function net(s, f) {
      let x = new Float32Array(C); for (let i = 0; i < C; i++) x[i] = (f[i] - mm[i]) / ss[i];
      for (let l = 0; l < dil.length; l++) {
        const n = s.n[l], L = n.r.length, cin = n.c, w = conv[l].w, b = conv[l].b; if (s.first) for (const r of n.r) r.set(x); n.p = (n.p + 1) % L; n.r[n.p].set(x);
        const a = n.r[(n.p + 1) % L], m = n.r[(n.p + 1 + n.d) % L], y = new Float32Array(W);      // two dilations back, one back, now
        for (let o = 0; o < W; o++) { let v = b[o], q = o * cin * 3; for (let i = 0; i < cin; i++, q += 3) v += w[q] * a[i] + w[q + 1] * m[i] + w[q + 2] * x[i]; y[o] = v > 0 ? v : 0; }
        if (l) for (let o = 0; o < W; o++) y[o] += x[o]; x = y;
      }
      s.y = x; return x;
    }
    function step(s, x, at, k) {                                                              // one 20 ms hop: window = the FN samples from index at
      const f = feat(s, x, at); const y = net(s, f); s.first = false; const c = cal[k], z = new Float32Array(dim);
      for (let i = 0; i < dim; i++) { let v = head.b[c.at + i]; const q = (c.at + i) * W; for (let j = 0; j < W; j++) v += head.w[q + j] * y[j]; z[i] = c.mean[i] + (v - c.mean[i]) * c.gain[i] * P.gain * P.soft; }
      let v = head.b[c.clo]; for (let j = 0; j < W; j++) v += head.w[c.clo * W + j] * y[j]; const p = 1 / (1 + Math.exp(-v)); s.z = z; s.p = p; s.hold += HOP;
      s.quiet = s.e < P.qe ? s.quiet + HOP : 0;
      if (s.hold >= P.hold - 1e-6) {
        const rest = s.quiet >= P.qt - 1e-9, pen = p > P.clt ? p * 4 * P.cl : 0, cl = (1 - p) * 4 * P.cl, pr = s.cell; let best = 1e9, bj = pr;
        for (let j = 0; j < nc; j++) { let e = far[j] + P.ine * D2[j * nc + pr] - (j === pr ? P.sw : 0); if (rest) e += D2[j * nc]; else { e += M.closed[j] ? cl : pen; for (let i = 0, q = j * dim; i < dim && e < best; i++) { const d = cells[q + i] - z[i]; e += d * d; } } if (e < best) { best = e; bj = j; } }
        if (bj !== pr) { s.cell = bj; s.hold = 0; }
      }
      return s.cell;
    }
    const pickLead = (d) => { let k = 0; cal.forEach((c, i) => { if (c.lead <= d + 0.021) k = i; }); return k; };
    // ---- live
    let S = fresh(), own = null, src = null, buf = null, next = 0, last = -1e9, shown = 0, closeAt = 0; const st = { cell: 0, gap: 0, width: 0, chin: 0, open: 0, closed: true };
    const show = (j) => { shown = st.cell = j; st.gap = shape.gap[j]; st.width = shape.width[j]; st.chin = shape.chin[j] - shape.chin[0]; st.open = Math.min(1, st.gap / 36); st.closed = !!M.closed[j]; return j; }; show(0);
    function shut(now) {                                                                       // no voice: to rest through a real half-shut mouth
      if (!shown) { closeAt = now; return; } if (now - closeAt < 40) return; closeAt = now; let b = 0, bc = 1e9; for (let j = 0; j < nc; j++) { const e = D2[j * nc] + 0.8 * D2[j * nc + shown]; if (j !== shown && e < bc) { bc = e; b = j; } } show(D2[b * nc] < D2[shown * nc] ? b : 0); S.cell = shown;
    }
    function hear(an, now, delay) {
      if (!an) { if (src) { src = null; S = Object.assign(fresh(), { cell: shown }); } return shut(now); }
      const ac = an.context, sr = ac.sampleRate, t = ac.currentTime;
      if (src !== an || !own) {                                                                // a longer ear of our own behind the given analyser: a slow frame loses no sound
        src = an; S = Object.assign(fresh(), { cell: shown }); own = an; if (an.fftSize < 4096) { if (an._nehaEar) own = an._nehaEar; else try { own = ac.createAnalyser(); own.fftSize = 8192; an.connect(own); an._nehaEar = own; } catch (e) { own = an; } } buf = new Float32Array(own.fftSize); next = t;
      }
      bank(sr); if (t < next) return; own.getFloatTimeDomainData(buf); let n = Math.floor((t - next) / HOP + 1e-9) + 1; const max = Math.max(1, Math.floor((buf.length / sr - FN / sr) / HOP)); if (n > max) { next += (n - max) * HOP; n = max; }
      const k = pickLead(delay || 0); for (let i = 0; i < n; i++, next += HOP) step(S, buf, Math.round(buf.length - FN - (t - next) * sr), k); show(S.cell); closeAt = now;
    }
    // ---- a file known ahead: the best head, no delay of the sound
    function analyse(x, sr, opt) { bank(sr); const k = opt && opt.lead !== undefined ? pickLead(opt.lead) : pickLead(M.best), s = fresh(), hop = HOP * sr, n = Math.floor((x.length - hop) / hop) + 1, c = new Uint8Array(Math.max(0, n)); for (let i = 0; i < n; i++) { c[i] = step(s, x, Math.round((i + 1) * hop) - FN, k); if (opt && opt.trace) opt.trace(s); } return { cells: c, lead: cal[k].lead }; }
    function follow(tr, sec, now) { const i = Math.round((sec + tr.lead) / HOP) - 1; if (i < 0 || i >= tr.cells.length) return shut(now); show(tr.cells[i]); closeAt = now; }
    function draw(ctx) { const j = shown, B = M.box; ctx.drawImage(sprite, (j % M.cols) * cw, Math.floor(j / M.cols) * ch, cw, ch, B[0], B[1], B[2], B[3]); }
    return { hear, follow, analyse, draw, state: st, box: M.box, leads: M.leads.map((l) => l.lead), count: nc, cell: [cw, ch] };
  }
  async function load({ model, sprite }) {
    try {
      const [m, b] = await Promise.all([fetch(model).then((r) => (r.ok ? r.json() : null)), fetch(sprite).then((r) => (r.ok ? r.blob() : null)).then((x) => x && createImageBitmap(x))]); return m && b ? make({ model: m, sprite: b }) : null;
    } catch (e) { return null; }
  }
  const api = { make, load }; if (typeof module !== "undefined" && module.exports) module.exports = api; root.NehaLips = api;
})(typeof window !== "undefined" ? window : globalThis);
