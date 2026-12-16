/* Her real filmed mouths as window.__hhHG.lips, the mouth picture split_hg.js / split_real.js draw (2026-12-16, face/real_work/lips). Load after lips.js and split_hg.js.
   Files: /avatar_puppet/neha_lips.json, neha_mouths_hd.webp | neha_mouths_lo.webp. One missing, or ?lips=0: S.lips stays today's mouth.
   TYPED answers (the <audio> of the page): the sound is held back 0.17 s behind the analyser: 0.12 s so the net hears what comes,
   0.05 s (PIC) because a drawn picture reaches the screen that much later (measured 2026-12-16). Only the sound of live answers:
   the greeting and the filmed answers (S.say) follow audio.currentTime and stay undelayed. ?lipdelay=0.08 other value, 0 = never touch the sound.
   REALTIME voice: never delayed; the net's "no look-ahead" head answers. window.__hhHG.lips.dbg for checks. */
(() => {
  const q = new URLSearchParams(location.search); if (q.get("lips") === "0" || !window.NehaLips) return; const D = q.has("lipdelay") ? Math.max(0, Math.min(0.3, +q.get("lipdelay") || 0)) : 0.17, PIC = 0.05, B = document.body;
  const t0 = performance.now(), wait = setInterval(() => { const S = window.__hhHG; if (S && S.x && S.lips && S.x.voice) { clearInterval(wait); start(S); } else if (performance.now() - t0 > 30000) clearInterval(wait); }, 100);
  async function start(S) {
    const lite = (navigator.connection && navigator.connection.saveData) || performance.getEntriesByType("resource").some((e) => /hg_mouths_lo/.test(e.name));
    const L = await NehaLips.load({ model: "/avatar_puppet/neha_lips.json?v=2", sprite: "/avatar_puppet/neha_mouths_" + (lite ? "lo" : "hd") + ".webp?v=1" }); if (!L) return;
    // ---- the sound of typed answers: speaker analyser -> (straight | D s later) -> loudspeaker, changed over only while it is silent
    let line = null, late = false;
    const wire = () => { const K = window.__hhSPK; if (line || !D || !K || !K.an) return; try { const an = K.an, ac = an.context, dry = ac.createGain(), wet = ac.createGain(), dl = ac.createDelay(0.5), out = ac.createGain(); dl.delayTime.value = D; wet.gain.value = 0; an.disconnect(); an.connect(dry); an.connect(dl); dl.connect(wet); dry.connect(out); wet.connect(out); out.connect(ac.destination); line = { dry, wet, ac }; cutter(K.el); } catch (e) { line = { err: String(e) }; try { K.an.connect(K.an.context.destination); } catch (x) {} } };
    // barge-in, pause, a new question: what still waits in the delay (0.17 s) is thrown away, so she is quiet at once. A clip that simply ends plays out
    let on = false, shut = -9; const cutter = (a) => { if (!a) return; on = !a.paused && !a.ended;
      const cut = () => { if (!on || a.ended) return; on = false; if (!late || !line || line.err) return; const t = line.ac.currentTime; shut = t; line.wet.gain.cancelScheduledValues(t); line.wet.gain.setTargetAtTime(0, t, 0.004); line.cuts = (line.cuts || 0) + 1; };
      a.addEventListener("pause", cut); a.addEventListener("emptied", cut); a.addEventListener("ended", () => { on = false; });
      a.addEventListener("playing", () => { on = true; if (shut < 0 || !line || line.err) return; const t = Math.max(line.ac.currentTime, shut + D); shut = -9; if (late) { line.wet.gain.cancelScheduledValues(0); line.wet.gain.setValueAtTime(0, line.ac.currentTime); line.wet.gain.setTargetAtTime(1, t, 0.003); } }); };
    const route = (on) => { if (!line || line.err || late === on) return; late = on; const t = line.ac.currentTime; for (const [g, v] of [[line.dry, on ? 0 : 1], [line.wet, on ? 1 : 0]]) { g.gain.cancelScheduledValues(t); g.gain.setTargetAtTime(v, t, 0.003); } };
    const playing = () => { const k = window.__hhSPK; return !!(k && k.el && !k.el.paused && !k.el.ended); };
    const watch = () => { requestAnimationFrame(watch); wire(); if (playing() || S.say) route(!S.say); }; requestAnimationFrame(watch);
    // ---- the mouth picture
    const [W, H] = L.cell.map(Math.round), b = L.box; let ear = null, till = 0, k = null;
    const lips = { W, H, box: b, jaw: 0, open: 0, ready: () => true, dbg: { L, delay: () => (late ? D : 0), line: () => line },
      paint(x, o, w, now) {
        const v = S.x.voice(), sp = B.classList.contains("speaking"), typed = v && v === window.__hhVoiceEl, d = typed && late ? D : 0; if (sp && v && !S.say) { ear = { v, d }; till = now + d * 1000 + 80; }
        L.hear(now < till && ear ? ear.v : null, now, ear ? Math.max(0, ear.d - PIC) : 0); lips.open = L.state.open; const c = L.state.rev === undefined ? "r" + L.state.cell : "m" + L.state.rev;
        if (c !== k || lips.k !== k) { x.setTransform(W / b[2], 0, 0, H / b[3], (-b[0] * W) / b[2], (-b[1] * H) / b[3]); x.clearRect(b[0], b[1], b[2], b[3]); L.draw(x, now); } return (lips.k = k = c);
      } };
    if (S.T) S.T.key = ""; S.lips = lips;
  }
})();
