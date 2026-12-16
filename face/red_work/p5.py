s=open('mkv3.py',encoding='utf-8').read()
def r(x,y,c=1):
    global s; assert s.count(x)==c,(s.count(x),x); s=s.replace(x,y)
k=s.index("mid='''")
s=s[:k]+'''a=r(a,'const d = SAY[norm(text)]; let p = "";','let p = "";')
a=r(a,'if (!d || p !== "openai" ||','if (p === "openai" && S.met !== undefined && libStart(text, audio)) return true;\\n    const d = SAY[norm(text)];\\n    if (!d || p !== "openai" ||')
a=r(a,'S.stop = () => { S.say = null; };','S.stop = () => { const s = S.say; S.say = null; if (s && s.lib) libEnd(s); };')
'''+s[k:]
r('''  function talkOn() {''','''  /* 2026-12-12 owner "har jawab me proper reaction, HeyGen se": the most asked questions have a fixed answer in a fixed voice clip, so
     HeyGen rendered her really saying exactly that (hg_lib.json: clip -> [sentence, start, length]...; face/red_work/mklib.py, libjson.py).
     The take follows the sentence's audio clock. Until it is loaded the calm body answers, and it dissolves in, in step. A changed
     answer (new price) has other words: no take matches and the calm body speaks it. */
  const L = S.L = { c: {}, used: [] }, bare = (t) => norm(t).replace(/[^\\p{L}\\p{N}]+/gu, " ").trim().replace(/^ji /, "");
  fetch("/avatar_clips/hg_lib.json?set=neha_lp").then((r) => (r.ok ? r.json() : null)).then((j) => { if (!j) return; for (const c in j) L.c[c] = j[c].map((x) => [bare(x[0]), x[1], x[2], x[0]]);
    const pre = Object.keys(L.c).slice(0, navigator.connection && navigator.connection.saveData ? 0 : 4); setTimeout(async () => { for (const c of pre) await fetch(url(c), { priority: "low" }).then((r) => r.blob()).catch(() => {}); }, 12000); }).catch(() => {});   // the suggested topics first
  S.lib = (answer) => { const t = bare(answer); for (const c in L.c) if (L.c[c].map((x) => x[0]).join(" ") === t) return L.c[c].map((x) => x[3]); return null; };   // the sentences of a whole answer (realtime route)
  const vis = () => V[S.f], onLib = () => L.c[S.cur] && vis().dataset.n === S.cur;
  function libStart(text, audio) {
    if (!ok() || !T.st || !mouths) return false; const t = bare(text), cur = L.next && performance.now() - L.at < 1500 ? L.next : null; let c = null, k = 0;
    if (cur && L.c[cur[0]][cur[1]] && L.c[cur[0]][cur[1]][0] === t) [c, k] = cur; else for (const n in L.c) if (L.c[n][0][0] === t && !S.bad[n]) { c = n; break; }
    if (!c || S.bad[c]) return false;
    const d = L.c[c][k], s = S.say = { text, audio, lib: c, k, up: S.cur === c && onLib() }; let v = s.up ? vis() : null; L.next = null; S.met = 1;
    if (!v) {
      v = V[S.f === 1 ? 2 : 1]; v.loop = false; v.onended = null; v.onseeked = null; v.onerror = () => { S.bad[c] = 1; if (S.say === s) { S.say = null; } };
      if (v.dataset.n !== c) { v.dataset.n = c; v.src = url(c); }
    }
    s.v = v; let seekAt = 0;
    const tick = () => {
      if (S.say !== s) return; requestAnimationFrame(tick);
      if (audio.duration && isFinite(audio.duration) && Math.abs(audio.duration - d[2]) > 0.25) { S.say = null; if (s.up) play("idle", true); L.log = "other audio " + c; return; }   // not the clip she was filmed on
      if (v.readyState < 1) return; const t2 = d[1] + Math.min(d[2], audio.currentTime || 0), e = v.currentTime - t2, go = !audio.paused && audio.currentTime > 0, now = performance.now();
      if (v.seeking) return;
      if (Math.abs(e) > (s.up ? 0.25 : 0.12) && now - seekAt > 400) { seekAt = now; v.currentTime = Math.max(0, t2 + (go && !s.up && k + audio.currentTime > 0.3 ? 0.12 : 0)); return; }
      if (go) { v.playbackRate = (audio.playbackRate || 1) * Math.max(0.8, Math.min(1.2, 1 - e * 2)); if (v.paused) v.play().catch(() => {}); } else if (!v.paused && audio.currentTime > 0) v.pause();
      if (!s.up && go && v.readyState >= 3 && Math.abs(e) < 0.12) {                                         // loaded and in step: show it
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
  function talkOn() {''')
r('''    if (S.say) return talkOff();
    if (sp) {''','''    if (S.say && (!S.say.lib || S.say.up)) return talkOff();
    if (sp && onLib()) { if (!L.next || now - L.at < 600) return talkOff(); L.next = null; }                   // between two sentences of one take
    if (sp) {''')
r('''    if (!S.cur || (S.cur === "greet" && V[S.f].paused)) return void play("idle", true);''','''    if (!S.cur || ((S.cur === "greet" || (onLib() && !S.say)) && V[S.f].paused)) return void play("idle", true);''')
open('mkv3.py','w',encoding='utf-8').write(s)
