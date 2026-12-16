/* Request form beside Neha's card (2026-12-16 owner: new car / test drive, service, insurance). Draws one small form in the
   box it is given: in the website's page (widget.js) or over the card's own chat (popup.js). Light on purpose: no library, no
   picture; only opacity and transform move, so her video keeps every frame.
   __hhLeadForm(box, {kind, options, prefill, filed}, {send(values), close()}) -> {fill, result, close, remove} */
window.__hhLeadForm = (() => {
  // 2026-12-16 owner: the same clear dark glass as the "Neha se poochhiye" board (widget.js). --hha = how dark (over the chat: darker)
  const CSS = `
.hhf{pointer-events:auto;contain:content;display:flex;flex-direction:column;box-sizing:border-box;width:100%;max-height:min(640px,calc(100vh - 40px));background:linear-gradient(140deg,rgba(255,255,255,.16),rgba(255,255,255,.02) 40%),rgba(16,17,22,var(--hha,.62));-webkit-backdrop-filter:blur(14px) saturate(1.4);backdrop-filter:blur(14px) saturate(1.4);border:1px solid rgba(255,255,255,.32);color:#fff;border-radius:26px;box-shadow:0 24px 60px rgba(0,0,0,.35),inset 0 1px 0 rgba(255,255,255,.28);font:400 14px/1.35 "Segoe UI",Inter,system-ui,sans-serif;opacity:0;transform:translate3d(var(--hhx,-14px),var(--hhy,0),0);transition:opacity .24s ease,transform .32s cubic-bezier(.2,.8,.2,1);will-change:opacity,transform}
.hhf.in{opacity:1;transform:none}
.hhf *{box-sizing:border-box;font-family:inherit}
.hhf .t{display:flex;align-items:center;gap:12px;padding:16px 16px 6px}
.hhf .t svg{flex:none;width:42px;height:42px;padding:10px;border-radius:12px;background:#eb0a1e;fill:none;stroke:#fff;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.hhf .t b{flex:1;font-size:18px;font-weight:700;letter-spacing:-.01em}
.hhf .x{all:unset;box-sizing:border-box;width:34px;height:34px;border-radius:50%;border:1px solid rgba(255,255,255,.3);background:rgba(0,0,0,.35);display:grid;place-items:center;cursor:pointer;font-size:13px;color:#fff}
.hhf .x:hover{background:#eb0a1e}
.hhf form{padding:4px 16px 14px;overflow-y:auto;overscroll-behavior:contain;margin:0;scrollbar-width:thin;scrollbar-color:rgba(255,255,255,.4) transparent}
.hhf label,.hhf .lb{display:block;font-size:12.5px;font-weight:600;color:#fff;margin:9px 0 4px}
.hhf label i{font-style:normal;font-weight:400;color:rgba(255,255,255,.85)}
.hhf input,.hhf select{width:100%;height:42px;border:1px solid rgba(255,255,255,.34);border-radius:12px;background:rgba(0,0,0,.3);color:#fff;color-scheme:dark;font-size:16px;padding:0 12px;outline:none;margin:0;transition:background-color .5s ease,border-color .5s ease}
.hhf select option{background:#1b1c21;color:#fff}
.hhf .au{background:rgba(22,140,74,.75);border-color:#5fe39a}
.hhf input::placeholder{color:rgba(255,255,255,.78);opacity:1}
.hhf input:focus,.hhf select:focus{border-color:#fff;box-shadow:0 0 0 2px rgba(255,255,255,.28)}
.hhf .bad{border-color:#ff8d96;box-shadow:0 0 0 1px #ff8d96}
.hhf .e{color:#ffc4c8;font-weight:600;font-size:12.5px;margin-top:3px}.hhf .e:empty{display:none}
.hhf .seg{display:flex;gap:6px;border-radius:12px}
.hhf .seg button{flex:1;height:38px;border:1px solid rgba(255,255,255,.34);border-radius:12px;background:rgba(0,0,0,.3);color:#fff;font-size:13px;font-weight:600;cursor:pointer;padding:0 6px}
.hhf .seg button[aria-pressed=true]{background:#fff;border-color:#fff;color:#14151a}
.hhf .go{width:100%;height:46px;margin-top:14px;border:0;border-radius:999px;background:#eb0a1e;color:#fff;font-size:15.5px;font-weight:700;cursor:pointer}
.hhf .go:hover{background:#c90819}.hhf .go:disabled{opacity:.6;cursor:default}
.hhf .no{all:unset;display:block;margin:8px auto 0;padding:4px 10px;font-size:13px;color:#fff;text-decoration:underline;text-underline-offset:3px;cursor:pointer}
.hhf .n{font-size:12px;color:rgba(255,255,255,.88);margin:6px 0 0;text-align:center}
.hhf :is(button,.x,.no):focus-visible{outline:2px solid #fff;outline-offset:2px}
.hhf .ok{padding:14px 18px 22px;font-size:15px}
@supports not ((backdrop-filter:blur(1px)) or (-webkit-backdrop-filter:blur(1px))){.hhf{background:rgba(16,17,22,.92)}}
@media(prefers-reduced-motion:reduce){.hhf{transition:opacity .01s;transform:none}}`;
  const ICON = { car: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="2.4"/><path d="M3.4 10.5l6.3.8M20.6 10.5l-6.3.8M12 14.4V21"/>',
    service: '<path d="M14.5 6.5a4.5 4.5 0 0 0-6 5.6L3.5 17a2.1 2.1 0 0 0 3 3l5-5a4.5 4.5 0 0 0 5.6-6l-2.8 2.8-2.6-2.6z"/>',
    insurance: '<path d="M12 3l7.500 2.800v5.700c0 4.500-3 7.800-7.500 9.500-4.500-1.700-7.500-5-7.500-9.500V5.800zM8.800 12l2.300 2.300 4.300-4.500"/>' };
  const TITLE = { car: "Nayi gaadi / Test drive", service: "Service booking", insurance: "Insurance" };
  const F = {
    name: { l: "Naam", ac: "name", ph: "Aapka naam" },
    phone: { l: "Mobile number", ac: "tel-national", type: "tel", im: "numeric", ph: "10 digit number" },
    email: { l: "Email", opt: 1, ac: "email", type: "email", ph: "naam@example.com" },
    reg: { l: "Gaadi ka number", opt: 1, ph: "DL01AB1234", up: 1 },
    model: { l: "Kaun sa model", pick: "Model chuniye" },
    service: { l: "Kaun si service", pick: "Service chuniye" },
    place: { l: "Location", pick: "Location chuniye" },
    itype: { l: "Kya chahiye", seg: 1 },
    when: { l: "Kab", opt: 1, ph: "Din / time" },
    budget: { l: "Budget", opt: 1, ph: "Jaise 15 lakh" },
    want: { l: "Kya chahiye", seg: [["test_drive", "Test drive"], ["buy", "Gaadi kharidni hai"]] },
  };
  const ASK = { car: ["want", "name", "phone", "model", "place"], service: ["name", "phone", "service", "place"], insurance: ["itype", "name", "phone", "model", "reg", "email"] };
  const el = (t, c, x) => { const e = document.createElement(t); if (c) e.className = c; if (x) e.textContent = x; return e; };
  return (box, form, on) => {
    const root = box.getRootNode(), at = root.head || root;
    if (!at.querySelector("style.hhf-css")) { const s = el("style", "hhf-css"); s.textContent = CSS; at.append(s); }
    const f = el("section", "hhf"), top = el("div", "t"), x = el("button", "x", "✕"), body = el("form"), V = { want: "test_drive" }, I = {}, E = {}, uid = "hhf" + Math.random().toString(36).slice(2, 7);
    f.setAttribute("role", "dialog"); f.setAttribute("aria-label", TITLE[form.kind]); x.type = "button"; x.setAttribute("aria-label", "Form band karein");
    top.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true">' + ICON[form.kind] + "</svg>"; top.append(el("b", "", TITLE[form.kind]), x); body.noValidate = true; f.append(top, body);
    const L = ASK[form.kind].concat(["model", "when", "budget"].filter((k) => !ASK[form.kind].includes(k) && (form.prefill || {})[k]));   // also what else the customer told her
    for (const k of L) {
      const d = F[k], id = uid + k, lab = el(d.seg ? "div" : "label", d.seg ? "lb" : "", d.l), err = el("div", "e"); err.id = id + "e"; E[k] = err; if (d.opt) lab.append(el("i", "", " (optional)"));
      let c;
      if (d.seg) {
        c = el("div", "seg"); c.setAttribute("role", "group"); c.setAttribute("aria-label", d.l);
        for (const [v, t] of d.seg === 1 ? form.options[k].map((o) => [o, o]) : d.seg) { const b = el("button", "", t); b.type = "button"; b.dataset.v = v; b.addEventListener("click", () => { put(k, v); typed(); }); c.append(b); }
      } else {
        lab.htmlFor = id; c = el(d.pick ? "select" : "input"); c.id = id; c.setAttribute("aria-describedby", err.id);
        if (d.pick) { const o = new Option(d.pick, ""); c.append(o, ...form.options[k].map((v) => new Option(v, v))); } else { c.type = d.type || "text"; c.placeholder = d.ph; c.maxLength = k === "email" ? 180 : k === "phone" ? 15 : 50; if (d.ac) c.autocomplete = d.ac; if (d.im) c.inputMode = d.im; }
        c.addEventListener(d.pick ? "change" : "input", () => { typed(); V[k] = d.up ? c.value.toUpperCase() : c.value; c.classList.remove("bad"); err.textContent = ""; });
      }
      I[k] = c; body.append(lab, c, err);
    }
    const go = el("button", "go", "Request bhejiye"), no = el("button", "no", "Abhi nahi bharna"), all = el("div", "e"); go.type = "submit"; no.type = "button"; all.setAttribute("role", "alert");
    // 2026-12-16 owner: it opens at the end, filled in, to be checked; filed = the chained card has sent it already and only shows it
    const P = form.prefill || {}, hint = form.filed ? "Yeh request bhej di gayi hai." : ASK[form.kind].some((k) => !F[k].opt && k !== "want" && !P[k]) ? "Jo khaali hai woh bhar dijiye, phir Request bhejiye." : "Details dekh lijiye, phir Request bhejiye.";
    if (form.filed) { go.disabled = true; go.textContent = "Bhej di gayi ✓"; no.style.display = "none"; }
    body.append(all, go, no, el("p", "n", hint));
    function put(k, v) { V[k] = v; if (F[k].seg) { for (const b of I[k].children) b.setAttribute("aria-pressed", String(b.dataset.v === v)); } else I[k].value = v; I[k].classList.remove("bad"); E[k].textContent = ""; }
    const bad = (m) => { let first = null; for (const k in m) if (I[k]) { E[k].textContent = m[k]; I[k].classList.add("bad"); first ||= I[k]; } if (first) (F_seg(first) || first).focus(); }, F_seg = (c) => c.classList.contains("seg") && c.firstChild;
    let gone = false, busy = 0, tt = 0;
    function typed() { clearTimeout(tt); tt = setTimeout(() => { if (!gone && on.change && body.isConnected) on.change(Object.fromEntries(Object.entries(V).filter((e) => e[1] && I[e[0]]))); }, 900); }
    const api = {
      fill(v) { for (const k in v) if (I[k] && v[k]) { put(k, v[k]); if (!F[k].seg) { I[k].classList.add("au"); setTimeout(() => I[k].classList.remove("au"), 1400); } } },   // what the customer just said (a short green tint shows it)
      result(r) {
        clearTimeout(busy); go.disabled = false; go.textContent = "Request bhejiye";
        if (r.ok) { body.remove(); const d = el("div", "ok", "Shukriya! Aapki request mil gayi. Team aapko jaldi call karegi."); d.setAttribute("role", "status"); f.append(d); setTimeout(() => api.close(), 3500); }
        else if (r.fields) bad(r.fields); else all.textContent = "Abhi bhej nahi paaye. Ek baar phir try kijiye.";
      },
      close(quiet) { if (gone) return; gone = true; f.classList.remove("in"); setTimeout(() => f.remove(), 330); if (!quiet) on.close(); },
      remove() { gone = true; f.remove(); },
    };
    put("want" in I ? "want" : Object.keys(I)[0], V.want && I.want ? V.want : ""); api.fill(form.prefill || {});
    x.addEventListener("click", () => api.close()); no.addEventListener("click", () => api.close());
    f.addEventListener("keydown", (e) => { e.stopPropagation(); if (e.key === "Escape") api.close(); });   // Escape closes the form, not the card; the website's own shortcuts stay out of the typing
    body.addEventListener("submit", (e) => {
      e.preventDefault(); if (go.disabled) return; all.textContent = "";
      const m = {}; if (String(V.name || "").trim().length < 2) m.name = "Apna naam likhiye"; if (!/^(?:0|91)?[6-9]\d{9}$/.test(String(V.phone || "").replace(/\D/g, ""))) m.phone = "10 digit mobile number likhiye";
      for (const k of ASK[form.kind]) if ((F[k].pick || k === "itype") && !V[k]) m[k] = F[k].pick || "Ek option chuniye";
      if (Object.keys(m).length) return bad(m);
      go.disabled = true; go.textContent = "Bhej rahe hain…"; busy = setTimeout(() => api.result({}), 12000);
      const v = { kind: form.kind }; for (const k of L) v[k] = V[k] || ""; on.send(v);
    });
    box.append(f); requestAnimationFrame(() => requestAnimationFrame(() => f.classList.add("in")));
    return api;
  };
})();
