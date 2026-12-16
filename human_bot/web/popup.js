/* 2026-12-16 owner: "gaadi leni hai" / "service karani hai" / "insurance" opens a short request form at once, beside the card,
   and nothing on the card notices. Every customer turn in the chat (typed or spoken, either voice route) goes to POST /popup
   (llm/popup.py decides). The website's page shows the form when it has room (widget.js); else it lies over the chat here,
   never over her video. Closed with the cross or the link, it stays closed until the customer asks again. */
(function boot(n) {
  // the card's own script sets __hhCard after its first loads: on 3 of 8 page loads this file ran before that and gave up, so no form opened (2026-12-16)
  const C = window.__hhCard, log = document.getElementById("log"); if (new URLSearchParams(location.search).get("popup") === "0") return;
  if (!C || !log) { if (n < 1200) setTimeout(boot, 50, n + 1); return; }
  const post = (u, b) => fetch(u, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(b) }).then(async (r) => ({ ok: r.ok, data: await r.json().catch(() => ({})) }));
  let cur = "", own = null, id = 0, ack = 0, box = null, lib = null, poll = 0;
  const side = (act, x) => C.toHost(Object.assign({ type: "hhbot:popup", act }, x));
  const load = () => (lib ||= new Promise((ok, no) => { const s = document.createElement("script"); s.src = "/leadform.js"; s.onload = ok; s.onerror = () => { lib = null; no(); }; document.head.append(s); }));
  setTimeout(() => (window.requestIdleCallback || setTimeout)(() => load().catch(() => {})), 3000);
  const on = { send: (v) => send(v), change: (v) => have(v), close: () => { closed(); own = null; side("gone"); } };
  const closed = () => { if (!cur) return; post("/popup", { session_id: C.sid(), closed: cur }).catch(() => {}); C.note("The customer closed the request form on the screen. Do not ask for booking details unless they bring it up again."); cur = ""; };
  const have = (v) => { if (!cur) return; post("/popup", { session_id: C.sid(), opened: cur, have: v }).catch(() => {}); C.note("The customer typed this in the form on the screen (do not ask for it again): " + JSON.stringify(v)); };
  async function inline(form) {
    try { await load(); } catch (e) { return; } if (cur !== form.kind) return;
    if (!box) { const st = document.createElement("style"); st.textContent = ".hhfbox{position:absolute;left:10px;right:10px;bottom:calc(10px + env(safe-area-inset-bottom,0px));z-index:9;max-width:420px;margin:0 auto;pointer-events:none;--hhx:0;--hhy:18px;--hha:.84}body.mini .hhfbox{display:none}"; document.head.append(st); box = document.createElement("div"); box.className = "hhfbox"; document.body.append(box); }
    const s = document.getElementById("stage").getBoundingClientRect(), wide = s.height > innerHeight * 0.8; box.style.left = wide && s.width < innerWidth * 0.7 ? s.right + 10 + "px" : ""; box.style.setProperty("--hhmax", Math.max(230, innerHeight - (wide ? 20 : s.bottom + 16)) + "px");
    if (own) own.remove(); own = window.__hhLeadForm(box, form, on); box.lastChild.style.maxHeight = "var(--hhmax)";
  }
  function open(form) {
    if (own) { own.close(true); own = null; } cur = form.kind;
    C.note("A request form (" + cur + ") is now on the customer's screen and fills itself from what they say; already in it: " + JSON.stringify(form.prefill || {}) + ". Do not ask them to fill it. Ask only for what is missing of name, mobile number, " + (cur === "insurance" ? "insurance type and model" : cur === "service" ? "service and service centre" : "model and showroom") + ", one at a time; never ask for a day or time. When they say to book (\"booking kar do\") and name and mobile are known, call book_request at once and say the number back in your closing line."); const n = ++id; if (!C.hosted) return void inline(form);
    ack = 0; side("open", { id: n, form }); setTimeout(() => { if (ack !== n && n === id) inline(form); }, 160);   // the page has no room for it, or an older widget.js
  }
  const tell = (act, x) => { if (own) { if (act === "fill") own.fill(x.values); if (act === "result") own.result(x.result); if (act === "close") { own.close(true); own = null; } } else side(act, x); };
  async function send(v) {
    let r; try { r = await post("/lead/popup", Object.assign({ session_id: C.sid() }, v)); } catch (e) { r = { ok: false, data: {} }; }
    tell("result", { result: { ok: r.ok && !!r.data.ok, fields: r.data.fields } }); if (r.ok && r.data.ok) { cur = ""; C.after(r.data).catch(() => {}); }
  }
  window.addEventListener("message", (e) => {
    if (e.source !== window.parent || !C.trusted(e)) return; const d = e.data || {};
    if (d.type === "hhbot:popup_ok") ack = d.id; if (d.type === "hhbot:popup_send" && d.v) send(d.v); if (d.type === "hhbot:popup_have" && d.v) have(d.v); if (d.type === "hhbot:popup_closed") closed();
  });
  async function heard(t) {
    if (!C.sid()) return; const r = await post("/popup", { session_id: C.sid(), text: t, opened: cur, rt: C.rt() }).catch(() => null), d = r && r.ok ? r.data : {};
    if (d.open) open(d.open); else if (cur && d.fill && Object.keys(d.fill).length) tell("fill", { values: d.fill });
    if (d.done && cur) { cur = ""; clearTimeout(poll); setTimeout(() => tell("result", { result: { ok: true } }), 700); C.booked(d); }
  }
  /* booked by voice while the form is open: asked once, a moment after each of her lines */
  function check() { clearTimeout(poll); if (cur) poll = setTimeout(async () => { if (!cur) return; const q = await post("/popup", { session_id: C.sid(), text: "", opened: cur }).catch(() => null); if (cur && q && q.data.done) { cur = ""; tell("result", { result: { ok: true } }); } }, 900); }
  new MutationObserver((ms) => { for (const m of ms) {
    const el = m.target.nodeType === 3 ? m.target.parentElement : [...m.addedNodes].find((x) => x.classList && x.classList.contains("user")) || m.target;
    if (!el || !el.classList || !el.classList.contains("user")) { if (cur) check(); continue; } const t = el.textContent.trim(); if (t.length < 3 || el._pf === t) continue;   // "…" while the words are on their way
    el._pf = t; heard(t);
  } }).observe(log, { childList: true, subtree: true, characterData: true });
  const last = [...log.querySelectorAll(".msg.user")].pop(); if (last && last.textContent.trim().length > 2) { last._pf = last.textContent.trim(); heard(last._pf); }
  window.__hhPopup = { open, get cur() { return cur; } };
})(0);
