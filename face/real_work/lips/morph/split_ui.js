/* 2026-12-12 split card (html.split, see split_ui.css): moves the end button into the labelled row and the mic into the text box, adds the
   main button, the speaker switch and the suggested topics. Runs before the card's own script; element ids are kept, so
   every handler there works unchanged. */
(() => {
  if (!document.documentElement.classList.contains("split")) return;
  const $ = (id) => document.getElementById(id), B = document.body;
  const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html) e.innerHTML = html; return e; };

  /* speaker switch: everything she says, whichever path plays it. Web Audio: each context's output goes through one gain
     node (analysers sit before it, so her lips keep moving while muted). Plain <audio>/<video>: their volume. */
  const SPK = { off: false, gains: [], els: new Set() };
  const AN = window.AudioNode && AudioNode.prototype, connect = AN && AN.connect;
  if (connect) AN.connect = function (dest, ...rest) {
    try {
      if (dest === this.context.destination && !(window.OfflineAudioContext && this.context instanceof OfflineAudioContext)) {
        let g = this.context.__hhOut;
        if (!g) { g = this.context.__hhOut = this.context.createGain(); g.gain.value = SPK.off ? 0 : 1; SPK.gains.push(g); connect.call(g, dest); }
        connect.call(this, g, ...rest); return dest;
      }
    } catch (e) {}
    return connect.call(this, dest, ...rest);
  };
  const AC = window.BaseAudioContext && window.AudioContext && AudioContext.prototype;
  const cms = AC && AC.createMediaElementSource;
  if (cms) AC.createMediaElementSource = function (m) { m.__hhGraph = true; SPK.els.delete(m); if (m.__hhVol != null) { m.volume = m.__hhVol; m.__hhVol = null; } return cms.call(this, m); };
  const quiet = (m) => {
    if (m.__hhGraph) return;
    if (SPK.off) { if (m.volume > 0) { m.__hhVol = m.volume; m.volume = 0; } if (m.volume > 0) { m.__hhMuted = !m.muted; m.muted = true; } }   // iOS: volume is read-only
    else { if (m.__hhVol != null) { m.volume = m.__hhVol; m.__hhVol = null; } if (m.__hhMuted) { m.muted = false; m.__hhMuted = false; } }
  };
  const play = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function () { if (!this.__hhGraph && !(this.tagName === "VIDEO" && this.id !== "live")) { SPK.els.add(this); if (SPK.off) quiet(this); } return play.apply(this, arguments); };
  const setSpeaker = (off) => {
    SPK.off = off;
    for (const g of SPK.gains) try { g.gain.setTargetAtTime(off ? 0 : 1, g.context.currentTime, 0.02); } catch (e) {}
    for (const id of ["live", "liveaudio"]) SPK.els.add($(id));
    for (const m of SPK.els) quiet(m);
    spk.classList.toggle("off", off); spk.setAttribute("aria-pressed", String(!off)); spk.title = off ? "Awaaz chalu karein" : "Awaaz band karein";
  };

  /* Speaker | End */
  const ctl = el("div", "ctl"), spk = el("button", "", '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 9.5v5h3.6L12 18V6L7.6 9.5z"/><path d="M15.5 9a4.2 4.2 0 0 1 0 6M18.3 6.5a8 8 0 0 1 0 11"/></svg>');
  spk.id = "spk"; spk.type = "button"; spk.setAttribute("aria-label", "Speaker"); spk.setAttribute("aria-pressed", "true"); spk.title = "Awaaz band karein";
  spk.addEventListener("click", () => setSpeaker(!SPK.off));
  for (const [b, t] of [[spk, "Speaker"]]) {
    const c = el("label", "c"); c.append(b, el("span", "", t)); ctl.append(c);
  }
  $("send").innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 19V5M5.5 11.5 12 5l6.5 6.5"/></svg>';
  /* 2026-12-16 owner, like WhatsApp: the mic sits in the text box, in the place of the send arrow while nothing is typed
     (split_ui.css swaps the two). Its handler and state classes come from embed.html. */
  const mic = $("mic"), sendBtn = $("send");
  sendBtn.after(mic);
  mic.after($("endbtn")); $("endbtn").title = "Call kaatein"; $("endbtn").setAttribute("aria-label", "Call kaatein");   // 2026-12-16 owner: the red end-call button beside the mic
  // on the direct link there is no widget to close: the call was over but the card went on saying "Neha sun rahi hai", with no way to start again
  $("endbtn").addEventListener("click", () => { document.body.classList.remove("sunti");
    if (window.parent === window) setTimeout(() => { const u = new URL(location.href); u.searchParams.delete("autostart"); location.replace(u.href); }, 900); });
  mic.addEventListener("mousedown", (e) => e.preventDefault());   // a tap leaves the focus (and the keyboard) as it was
  let sentAt = -1e9;
  sendBtn.addEventListener("click", (e) => { if (e.isTrusted) sentAt = performance.now(); });
  sendBtn.parentNode.addEventListener("click", (e) => {   // a double tap on send lands on the mic that replaced it: not a mute
    if (e.isTrusted && mic.contains(e.target) && performance.now() - sentAt < 450) { e.stopPropagation(); e.preventDefault(); }
  }, true);
  const micLabel = () => {
    const c = B.classList, t = c.contains("micoff") ? "Mic band hai, chalu karne ke liye dabayein" : c.contains("muted") ? "Mic chalu karein" : c.contains("speaking") ? "Neha ko rokein aur boliye" : "Mic band karein";
    if (mic.title !== t) { mic.title = t; mic.setAttribute("aria-label", t); }
  };
  /* the realtime call sets no .listening class (only the chained card does): its status line says when she listens */
  const status = $("status"), ear = () => B.classList.toggle("sunti", status.textContent === "listening");
  ear(); new MutationObserver(ear).observe(status, { childList: true, characterData: true, subtree: true });
  micLabel(); new MutationObserver(micLabel).observe(B, { attributes: true, attributeFilter: ["class"] });
  $("txt").placeholder = "Yahan type karein"; $("sizebtn").title = "Chhota karein";

  /* a button = the customer's own typed line; starts the conversation first when needed */
  let pending = null;
  const log = $("log"), started = () => log.querySelector(".msg.bot");
  const fire = (t) => { const keep = $("txt").value; $("txt").value = t; $("send").click(); if (keep) $("txt").value = keep; };
  function ask(t) {
    t = String(t || "").trim().slice(0, 160); if (!t) return;
    if (started()) return fire(t);
    pending = t;
    if (B.classList.contains("pre")) $("go").click();
  }
  window.__hhAsk = ask;
  const cta = el("button", "cta", "Book Test Drive"); cta.type = "button";
  cta.addEventListener("click", () => ask("Mujhe test drive book karni hai"));
  $("stage").after(cta, ctl);

  const TOPICS = [["Gaadi ki Price", "Gaadi ki price jaanni hai"], ["Book a Service", "Mujhe car service book karni hai"], ["Showroom kahan hai?", "Aapka showroom kahan hai?"], ["Kaunsi car lein?", "Mere liye kaunsi Toyota sahi rahegi?"]];
  const topics = el("div", "topics", "<small>Aap yeh pooch sakte hain</small>");
  for (const [l, t] of TOPICS) { const b = el("button", "", l); b.type = "button"; b.addEventListener("click", () => ask(t)); topics.append(b); }
  new MutationObserver(() => {
    if (!started()) return;
    if (!log.querySelector(".msg.user")) { if (log.lastElementChild !== topics) { log.append(topics); log.scrollTop = 1e9; } }   // under her greeting until the first question
    if (pending) { const t = pending; pending = null; setTimeout(() => fire(t), 350); }
  }).observe(log, { childList: true });
  /* her reply grows word by word: stay at the newest line, unless the customer scrolled up to read */
  let stick = true;
  log.tabIndex = 0; log.setAttribute("aria-label", "Baat-cheet");   // arrow keys / Page Up scroll it
  /* 2026-12-15: at the newest line, an older bubble of which only a sliver would show at the top edge is hidden; it is
     back as soon as the customer scrolls up. Never the newest message. */
  const edge = () => {
    const top = log.getBoundingClientRect().top, kids = [...log.children], last = kids.filter((k) => k !== topics).pop();
    for (const k of kids) {
      const q = k.getBoundingClientRect(), cut = stick && k !== last && k !== topics && q.top < top - 2 && q.bottom > top && q.bottom - top < 48;
      if (k.classList.contains("cut") !== cut) k.classList.toggle("cut", cut);
    }
    log.classList.toggle("more", log.scrollTop > 2);
  };
  log.addEventListener("scroll", () => { stick = log.scrollHeight - log.scrollTop - log.clientHeight < 24; edge(); }, { passive: true });
  const follow = () => { if (stick) log.scrollTop = 1e9; edge(); };
  new MutationObserver(follow).observe(log, { childList: true, subtree: true, characterData: true });
  new ResizeObserver(follow).observe(log);

  /* the page's "Ask Neha" board (widget.js) */
  window.addEventListener("message", (e) => {
    const h = new URLSearchParams(location.search).get("host");
    if (e.origin !== location.origin && e.origin !== h) return;
    if (e.data && e.data.type === "hhbot:ask") ask(e.data.text);
  });
})();
