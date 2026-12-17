/* 2026-12-16 owner: the request form (car / service / insurance) opens beside the card only at the END: she asks by voice, reads
   the details back, and on the customer's yes to that it opens filled in. The server decides (llm/popup.py confirmed()): the
   answer to the turn with the yes carries `open`, and so does book_request (s2s.js calls __hhPopup.open); the second one only refills. The server files it once, also when nobody presses the button.
   Every customer turn in the chat (typed or spoken, either voice route) goes to POST /popup
   (llm/popup.py decides). The website's page shows the form when it has room (widget.js); else it lies over the chat here,
   never over her video. Closed with the cross or the link, it stays closed until the customer asks again. */
(function boot(n) {
  // the card's own script sets __hhCard after its first loads: on 3 of 8 page loads this file ran before that and gave up, so no form opened (2026-12-16)
  const C = window.__hhCard, log = document.getElementById("log"); if (new URLSearchParams(location.search).get("popup") === "0") return;
  if (!C || !log) { if (n < 1200) setTimeout(boot, 50, n + 1); return; }
  const post = (u, b) => fetch(u, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(b) }).then(async (r) => ({ ok: r.ok, data: await r.json().catch(() => ({})) }));
  let cur = "", want = "", own = null, id = 0, ack = 0, box = null, lib = null, poll = 0, auto = 0, openedAt = 0;
  const side = (act, x) => C.toHost(Object.assign({ type: "hhbot:popup", act }, x));
  const load = () => (lib ||= new Promise((ok, no) => { const s = document.createElement("script"); s.src = "/leadform.js"; s.onload = ok; s.onerror = () => { lib = null; no(); }; document.head.append(s); }));
  setTimeout(() => (window.requestIdleCallback || setTimeout)(() => load().catch(() => {})), 3000);
  const on = { send: (v) => send(v), change: (v) => have(v), close: () => { closed(); own = null; side("gone"); } };
  const closed = () => { if (!cur) return; post("/popup", { session_id: C.sid(), closed: cur }).catch(() => {}); C.note("The customer closed the request form on the screen. Do not ask for booking details unless they bring it up again."); cur = ""; };
  const have = (v) => { if (!cur) return; post("/popup", { session_id: C.sid(), opened: cur, have: v }).catch(() => {}); clock(); C.note("The customer changed the form on the screen (these details now count, do not ask for them): " + JSON.stringify(v)); };
  const clock = () => { clearTimeout(auto); auto = setTimeout(ask, 93000); };   // the server files a form nobody sends after 90 s: then it says thank you here too
  async function inline(form) {
    try { await load(); } catch (e) { return; } if (cur !== form.kind) return;
    if (!box) { const st = document.createElement("style"); st.textContent = ".hhfbox{position:absolute;left:10px;right:10px;bottom:calc(10px + env(safe-area-inset-bottom,0px));z-index:9;max-width:420px;margin:0 auto;pointer-events:none;--hhx:0;--hhy:18px;--hha:.84}body.mini .hhfbox{display:none}"; document.head.append(st); box = document.createElement("div"); box.className = "hhfbox"; document.body.append(box); }
    const s = document.getElementById("stage").getBoundingClientRect(), wide = s.height > innerHeight * 0.8; box.style.left = wide && s.width < innerWidth * 0.7 ? s.right + 10 + "px" : ""; box.style.setProperty("--hhmax", Math.max(230, innerHeight - (wide ? 20 : s.bottom + 16)) + "px");
    if (own) own.remove(); own = window.__hhLeadForm(box, form, on); box.lastChild.style.maxHeight = "var(--hhmax)";
  }
  function open(form) {
    if (!form || !form.kind) return;
    const left = form.prefill || {};
    if (cur === form.kind && !form.filed) { tell("fill", { values: left }); clock(); return; }   // already on the screen (the customer's words and her tool both opened it)
    if (own) { own.close(true); own = null; } cur = form.kind; want = ""; openedAt = performance.now(); clock();
    if (form.filed) { const k = cur; setTimeout(() => { if (cur === k) sent(); }, 2600); }   // chained card: the lead is saved already, the form only shows it
    else C.note("The request form (" + cur + ") is now open on the customer's screen, filled with the details they confirmed: " + JSON.stringify(left) + ". Nothing is filed yet. Do not ask for these details again and do not read them out again. Tell them only to check it and press \"Request bhejiye\". If they change a detail by voice, the form follows. Call book_request again only when they say to send it (\"bhej do\", \"submit kar do\"). Never ask for a day or time.");
    const n = ++id; if (!C.hosted) return void inline(form);
    ack = 0; side("open", { id: n, form }); setTimeout(() => { if (ack !== n && n === id) inline(form); }, 160);   // the page has no room for it, or an older widget.js
  }
  const sent = () => { cur = ""; clearTimeout(poll); clearTimeout(auto); tell("result", { result: { ok: true } }); };
  const tell = (act, x) => { if (own) { if (act === "fill") own.fill(x.values); if (act === "result") own.result(x.result); if (act === "close") { own.close(true); own = null; } } else side(act, x); };
  // realtime voice: one thank-you, the one she speaks (its words are the bubble); the card used to write a second one of its own (2026-12-16)
  function thank(d) {
    const X = window.__hhS2SX, api = C.rt() && X && X.api;
    if (api && api.note) api.note("The customer just sent the request form on the screen; it is saved. Do not ask for those details again. Say exactly this and nothing more: \"" + d.say + "\"");
    else C.after(d).catch(() => {});
  }
  async function send(v) {
    let r; try { r = await post("/lead/popup", Object.assign({ session_id: C.sid() }, v)); } catch (e) { r = { ok: false, data: {} }; }
    tell("result", { result: { ok: r.ok && !!r.data.ok, fields: r.data.fields } }); if (r.ok && r.data.ok) { cur = ""; clearTimeout(auto); thank(r.data); }
  }
  window.addEventListener("message", (e) => {
    if (e.source !== window.parent || !C.trusted(e)) return; const d = e.data || {};
    if (d.type === "hhbot:popup_ok") ack = d.id; if (d.type === "hhbot:popup_send" && d.v) send(d.v); if (d.type === "hhbot:popup_have" && d.v) have(d.v); if (d.type === "hhbot:popup_closed") closed();
  });
  async function heard(t, at, cut) {
    if (!C.sid()) return; const r = await post("/popup", { session_id: C.sid(), text: t, opened: cur, rt: C.rt(), early: !!cur && at < openedAt, cut: !!cut }).catch(() => null), d = r && r.ok ? r.data : {};
    if (d.wait && !cur) want = d.wait;
    if (d.open) open(d.open); else if (cur && d.fill && Object.keys(d.fill).length) { tell("fill", { values: d.fill }); clock(); }
    if (d.close && cur) { cur = ""; clearTimeout(auto); tell("close", {}); C.note("The customer cancelled the request; the form is closed and nothing was sent. Do not ask for booking details unless they bring it up again."); }
    if (d.done && cur && !d.open) { cur = ""; clearTimeout(poll); clearTimeout(auto); setTimeout(() => tell("result", { result: { ok: true } }), 700); if (d.number) C.booked(d); }
  }
  /* filed by voice or by the server's clock while the form is open (or, chained card, before it opens): asked once, a moment after each of her lines */
  async function ask() {
    const k = cur, w = cur ? "" : want; if ((!k && !w) || !C.sid()) return;
    const q = await post("/popup", Object.assign({ session_id: C.sid(), text: "" }, k ? { opened: k } : { wait: w })).catch(() => null), d = q && q.ok ? q.data : {};
    if (k && cur === k && d.done) { sent(); C.note("The request on the screen form is now saved and sent. Do not call book_request for it again."); }
    if (w && !cur && want === w && d.open) open(d.open);
  }
  function check() { clearTimeout(poll); if (cur || want) poll = setTimeout(ask, 900); }
  new MutationObserver((ms) => { for (const m of ms) {
    const el = m.target.nodeType === 3 ? m.target.parentElement : [...m.addedNodes].find((x) => x.classList && x.classList.contains("user")) || m.target;
    if (!el || !el.classList || !el.classList.contains("user")) { if (cur || want) check(); continue; } el._pt ||= performance.now(); const t = el.textContent.trim(); if (t.length < 3 || el._pf === t) continue;   // "…" while the words are on their way
    el._pf = t; heard(t, el._pt, el._cut);
  } }).observe(log, { childList: true, subtree: true, characterData: true });
  const last = [...log.querySelectorAll(".msg.user")].pop(); if (last && last.textContent.trim().length > 2) { last._pf = last.textContent.trim(); heard(last._pf, 0); }
  window.__hhPopup = { open, get cur() { return cur; } };
})(0);
