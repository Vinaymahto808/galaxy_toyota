/* Speech-to-speech for the Neha card (embed.html ?s2s=1, server default HUMAN_BOT_S2S=1), 2026-12-08.
 *
 * One OpenAI Realtime model hears the customer and speaks back (voice marin), instead of mic -> /stt -> /chat -> /tts.
 *   - The browser opens a WebRTC call straight to OpenAI with a short-lived client secret from POST /rt/session
 *     {mode: "s2s"} (llm/rt_voice.py mints it; the API key never reaches the browser).
 *   - Facts never come from the model's memory: it calls toyota_answer / kb_search / book_request, which this module
 *     relays to POST /rt/tool (the chained card's own llm/toyota.py data answers, the website KB, the lead file).
 *   - Her voice: with the Anam face live (?live=anam) the WebRTC track is muted here and its PCM (24 kHz, AudioWorklet)
 *     goes into Anam's audio passthrough, so Anam plays it with matching lips. Without Anam the track plays here and the
 *     2D face's mouth follows its loudness.
 *   - Barge-in: the Realtime semantic VAD cuts her answer server-side (interrupt_response); here Anam is interrupted and
 *     the UI goes back to listening. A tap on the mic / her face while she speaks cancels the response the same way.
 *   - Captions come from the realtime transcripts; each finished turn is posted to /rt/turn (this server only), so the
 *     conversation is recorded like a chained one.
 * Why WebRTC (not a WebSocket with PCM deltas): the call gets the browser's jitter buffer, Opus and echo cancellation for
 * free, the server knows exactly how much of her answer was heard when it truncates on a barge-in, and the no-Anam path
 * needs no hand-made audio scheduler. The PCM for Anam is tapped from the same track.
 * The card keeps everything else (face, captions, mic button, request form). start() throws on any failure and the card
 * falls back to the chained pipeline.
 */
const WORKLET = `class Pcm extends AudioWorkletProcessor { process(inp) { const ch = inp[0] && inp[0][0]; if (ch) { const o = new Int16Array(ch.length);
  for (let i = 0; i < ch.length; i++) { const s = Math.max(-1, Math.min(1, ch[i])); o[i] = s < 0 ? s * 32768 : s * 32767; } this.port.postMessage(o.buffer, [o.buffer]); } return true; } }
  registerProcessor("s2s-pcm24", Pcm);`;

const postJ = (url, body, ms = 10000) => {
  const ctl = new AbortController(), t = setTimeout(() => ctl.abort(), ms);
  return fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}), signal: ctl.signal })
    .then(async (r) => ({ ok: r.ok, status: r.status, data: await r.json().catch(() => ({})) }))
    .finally(() => clearTimeout(t));
};
const LAM_VIS = ["C", "B", "D", "C", "E", "H", "C", "B", "F", "D"];   // mouth classes (lam_stage.js VIS) while she speaks
const rmsOf = (an, buf) => { an.getFloatTimeDomainData(buf); let s = 0; for (let i = 0; i < buf.length; i++) s += buf[i] * buf[i]; return Math.sqrt(s / buf.length); };

export async function start(H) {
  const { state, LIVE, MIC, $ } = H;
  const T0 = performance.now();
  const S = {
    pc: null, dc: null, track: null, el: null, rs: null, ac24: null, an: null, abuf: null, liveAn: null, liveSrc: null,
    botOn: false, route: "local", tailT: 0, responding: false, stopped: false, userEl: null, botEl: null, botText: "",
    lastVoice: 0, waiting: false, heard: false, quietAt: 0, mouth: false, iv: 0, lat: [], pend: [], pendN: 0, cutResp: null,
  };
  const DBG = (window.__s2s = { S, lat: S.lat, events: [], tools: [], usage: [], t0: Date.now() });
  const log = (...a) => console.log("[s2s]", ...a);
  const send = (o) => { try { if (S.dc && S.dc.readyState === "open") S.dc.send(JSON.stringify(o)); } catch (e) {} };
  const anamOk = () => !!(LIVE.anam && LIVE.on && !$("live").muted);

  // ---- 1. the client secret (our server; the API key stays there)
  const key = await postJ("/rt/session", { session_id: state.sid, mode: "s2s" }, 12000);
  if (!key.ok || !key.data || !key.data.value) throw new Error("rt/session " + key.status + " " + ((key.data && key.data.error) || ""));
  // ---- 2. the card's own mic (echo cancellation on), cloned for the call
  const mic = await H.micStream();
  const src = mic && mic.getAudioTracks()[0];
  if (!src) throw new Error("no microphone");
  S.track = src.clone(); S.track.enabled = !state.muted;
  // ---- 3. WebRTC to OpenAI
  const pc = S.pc = new RTCPeerConnection();
  pc.addTrack(S.track, new MediaStream([S.track]));
  const dc = S.dc = pc.createDataChannel("oai-events");
  dc.onmessage = (m) => { let ev; try { ev = JSON.parse(m.data); } catch (e) { return; } onEvent(ev); };
  pc.ontrack = (e) => onTrack(e.streams[0] || new MediaStream([e.track]));
  pc.onconnectionstatechange = () => {
    if (!S.stopped && ["failed", "closed", "disconnected"].includes(pc.connectionState)) { console.warn("[s2s] call", pc.connectionState); api.stop(); H.lost(); }
  };
  const offer = await pc.createOffer(); await pc.setLocalDescription(offer);
  const ctl = new AbortController(), to = setTimeout(() => ctl.abort(), 10000);
  let r;
  try { r = await fetch(key.data.calls_url, { method: "POST", body: offer.sdp, signal: ctl.signal, headers: { Authorization: "Bearer " + key.data.value, "Content-Type": "application/sdp" } }); }
  finally { clearTimeout(to); }
  if (!r.ok) { pc.close(); throw new Error("OpenAI call " + r.status); }
  await pc.setRemoteDescription({ type: "answer", sdp: await r.text() });
  await new Promise((res, rej) => {
    if (dc.readyState === "open") return res();
    const t = setTimeout(() => rej(new Error("data channel timeout")), 10000);
    dc.onopen = () => { clearTimeout(t); res(); };
  }).catch((e) => { pc.close(); throw e; });
  log("connected in", Math.round(performance.now() - T0), "ms, model", key.data.model, "voice", key.data.voice);
  DBG.model = key.data.model;

  // ---- her voice
  async function onTrack(rs) {
    S.rs = rs;
    const el = S.el = new Audio(); el.autoplay = true; el.muted = true; el.srcObject = rs;   // an element keeps the remote audio flowing (Chrome)
    el.play().catch(() => {});
    try {                                                     // loudness: lips (2D), latency meter
      const ac = H.ensureActx();
      S.an = ac.createAnalyser(); S.an.fftSize = 512; S.abuf = new Float32Array(512);
      ac.createMediaStreamSource(rs).connect(S.an);
    } catch (e) { S.an = null; }
    try {                                                     // PCM16 24 kHz for Anam's passthrough
      const ac = S.ac24 = new AudioContext({ sampleRate: 24000 });
      await ac.audioWorklet.addModule(URL.createObjectURL(new Blob([WORKLET], { type: "text/javascript" })));
      const node = new AudioWorkletNode(ac, "s2s-pcm24");
      ac.createMediaStreamSource(rs).connect(node);
      node.port.onmessage = (e) => toAnam(new Int16Array(e.data));
      ac.resume().catch(() => {});
    } catch (e) { console.warn("[s2s] no PCM tap, Anam cannot be fed:", e && e.message); S.ac24 = null; }
  }
  function toAnam(a) {
    if (S.route !== "anam" || !(S.botOn || performance.now() < S.tailT) || !LIVE.anam) { S.pend = []; S.pendN = 0; return; }
    S.pend.push(a); S.pendN += a.length;
    if (S.pendN < 960) return;                                // ~40 ms chunks
    const out = new Int16Array(S.pendN); let o = 0; for (const p of S.pend) { out.set(p, o); o += p.length; }
    S.pend = []; S.pendN = 0;
    try { LIVE.anam.sendChunk(new Uint8Array(out.buffer)); } catch (e) { console.warn("[s2s] Anam send failed", e); }
  }
  function liveAnalyser() {                                   // Anam's own audio (what the customer hears with the face on)
    try {
      const s = $("live").srcObject;
      if (!s || !s.getAudioTracks || !s.getAudioTracks().length) return null;
      if (S.liveSrc !== s) { S.liveSrc = s; const ac = H.ensureActx(); S.liveAn = ac.createAnalyser(); S.liveAn.fftSize = 512; ac.createMediaStreamSource(s).connect(S.liveAn); }
      return S.liveAn;
    } catch (e) { return null; }
  }

  // ---- speaking / listening UI on the card
  function botStart() {
    if (S.botOn) return;
    S.botOn = true; S.route = anamOk() ? "anam" : "local";
    if (S.route === "anam") H.anamUnmute();
    if (S.el) S.el.muted = S.route === "anam";               // one voice: Anam plays it, else this element
    if (S.route === "anam") LIVE.talking = true;
    H.typing(false);
    document.body.classList.add("speaking"); $("mic").classList.add("hold");
    H.setStatus("speaking", true);
    try { H.wave(true); H.react("talking", null, { emotion: "warm", text: S.botText }); } catch (e) {}
  }
  function botEnd(cut) {
    if (!S.botOn && !cut) return;
    S.botOn = false;
    if (S.route === "anam" && LIVE.anam) {
      if (cut) { try { LIVE.anam.interrupt(); } catch (e) {} }
      else { S.tailT = performance.now() + 350; const a = LIVE.anam; setTimeout(() => { if (!S.botOn && LIVE.anam === a) a.endSequence(); }, 380); }
    }
    if (S.el) S.el.muted = true;
    LIVE.talking = false;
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
    const outAn = S.route === "anam" && S.botOn ? liveAnalyser() : S.an;
    let b = 0; try { if (outAn) b = rmsOf(outAn, S.abuf); } catch (e) {}
    if (m > 0.02 && !S.heard && !state.muted) S.lastVoice = now;
    if (b > 0.01) {
      if (S.waiting && S.lastVoice) {
        const lag = Math.round(now - S.lastVoice); S.waiting = false;
        S.lat.push({ lag, route: S.route, at: Date.now() }); log("lag_ms=" + lag + " (" + S.route + ")");
      }
      S.heard = true; S.quietAt = 0;
      if (S.botOn && S.route === "local") lips(true);
    } else if (S.heard) {
      if (!S.quietAt) S.quietAt = now;
      else if (now - S.quietAt > 160) { S.heard = false; lips(false); }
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
  async function runTools(items) {
    const calls = (items || []).filter((x) => x.type === "function_call");
    if (!calls.length) return;
    for (const c of calls) {
      const t0 = performance.now();
      let res;
      try { res = await postJ("/rt/tool", { session_id: state.sid, name: c.name, arguments: c.arguments, call_id: c.call_id }, 12000); }
      catch (e) { res = { ok: false, data: { error: "tool unreachable" } }; }
      const out = res.data || { error: "no answer" };
      DBG.tools.push({ name: c.name, args: String(c.arguments).slice(0, 200), out: JSON.stringify(out).slice(0, 400), ms: Math.round(performance.now() - t0) });
      log("tool", c.name, res.status, Math.round(performance.now() - t0) + " ms");
      send({ type: "conversation.item.create", item: { type: "function_call_output", call_id: c.call_id, output: JSON.stringify(out) } });
    }
    if (!S.stopped) send({ type: "response.create" });
  }
  // the customer's words also pick the website page to open (server `navigate`, as in the chained card's /chat stream)
  const turn = (role, text, extra) => { if (text && state.sid) postJ("/rt/turn", Object.assign({ session_id: state.sid, role, text }, extra || {}))
    .then((r) => { const nv = r && r.data && r.data.navigate; if (nv && H.showPage) { try { H.showPage(nv); } catch (e) {} } }).catch(() => {}); };

  function onEvent(ev) {
    DBG.events.push([Math.round(performance.now()), ev.type]); if (DBG.events.length > 400) DBG.events.splice(0, 100);
    switch (ev.type) {
      case "input_audio_buffer.speech_started":
        if (S.botOn) botEnd(true);                            // barge-in: the server already cancelled + truncated
        // (over the card's own greeting clip, its bargeWatch stops the greeting as in the chained card)
        H.setStatus("listening", true);
        try { H.react("listening"); } catch (e) {}
        S.userEl = H.add("…", "user"); S.botEl = null; S.waiting = false;
        break;
      case "input_audio_buffer.speech_stopped":
        S.waiting = true; H.setStatus("thinking", true); H.typing(true);
        break;
      case "conversation.item.input_audio_transcription.completed": {
        const t = String(ev.transcript || "").trim();
        if (S.userEl) { if (t) S.userEl.textContent = t; else S.userEl.remove(); }
        else if (t) H.add(t, "user");
        S.userEl = null;
        turn("user", t);
        break;
      }
      case "response.created": S.responding = true; S.botText = ""; break;
      case "output_audio_buffer.started": botStart(); break;
      case "output_audio_buffer.stopped": botEnd(false); break;
      case "output_audio_buffer.cleared": botEnd(true); break;
      case "response.output_audio_transcript.delta":
        S.botText += ev.delta || "";
        if (!S.botEl) { H.typing(false); S.botEl = H.add("", "bot"); }
        S.botEl.textContent = S.botText;
        break;
      case "response.output_audio_transcript.done":
        turn("assistant", String(ev.transcript || S.botText).trim(), S.cutResp === ev.response_id ? { interrupted: true } : null);
        S.botEl = null;
        break;
      case "response.done": {
        S.responding = false;
        const rsp = ev.response || {};
        if (rsp.usage) { DBG.usage.push(rsp.usage); if (DBG.usage.length > 100) DBG.usage.shift(); }
        if (rsp.status === "completed") runTools(rsp.output);
        else if (rsp.status === "failed") console.warn("[s2s] response failed", JSON.stringify(rsp.status_details || {}).slice(0, 200));
        if (!S.botOn) H.typing(false);
        break;
      }
      case "error": console.warn("[s2s] realtime error:", ev.error && ev.error.message); break;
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
    /** typed text goes into the same call */
    sendText(text) {
      if (S.botOn || S.responding) api.cut();
      send({ type: "conversation.item.create", item: { type: "message", role: "user", content: [{ type: "input_text", text }] } });
      send({ type: "response.create" });
      turn("user", text);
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
      try { S.ac24 && S.ac24.close(); } catch (e) {}
      log("stopped");
    },
  };
  window.__hhS2S = api;
  return api;
}
