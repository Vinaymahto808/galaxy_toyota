/* Speech-to-speech for the Neha card (embed.html ?s2s=1, server default HUMAN_BOT_S2S=1), 2026-12-08.
 *
 * One OpenAI Realtime model hears the customer and speaks back (voice marin), instead of mic -> /stt -> /chat -> /tts.
 *   - The browser opens a WebRTC call straight to OpenAI with a short-lived client secret from POST /rt/session
 *     {mode: "s2s"} (llm/rt_voice.py mints it; the API key never reaches the browser).
 *   - Facts never come from the model's memory: it calls toyota_answer / kb_search / book_request, which this module
 *     relays to POST /rt/tool (the chained card's own llm/toyota.py data answers, the website KB, the lead file).
 *   - Her voice: the WebRTC track plays in the card, and the 2D face's mouth follows its loudness.
 *   - Barge-in: the Realtime semantic VAD cuts her answer server-side (interrupt_response); a tap on the mic / her face
 *     while she speaks cancels the response the same way.
 *   - Captions come from the realtime transcripts; each finished turn is posted to /rt/turn (this server only), so the
 *     conversation is recorded like a chained one.
 * Why WebRTC (not a WebSocket with PCM deltas): the call gets the browser's jitter buffer, Opus and echo cancellation for
 * free, the server knows exactly how much of her answer was heard when it truncates on a barge-in; the card needs no
 * hand-made audio scheduler.
 * The card keeps everything else (face, captions, mic button, request form). start() throws on any failure and the card
 * falls back to the chained pipeline.
 */
const postJ = (url, body, ms = 10000) => {
  const ctl = new AbortController(), t = setTimeout(() => ctl.abort(), ms);
  return fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}), signal: ctl.signal })
    .then(async (r) => ({ ok: r.ok, status: r.status, data: await r.json().catch(() => ({})) }))
    .finally(() => clearTimeout(t));
};
const SPEAK_HINT = "Speak at most 2 short sentences (under 30 words), the whole answer in the customer's one language (Hinglish " +
  "customer: no English sentences): the number or fact they asked " +
  "for first, every number exactly as written (keep 'lagbhag' / 'approx' for estimates). Leave out the rest (on-road charges " +
  "explanation, disclaimers, extra variants) unless they asked for it. If it does not answer what they asked (e.g. prices " +
  "for a mileage question), say in their language that you will confirm that with the team; never mention data or lookups. A location: its name and phone; the address too when they asked for the address, shortened to plot, area and landmark " +
  "(the address and its WhatsApp / Call buttons are on their screen). One short question at most. No filler opener.";
const PREFETCH = { toyota_answer: 1, kb_search: 1 };   // read-only tools, safe to start before the response is done
const LAM_VIS = ["C", "B", "D", "C", "E", "H", "C", "B", "F", "D"];   // mouth classes (lam_stage.js VIS) while she speaks
const rmsOf = (an, buf) => { an.getFloatTimeDomainData(buf); let s = 0; for (let i = 0; i < buf.length; i++) s += buf[i] * buf[i]; return Math.sqrt(s / buf.length); };

/* 2026-12-16 owner "kuch se kuch answer de rahi": on silence or noise the transcriber writes its own hint back ("Okhla mein service, Moti Nagar mein
   insurance claim, Shalimar showroom ...") or "Thank you.", and the model, which hears only the noise, answered with a price nobody asked for. Such a
   turn is dropped: no bubble, no record, her reply stopped. "Thank you" counts as noise only when the mic heard hardly any voice. */
const ECHO = /okhla mein service\W+moti nagar mein insurance|insurance claim\W+shalimar showroom|shalimar showroom\W+test drive book|98104\W?52763|ka mileage\W+glanza ki emi|urban cruiser hyryder\W+camry|rumion\W+taisor\W+hilux/i;
const GHOST = /^\W*(?:(?:thank you(?: (?:so|very) much| pa)?|thanks for watching|tata|bye(?: bye)?|you|please subscribe|hello|hmm+|uh+|oh)\W*)+$/i;
const isNoise = (t, voicedMs) => ECHO.test(t) || (!/[a-z\u0900-\u097f0-9]/i.test(t) ? voicedMs < 240 : GHOST.test(t) && voicedMs < 240);
const SLOWER = /(?:dh?i+re|dh?ee?re|aaram\s+se|slow(?:ly)?)\W.{0,18}(?:bol|bat|baat|speak|talk)|(?:bol|speak|talk)\w*\W.{0,12}(?:dh?ee?re|dh?i+re|slow)|(?:speed|tez|fast|jaldi)\W.{0,12}bol\w*\s+(?:r|ja)|too fast|धीरे|धीमे|तेज़?\s*बोल\s*र/i, FASTER = /(?:tez|jaldi|fast)\s+(?:se\s+)?bol(?:o|iye|ye|iyega)\b|speak faster|जल्दी\s*बोल(?:ो|िए)/i;
window.__hhS2Srx = { isNoise, SLOWER, FASTER };

export async function start(H) {
  const { state, MIC, $ } = H;
  const T0 = performance.now();
  const S = {
    pc: null, dc: null, track: null, el: null, an: null, abuf: null,
    botOn: false, route: "local", responding: false, stopped: false, userEl: null, botEl: null, botText: "",
    lastVoice: 0, waiting: false, heard: false, quietAt: 0, mouth: false, iv: 0, lat: [], cutResp: null,
  };
  const DBG = (window.__s2s = { S, lat: S.lat, events: [], tools: [], usage: [], t0: Date.now() });
  const log = (...a) => console.log("[s2s]", ...a);
  const send = (o) => { try { if (S.dc && S.dc.readyState === "open") S.dc.send(JSON.stringify(o)); } catch (e) {} };
  // ---- 1. the client secret (our server; the API key stays there) and 2. the card's own mic (echo cancellation on),
  // cloned for the call: asked together (2026-12-09 lag pass: they ran one after the other)
  const C = (DBG.conn = {});
  const askKey = () => postJ("/rt/session", { session_id: state.sid, mode: "s2s" }, 12000);
  // one refusal (a short network or OpenAI hiccup, 503) used to put the whole conversation on the backup voice: asked once more (2026-12-16)
  const keyP = askKey().then((k) => k.ok || (k.status && k.status < 500) ? k : new Promise((r) => setTimeout(r, 1500)).then(askKey)).then((k) => { C.mint = Math.round(performance.now() - T0); return k; });
  keyP.catch(() => {});
  const mic = await H.micStream();
  C.mic = Math.round(performance.now() - T0);
  const src = mic && mic.getAudioTracks()[0];
  if (!src) throw new Error("no microphone");
  let key = await keyP;
  if (!key.ok || !key.data || !key.data.value) throw new Error("rt/session " + key.status + " " + ((key.data && key.data.error) || ""));
  S.track = src.clone(); S.track.enabled = !state.muted;
  // ---- 3. WebRTC to OpenAI. 2026-12-09: OpenAI's connect step sometimes takes >10 s (owner: "s2s sahi se kaam nahi
  // kar raha" -- the call fell back to the chained card); two tries, 12 s then 20 s, before giving up.
  let pc = null, dc = null;
  const connectOnce = async (ms) => {
    pc = S.pc = new RTCPeerConnection();
    pc.addTrack(S.track, new MediaStream([S.track]));
    dc = S.dc = pc.createDataChannel("oai-events");
    let gotEv = null; const firstEv = new Promise((res) => { gotEv = res; });
    dc.onmessage = (m) => { S.evAt = performance.now(); gotEv(); let ev; try { ev = JSON.parse(m.data); } catch (e) { return; } onEvent(ev); };
    const myPc = pc;
    pc.ontrack = (e) => { if (S.pc === myPc) onTrack(e.streams[0] || new MediaStream([e.track])); };
    pc.onconnectionstatechange = () => {
      if (S.pc === myPc && S.connected && !S.stopped && ["failed", "closed", "disconnected"].includes(myPc.connectionState)) {
        console.warn("[s2s] call", myPc.connectionState);
        if (myPc.connectionState !== "disconnected") return void redial();
        setTimeout(() => { if (S.pc === myPc && S.connected && !S.stopped && myPc.connectionState !== "connected") redial(); }, 4000);   // a short network blip heals itself
      }
    };
    const offer = await pc.createOffer(); await pc.setLocalDescription(offer);
    const ctl = new AbortController(), to = setTimeout(() => ctl.abort(), ms);
    let r;
    const tS = performance.now();
    { const v = +key.data.speed || 1; if (S.speed && S.speed !== v) S.paceDue = true; S.speed ||= v; S.pace0 ||= v; }   // her normal pace comes from the server (0.9); "dheere boliye" goes down from there
    try { r = await fetch(key.data.calls_url, { method: "POST", body: offer.sdp, signal: ctl.signal, headers: { Authorization: "Bearer " + key.data.value, "Content-Type": "application/sdp" } }); }
    finally { clearTimeout(to); }
    C.sdp = Math.round(performance.now() - tS);
    if (!r.ok) throw new Error("OpenAI call " + r.status);
    await pc.setRemoteDescription({ type: "answer", sdp: await r.text() });
    const tD = performance.now();
    await new Promise((res, rej) => {
      if (dc.readyState === "open") return res();
      const t = setTimeout(() => rej(new Error("data channel timeout")), 15000);
      dc.onopen = () => { clearTimeout(t); res(); };
    });
    C.dc = Math.round(performance.now() - tD);
    // 2026-12-09 real-mic test: a call whose data channel opened (after 9.9 s on a loaded machine) never sent a single
    // event, not even session.created: she was deaf for the whole call and the card never fell back. OpenAI sends
    // session.created as soon as the channel is up; no event within 6 s = a dead call, try again.
    let wd = 0;
    const alive = await Promise.race([firstEv.then(() => true), new Promise((res) => { wd = setTimeout(() => res(false), 6000); })]);
    clearTimeout(wd);
    if (!alive) throw new Error("no events from the call");
  };
  for (let tryN = 1; ; tryN++) {
    try { await connectOnce(tryN === 1 ? 12000 : 20000); break; }
    catch (e) {
      try { if (pc) pc.close(); } catch (e2) {}
      const msg = String((e && e.message) || e);
      if (tryN >= 2 || S.stopped || /OpenAI call 4\d\d/.test(msg)) throw e;   // a 4xx (bad key / model) will not get better
      console.warn("[s2s] connect try", tryN, "failed:", msg.slice(0, 120), "- retrying");
      // a client secret opens ONE call: the 2nd try with the same one was refused "OpenAI call 401" (2026-12-09 test),
      // so the retry never worked once the 1st offer had reached OpenAI. A fresh secret for the next try.
      const k2 = await postJ("/rt/session", { session_id: state.sid, mode: "s2s" }, 12000);
      if (!k2.ok || !k2.data || !k2.data.value) throw new Error("rt/session " + k2.status + " " + ((k2.data && k2.data.error) || ""));
      key = k2;
    }
  }
  S.connected = true;
  // 2026-12-16 thirty minute test: one drop (after 14 min) put the rest of the conversation on the backup voice. The call is dialled again
  // (the server's prompt carries the open booking), with the last bubbles as its memory; the backup only when that fails three times.
  async function redial() {
    if (S.redialing || S.stopped) return;
    S.redialing = true; S.connected = false; S.responding = false; DBG.redials = (DBG.redials || 0) + 1;
    if (S.botOn) botEnd(true);
    try { S.pc.close(); } catch (e) {}
    for (let n = 0; n < 3 && !S.stopped; n++) {
      if (n) await new Promise((r) => setTimeout(r, 3000 * n));
      try {
        const k = await postJ("/rt/session", { session_id: state.sid, mode: "s2s" }, 12000);
        if (!k.ok || !k.data || !k.data.value) continue;
        key = k; const old = S.el; await connectOnce(12000);
        if (S.stopped) { try { pc.close(); } catch (e) {} return; }
        try { if (old && old !== S.el) { old.pause(); old.srcObject = null; } } catch (e) {}
        const log_ = [...document.querySelectorAll("#log .msg")].map((m) => [m.classList.contains("user"), m.textContent.trim()]).filter((m) => m[1].length > 1 && !m[1].startsWith("\u2197")).slice(-10);
        for (const [u, t] of log_) send({ type: "conversation.item.create", item: { type: "message", role: u ? "user" : "assistant", content: [{ type: u ? "input_text" : "output_text", text: t.slice(0, 600) }] } });
        S.connected = true; S.redialing = false; S.deafMs = 0; S.evAt = performance.now(); setPace();
        if (log_.length && log_[log_.length - 1][0]) send({ type: "response.create" });      // they asked while the line was down
        log("call dialled again"); return;
      } catch (e) { console.warn("[s2s] redial", n + 1, String((e && e.message) || e).slice(0, 120)); try { pc.close(); } catch (e2) {} }
    }
    if (!S.stopped) { api.stop(); H.lost(); }
  }
  C.total = Math.round(performance.now() - T0);
  log("connected in", C.total, "ms (mint", C.mint, "sdp", C.sdp, "dc", C.dc + "), model", key.data.model, "voice", key.data.voice);
  DBG.model = key.data.model;

  // ---- her voice
  async function onTrack(rs) {
    const el = S.el = new Audio(); el.autoplay = true; el.muted = true; el.srcObject = rs;   // an element keeps the remote audio flowing (Chrome)
    el.play().catch(() => {});
    try {                                                     // loudness: lips (2D), latency meter
      const ac = H.ensureActx();
      S.an = ac.createAnalyser(); S.an.fftSize = 512; S.an.smoothingTimeConstant = 0.5; S.abuf = new Float32Array(512);
      const src = ac.createMediaStreamSource(rs); src.connect(S.an);
      const v2 = ac.createAnalyser(); v2.fftSize = 1024; src.connect(v2); window.__hhVoice = v2;   // split_hg.js: voice -> her HeyGen lip motion
    } catch (e) { S.an = null; }
  }

  // ---- speaking / listening UI on the card
  function botStart() {
    if (S.botOn) return;
    S.botOn = true; S.route = "local";
    if (S.el) S.el.muted = false;
    H.typing(false);
    document.body.classList.add("speaking"); $("mic").classList.add("hold");
    H.setStatus("speaking", true);
    try { if (H.fv2) H.fv2.start(); } catch (e) {}   // ?face=v2: the transcript visemes start at her first sound
    try { H.wave(true); H.react("talking", null, { emotion: H.fv2 ? H.fv2.emotion(S.botText) : "warm", text: S.botText }); } catch (e) {}
    S.sentAt = S.botText.length; S.reactAt = S.startAt = performance.now(); S.botN = (S.botN || 0) + 1;
  }
  // per sentence, as the chained card's /chat stream does: each finished sentence of her live transcript re-picks the
  // face for it (a question -> the tilt + light brow lift take, a price / booking / location line -> its topic take);
  // the take changes only at the player's next near-neutral cut, so this is subtle, never a jump
  function sentenceReact() {
    if (!S.botOn || S.route !== "local") return;
    if ((S.sentAt || 0) > S.botText.length) S.sentAt = 0;   // a new response's transcript
    for (;;) {
      const from = S.sentAt || 0, m = /^[\s\S]*?[.?!।]["'”)]?\s/.exec(S.botText.slice(from));
      if (!m) return;
      S.sentAt = from + m[0].length;
      const s = m[0].trim();
      if (s.length < 4) continue;
      // the transcript runs ahead of her voice: the reaction waits until about where this sentence is heard (~15 chars/s)
      const n = S.botN, wait = Math.max(0, Math.min(8000, S.startAt + from * 65 - performance.now()));
      const firstSentence = from === 0 && S.firstReactN !== n;
      const question = /\?["'”)]?$/.test(s);
      setTimeout(() => {
        const now = performance.now();
        if (!S.botOn || S.botN !== n || (!firstSentence && now - (S.reactAt || 0) < 1200)) return;
        if (firstSentence) S.firstReactN = n;
        S.reactAt = now;
        // ?face=v2: the emotion from the sentence's words (sorry -> concerned, badhai -> enthusiastic, ...)
        try { H.react("talking", null, { emotion: H.fv2 ? H.fv2.emotion(s) : question ? "neutral" : "warm", text: s }); } catch (e) {}
      }, wait);
    }
  }
  function botEnd(cut) {
    if (!S.botOn && !cut) return;
    S.botOn = false;
    try { if (H.fv2) H.fv2.end(); } catch (e) {}
    if (S.el) S.el.muted = true;
    lips(false);
    document.body.classList.remove("speaking"); $("mic").classList.remove("hold");
    try { H.wave(false); H.react("idle"); } catch (e) {}
    if (!S.stopped) H.setStatus(state.muted ? "mic off" : "listening", true);
  }
  function lips(on) {
    if (on === S.mouth) return;
    S.mouth = on;
    try { if (H.PUP && H.PUP.on) H.mouthFake(on); } catch (e) {}
  }
  // 20 ms meter: the customer's last voiced moment (card's mic analyser) -> her first audible sound = the turn's lag;
  // the 2D mouth opens / rests with her voice's loudness (local route)
  S.iv = setInterval(() => {
    const now = performance.now();
    let m = 0; try { if (MIC.an) m = rmsOf(MIC.an, S.mbuf || (S.mbuf = new Float32Array(MIC.an.fftSize))); } catch (e) {}
    let b = 0; try { if (S.an) b = rmsOf(S.an, S.abuf); } catch (e) {}
    const live = !!(H.mouthLive && H.PUP && H.PUP.on && S.an);   // the 2D lips read her voice (else the fake loop)
    if (m > 0.02 && !S.heard && !state.muted) S.lastVoice = now;
    (S.ring || (S.ring = [])).push(m > 0.025 && !state.muted ? 1 : 0); if (S.ring.length > 40) S.ring.shift(); if (S.inSpeech && m > 0.025) S.voiced = (S.voiced || 0) + 20;
    // deaf-call watchdog (2026-12-09, see connectOnce): the customer has clearly been talking (2.5 s of voice on the card's
    // own mic) and the call sent nothing back for 8 s, not even speech_started: it is dead, the chained card takes over
    if (S.evAt && now - S.evAt < 1000) S.deafMs = 0;
    else if (!state.muted && !S.botOn && !(S.inSpeech && now - S.inSpeechAt < 15000) && m > 0.03) S.deafMs = (S.deafMs || 0) + 20;   // (not inside a turn the server heard start)
    else if (S.deafMs) S.deafMs = Math.max(0, S.deafMs - 1);   // slow decay: noise now and then does not add up, a pause between questions does not reset it
    if (S.deafMs > 2500 && now - (S.evAt || 0) > 8000 && !S.stopped) {
      console.warn("[s2s] the call hears nothing: chained card"); DBG.deaf = Date.now(); api.stop(); H.lost();
    }
    if (b > 0.01) {
      if (S.waiting && S.lastVoice) {
        const lag = Math.round(now - S.lastVoice); S.waiting = false;
        S.lat.push({ lag, route: S.route, at: Date.now() }); log("lag_ms=" + lag + " (" + S.route + ")");
      }
      S.heard = true; S.quietAt = 0;
      if (S.botOn && S.route === "local" && !live) lips(true);
    } else if (S.heard) {
      if (!S.quietAt) S.quietAt = now;
      else if (now - S.quietAt > 160) { S.heard = false; if (!live) lips(false); }
    }
    // 2D face (2026-12-08 motion pass): the lips follow her real voice every tick (loudness -> jaw, brightness -> wide /
    // round, quiet -> lips shut), instead of the fixed syllable loop; botEnd still rests the mouth
    if (live && S.botOn && S.route === "local") {
      let w = 0;
      try {
        const fb = S.fbuf || (S.fbuf = new Uint8Array(S.an.frequencyBinCount)); S.an.getByteFrequencyData(fb);
        let lo = 0, hi = 0; for (let i = 2; i < 10; i++) lo += fb[i]; for (let i = 12; i < 36; i++) hi += fb[i];
        w = Math.max(-1, Math.min(1, ((hi / 24) / ((lo / 8) + 1) - 0.45) * 3));
      } catch (e) {}
      S.mouth = true;
      try { H.mouthLive(b, w); } catch (e) {}
    }
    // LAM card (4002): its mouth reads the card's cue (window.__hhLIPC, normally from /tts_cues). Realtime audio has no
    // cues, so her loudness picks the shape: quiet -> rest, louder -> a cycle of open / wide / round mouth classes.
    if (H.lam) {
      const L = window.__hhLIPC || (window.__hhLIPC = {});
      const talk = S.botOn && S.route === "local" && b > 0.01;
      if (talk && now - (S.visAt || 0) > 110) { S.visAt = now; S.visI = ((S.visI || 0) + 1) % LAM_VIS.length; }
      const v = talk ? (b > 0.03 ? LAM_VIS[S.visI || 0] : "B") : "X";
      Object.assign(L, { v, s: now, e: now + 120, tc: 0, amp: Math.min(1, b * 6), cueAmp: null, next: "X", ns: 1e9, inSpeech: S.botOn, at: now });
    }
  }, 20);

  // ---- tools: our server answers, the model speaks it
  // A read-only lookup starts as soon as its arguments are complete (response.function_call_arguments.done), not at
  // response.done 0.1-0.25 s later (2026-12-09 lag pass); book_request still waits for the finished response.
  function prefetchTool(ev) {
    if (!S.pre) S.pre = new Map();
    if (!ev.call_id || !PREFETCH[ev.name] || S.pre.has(ev.call_id)) return;
    if (S.pre.size > 20) S.pre.clear();
    S.pre.set(ev.call_id, toolCall({ name: ev.name, arguments: ev.arguments, call_id: ev.call_id }, S.userN));
  }
  // 2026-12-15 owner "chhote jawab": the small model read a whole tool result aloud (22 s); the size rule travels with the result
  const sayShort = (o) => (o && typeof o === "object" && !Array.isArray(o) ? { ...o, how_to_say: "Speak ONE short sentence with only the fact that answers the customer (numbers, phone and safety steps exactly as given), like a person would say it, not read it; ONE short question only if the next step needs it. Under 25 words. car_facts is for later questions: never read it out. A worried or upset customer hears a few caring words first. Do not read out the rest. Exception: a line you were told to say exactly." } : o);
  async function runTools(items) {
    const calls = (items || []).filter((x) => x.type === "function_call");
    if (!calls.length) return;
    const userN = S.userN;
    // all calls of one response at once (they used to wait for each other), outputs in the model's order
    const outs = await Promise.all(calls.map((c) => {
      const p = S.pre && S.pre.get(c.call_id); if (p) S.pre.delete(c.call_id);
      return p || toolCall(c, userN);
    }));
    for (const [c, out] of outs) send({ type: "conversation.item.create", item: { type: "function_call_output", call_id: c.call_id, output: JSON.stringify(sayShort(S.langRule && out && !out.said_on_screen ? Object.assign({}, out, { language: S.langRule }) : out)) } });
    // the answer is spoken only if the customer has not spoken again meanwhile: their new turn already has its own
    // response (2026-12-09: a late kb_search reply made her answer the old question again, right after the new one)
    if (S.stopped || S.fixing) return;
    if (S.userN !== userN || S.responding) { log("tool answer kept, not spoken: the customer moved on"); return; }
    if (outs.every(([, o]) => o && o.said_on_screen)) { log("fixed line spoken by the card (MuseTalk), no model reply"); return; }
    S.askedAt = performance.now();
    send({ type: "response.create" });
  }
  async function toolCall(c, userN) {
      const t0 = performance.now();
      const body = { session_id: state.sid, name: c.name, arguments: c.arguments, call_id: c.call_id };
      // 2026-12-09: a busy server answered one call after 14 s (the 12 s timeout gave "tool unreachable", and she then
      // stopped asking the tool: "price team se confirm karke"). A slow try is asked once more on a fresh request.
      // 2026-12-15 real-voice test: the model heard "Taisor" as "Fortuner", the caption had it right. The caption of this
      // turn goes along when it is there; it usually comes ~1 s later (measured), so a late one is checked by recheckCar.
      const item = S.itemId, seen = item && S.heardId === item;
      if (c.name === "toyota_answer") { if (seen) body.heard = S.heardText; else S.unchecked = { item, userN, args: c.arguments, t0 }; }
      let res;
      for (const ms of [6000, 8000]) {
        try { res = await postJ("/rt/tool", body, ms); if (res.ok || (res.status && res.status < 500)) break; }
        catch (e) { res = { ok: false, data: null }; }
        if (S.stopped || S.userN !== userN) break;            // they already moved on
      }
      let out = res && res.ok && res.data ? res.data : {
        answer: "", source: "error",
        note: "The lookup failed this once (slow network). Say one short line that the connection is slow and ask them to " +
              "ask again in a moment. Do not say the team will confirm it, do not guess; next time call toyota_answer as usual." };
      // 2026-12-12: the answer exists as a HeyGen take of her saying exactly this -> the card says it, the model stays quiet
      if (c.name === "toyota_answer" && out.answer && !out.exact && S.userN === userN && H.sayLib && !slowed()) {
        let said = null; try { said = H.sayLib(out.answer, (() => { try { return JSON.parse(c.arguments).question || ""; } catch (e) { return ""; } })()); } catch (e) {}
        if (said) { H.typing(false); S.waiting = false; turn("assistant", said); out = { answer: said, source: out.source, said_on_screen: true,
          note: "This exact answer was already spoken to the customer in your voice. Say nothing now; wait for the customer. If they ask it again later, call toyota_answer again and answer." }; }
      }
      // 2026-12-09 real-mic test: she read the data answers word for word (14-16 s, disclaimers and the follow-up
      // question included; 4 of 10 answers ran into the next question). The model follows this next to the answer.
      if (c.name === "toyota_answer" && out.answer && !out.said_on_screen) out = Object.assign({}, out, { speak: SPEAK_HINT, answer: phones(out.answer, c.arguments + " " + (S.heardText || "")) });
      // initiate_phone_call (2026-12-10): the dialer opens on that location's number as soon as the server confirms it
      if (c.name === "initiate_phone_call" && out && out.ok && out.number) { try { H.dial && H.dial(out.number); } catch (e) {} try { if (Array.isArray(out.actions) && H.showActions) H.showActions(out.actions); } catch (e) {} }
      // 2026-12-10: the dial line has a pre-rendered MuseTalk video -> the card speaks it with the real lip-sync and
      // the model says nothing this turn (runTools skips its response)
      if (c.name === "initiate_phone_call" && out && out.ok && out.say && S.userN === userN) {
        let said = false; try { said = !!(H.sayFixed && H.sayFixed(out.say)); } catch (e) {}
        if (said) out = Object.assign({}, out, { said_on_screen: true,
          note: "This line was already spoken to the customer in your voice. Say nothing now; wait for the customer." });
      }
      // the customer has confirmed everything by voice: the filled form opens now, not at the first "gaadi leni hai" (owner 2026-12-16)
      if (out && out.open) { const form = out.open; out = Object.assign({}, out); delete out.open; try { if (window.__hhPopup) window.__hhPopup.open(form); } catch (e) {} }
      DBG.tools.push({ name: c.name, args: String(c.arguments).slice(0, 200), out: JSON.stringify(out).slice(0, 400), ms: Math.round(performance.now() - t0) });
      log("tool", c.name, res && res.status, Math.round(performance.now() - t0) + " ms");
      return [c, out];
  }
  // the caption came after the answer was fetched: ask the server whether it names another car than the model heard. If so
  // the wrong answer is stopped (usually before its first sound) and the right one is spoken.
  // 2026-12-15: asked only for a timing she also read the phone number, and got a digit wrong. A number goes to the model only when the customer
  // asks for one (it is on the card's buttons anyway), and then digit by digit.
  const PHONE = /(?:\+?91[ -]?)?\b(\d{5}) ?(\d{5})\b/g, ASKS_NO = /number|phone|contact|call|whats ?app|helpline|baat kar|accident|breakdown|towing|start nahi|band ho|नंबर|नम्बर|फोन|फ़ोन|कॉल|संपर्क|एक्सीडेंट/i;
  const phones = (a, q) => ASKS_NO.test(q) ? a.replace(PHONE, (_, x, y) => [...x].join(" ") + ", " + [...y].join(" ")) : a.replace(/,? *(?:aur )?(?:phone|call)(?: number)?:? (?=(?:\+?91[ -]?)?\d{5} ?\d{5})/gi, " ").replace(PHONE, "").replace(/ +([.,;])/g, "$1").replace(/ {2,}/g, " ");
  async function recheckCar(id, text) {
    const u = S.unchecked; if (!u || u.item !== id || !text) return;
    S.unchecked = null;
    const now = () => S.userN === u.userN && !S.stopped;
    let d = null;
    try { const r = await postJ("/rt/tool", { session_id: state.sid, name: "toyota_answer", arguments: u.args, heard: text, recheck: true }, 4000); d = r.ok ? r.data : null; } catch (e) {}
    DBG.recheck = (DBG.recheck || []).concat([[Math.round(performance.now() - u.t0), !!(d && d.corrected), S.botOn]]).slice(-50);
    if (!d || !d.corrected || !d.answer || !now() || (H.libOn && H.libOn())) return;
    S.fixing = true;                                     // the stopped response's own tool calls / text are not used
    // a response asked for a moment ago is not "responding" yet: wait for it, else the cancel misses it and it speaks on
    for (let i = 0; i < 60 && S.askedAt && !S.responding; i++) await new Promise((r) => setTimeout(r, 25));
    S.dead = S.respId;                                   // its late words are not shown either
    if (S.responding) send({ type: "response.cancel" });
    send({ type: "output_audio_buffer.clear" });
    if (S.botEl) { S.botEl.remove(); S.botEl = null; } S.botText = "";
    if (S.botOn) botEnd(true);
    for (let i = 0; i < 40 && S.responding; i++) await new Promise((r) => setTimeout(r, 25));
    S.fixing = false;
    if (!now()) return;
    S.waiting = true; H.typing(true);
    send({ type: "conversation.item.create", item: { type: "message", role: "system", content: [{ type: "input_text",
      text: "The customer's question was misheard. They asked: \"" + text.slice(0, 300) + "\" (about " + d.corrected + "). Any earlier result for this question is about the wrong car: do not use it. Answer now from this, without mentioning the mix-up: " + d.answer + " Speak ONE short sentence with the fact, then ONE short question. Under 25 words." }] } });
    send({ type: "response.create" });
  }
  /** nobody spoke: take back the bubble, the model's memory of it and the reply it started; a sentence of hers that the noise cut off is finished */
  async function dropTurn(id, t) {
    (DBG.noise || (DBG.noise = [])).push([Math.round(performance.now()), t.slice(0, 60), S.voiced || 0]); log("noise, not a question:", t.slice(0, 40), S.voiced || 0, "ms voice");
    const cur = !S.itemId || S.itemId === id, cut = S.cutHer;
    if (S.userEl && cur) { S.userEl.remove(); S.userEl = null; } S.unchecked = null;
    if (id) send({ type: "conversation.item.delete", item_id: id });
    if (!cur || S.inSpeech) return;                       // they are talking again: that turn has its own reply
    const n = (S.userN = (S.userN || 0) + 1), ok = () => S.userN === n && !S.stopped;   // a tool answer still on its way is not spoken (runTools)
    S.fixing = true;
    for (let i = 0; i < 24 && !S.responding && !S.botOn; i++) await new Promise((r) => setTimeout(r, 25));
    S.dead = S.respId;
    if (S.responding) send({ type: "response.cancel" });
    send({ type: "output_audio_buffer.clear" });
    if (S.botEl) { S.botEl.remove(); S.botEl = null; } S.botText = "";
    if (S.botOn) botEnd(true);
    for (let i = 0; i < 40 && S.responding; i++) await new Promise((r) => setTimeout(r, 25));
    S.fixing = false; S.waiting = false; H.typing(false);
    if (!ok()) return;
    if (!cut) return H.setStatus(state.muted ? "mic off" : "listening", true);
    S.cutHer = false;
    send({ type: "conversation.item.create", item: { type: "message", role: "system", content: [{ type: "input_text", text: "That was only background noise, the customer said nothing. Finish the sentence you were saying when it cut you off, in a few words, without mentioning the noise and without starting over." }] } });
    S.askedAt = performance.now(); send({ type: "response.create" });
  }
  /** "dheere boliye": her voice really gets slower (asked three times on 2026-12-16 and nothing changed); it may change only between two replies */
  function pace(t) {
    const was = S.speed || 1; S.speed = FASTER.test(t) && !/mat|nahi|na\b/i.test(t) ? Math.min(1.1, was + 0.15) : SLOWER.test(t) ? Math.max(0.7, was - 0.15) : was;
    if (S.speed !== was) { S.paceDue = true; DBG.speed = S.speed; if (!S.responding && !S.botOn) setPace(); }
  }
  // "dheere boliye": the filmed takes run at the normal pace (2026-12-16: Fortuner's price came fast again right after), so she speaks it herself
  function slowed() { return !!S.pace0 && (S.speed || S.pace0) < S.pace0 - 0.01; }
  function setPace() { if (!S.paceDue) return; S.paceDue = false; send({ type: "session.update", session: { type: "realtime", audio: { output: { speed: +S.speed.toFixed(2) } } } }); }
  /* 2026-12-16 owner "Neha switches to English by herself": the server keeps ONE language for the talk (llm/talklang.py); the model is told it when it is
     first known, when the customer changes it, and again every 6 turns (old turns drop out of a long call); every tool result carries it too. */
  function tongue(d) {
    if (!d.language_rule) return; S.langN = (S.langN || 0) + 1; const same = S.lang === d.language; S.lang = d.language; S.langRule = d.language_rule; DBG.lang = S.lang;
    if (same && S.langN < 6) return; S.langN = 0; send({ type: "conversation.item.create", item: { type: "message", role: "system", content: [{ type: "input_text", text: S.langRule }] } });
  }
  // the customer's words also pick the website page to open (server `navigate`, as in the chained card's /chat stream)
  const turn = (role, text, extra) => { if (text && state.sid) postJ("/rt/turn", Object.assign({ session_id: state.sid, role, text }, extra || {}))
    .then((r) => { const d = (r && r.data) || {}; if (role === "user") tongue(d); if (d.navigate && H.showPage) { try { H.showPage(d.navigate); } catch (e) {} }
      if (Array.isArray(d.actions) && d.actions.length && H.showActions) { try { H.showActions(d.actions); } catch (e) {} } }).catch(() => {}); };   // + a location's WhatsApp / Call buttons

  function onEvent(ev) {
    DBG.events.push([Math.round(performance.now()), ev.type]); if (DBG.events.length > 400) DBG.events.splice(0, 100);
    switch (ev.type) {
      case "input_audio_buffer.speech_started":
        S.userN = (S.userN || 0) + 1; S.inSpeech = true; S.inSpeechAt = performance.now(); S.itemId = ev.item_id || null;
        S.voiced = (S.ring || []).reduce((a, b) => a + b, 0) * 20; S.cutHer = S.botOn;
        // spoken over her well before her line was over (~65 ms a letter): a "haan" there is no yes to a read-back nobody heard to the end (llm/popup.py)
        S.cutEarly = S.botOn && performance.now() - S.startAt < 0.75 * 65 * S.botText.length / (S.speed || 1);
        if (H.libOn && H.libOn()) { try { H.libStop(); } catch (e) {} }   // ... over a filmed answer of the card
        if (S.botOn) botEnd(true);                            // barge-in: the server already cancelled + truncated
        // (over the card's own greeting clip, its bargeWatch stops the greeting as in the chained card)
        H.setStatus("listening", true);
        try { H.react("listening"); } catch (e) {}
        S.userEl = H.add("…", "user"); if (S.cutEarly && S.userEl) S.userEl._cut = true; S.botEl = null; S.waiting = false;
        break;
      case "input_audio_buffer.speech_stopped":
        S.inSpeech = false; S.waiting = true; H.setStatus("thinking", true); H.typing(true);
        break;
      case "conversation.item.input_audio_transcription.completed": {
        const t = String(ev.transcript || "").trim();
        if (isNoise(t, S.voiced || 0)) { dropTurn(ev.item_id, t); break; }
        S.heardId = ev.item_id; S.heardText = t; pace(t);
        if (S.userEl) { if (t) S.userEl.textContent = t; else S.userEl.remove(); }
        else if (t) H.add(t, "user");
        S.userEl = null;
        if (t && H.heard) { try { H.heard(t); } catch (e) {} }   // the face takes in their words (nod / concern / topic take)
        turn("user", t, S.cutEarly ? { cut: true } : null); recheckCar(ev.item_id, t);
        break;
      }
      case "response.created": S.responding = true; S.askedAt = 0; S.respId = (ev.response || {}).id; S.botText = ""; break;
      case "response.function_call_arguments.done": prefetchTool(ev); break;
      case "output_audio_buffer.started": botStart(); break;
      case "output_audio_buffer.stopped": botEnd(false); break;
      case "output_audio_buffer.cleared": botEnd(true); break;
      case "response.output_audio_transcript.delta":
        if (S.dead && ev.response_id === S.dead) break;
        S.botText += ev.delta || "";
        if (!S.botEl) { H.typing(false); S.botEl = H.add("", "bot"); }
        S.botEl.textContent = S.botText;
        try { if (H.fv2) H.fv2.text(S.botText); } catch (e) {}   // ?face=v2: letters -> visemes
        sentenceReact();
        break;
      case "response.output_audio_transcript.done":
        if (S.dead && ev.response_id === S.dead) break;
        turn("assistant", String(ev.transcript || S.botText).trim(), S.cutResp === ev.response_id ? { interrupted: true } : null);
        S.botEl = null;
        break;
      case "response.done": {
        S.responding = false; setPace();
        const rsp = ev.response || {};
        if (rsp.usage) { DBG.usage.push(rsp.usage); if (DBG.usage.length > 100) DBG.usage.shift(); }
        if (rsp.status === "completed") runTools(rsp.output);
        else if (rsp.status === "failed" || (rsp.status === "incomplete" && (rsp.status_details || {}).reason === "max_output_tokens"))
          console.warn("[s2s] response " + rsp.status, JSON.stringify(rsp.status_details || {}).slice(0, 200));
        if (!S.botOn) H.typing(false);
        break;
      }
      case "error": S.askedAt = 0; (DBG.errors || (DBG.errors = [])).push([Math.round(performance.now()), (ev.error || {}).code, (ev.error || {}).message]); console.warn("[s2s] realtime error:", ev.error && ev.error.message); break;
    }
  }

  const api = {
    model: key.data.model,
    /** a tap on the mic / her face while she speaks: true when a realtime answer was stopped */
    cut() {
      if (!S.botOn && !S.responding) return false;
      if (S.responding) send({ type: "response.cancel" });
      send({ type: "output_audio_buffer.clear" });
      botEnd(true); H.typing(false);
      return true;
    },
    mute(m) { if (S.track) S.track.enabled = !m; },
    /** something that happened on the screen (request form sent): the model is told; she speaks of it only when nobody is talking */
    note(text, speak = true) {
      send({ type: "conversation.item.create", item: { type: "message", role: "system", content: [{ type: "input_text", text }] } });
      if (speak && !S.botOn && !S.responding && !S.inSpeech) send({ type: "response.create" });
    },
    /** typed text goes into the same call */
    sendText(text) {
      if (H.libOn && H.libOn()) { try { H.libStop(); } catch (e) {} }   // ... over a filmed answer of the card
      if (S.botOn || S.responding) api.cut();
      S.userN = (S.userN || 0) + 1; S.itemId = null; S.unchecked = null;
      send({ type: "conversation.item.create", item: { type: "message", role: "user", content: [{ type: "input_text", text }] } });
      send({ type: "response.create" });
      turn("user", text); pace(text);
      if (H.heard) { try { H.heard(text); } catch (e) {} }
      S.lastVoice = performance.now(); S.waiting = true; H.typing(true); H.setStatus("thinking", true);
    },
    stop() {
      if (S.stopped) return;
      S.stopped = true;
      clearInterval(S.iv);
      if (S.botOn) botEnd(true);
      try { S.pc && S.pc.close(); } catch (e) {}
      try { S.track && S.track.stop(); } catch (e) {}
      try { if (S.el) { S.el.pause(); S.el.srcObject = null; } } catch (e) {}
      log("stopped");
    },
  };
  window.__hhS2S = api;
  return api;
}
