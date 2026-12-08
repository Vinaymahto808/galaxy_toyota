// Anam.ai avatar wrapper (TEST, 2026-12-02). Bundled to anam-avatar.bundle.js (npm run build:anam) and loaded by
// embed.html only with ?avatar=anam. Audio passthrough: Anam renders Neha's face lip-synced to the PCM we send;
// its own LLM / TTS / microphone are never used (disableInputAudio), so she keeps our OpenAI "marin" voice.
import { AnamEvent, createClient } from "@anam-ai/js-sdk";

export const ANAM_RATE = 24000;   // Anam's native rate (other rates are resampled server-side)

export class AnamAvatar {
  constructor(videoElementId, sessionToken) {
    this.videoElementId = videoElementId;
    this.sessionToken = sessionToken;
    this.client = null;
    this.input = null;
    this.handlers = new Map();
  }

  on(event, handler) {
    const list = this.handlers.get(event) || [];
    list.push(handler);
    this.handlers.set(event, list);
    return this;
  }

  #emit(event, ...args) {
    for (const h of this.handlers.get(event) || []) { try { h(...args); } catch (e) { console.warn("anam handler", e); } }
  }

  /** resolves once the first video frame plays; rejects on failure or after timeoutMs */
  async start(timeoutMs = 15000) {
    if (this.client) throw new Error("This AnamAvatar session has already started");
    if (!this.sessionToken) throw new Error("The server returned no Anam session token");
    const client = createClient(this.sessionToken, { disableInputAudio: true, metrics: { disableClientMetrics: true } });
    this.client = client;
    let closed = null, onClosed;
    const closedP = new Promise((_, rej) => { onClosed = rej; });
    closedP.catch(() => {});
    client.addListener(AnamEvent.CONNECTION_CLOSED, (code, details) => {
      closed = `${code}${details ? ": " + String(details).slice(0, 120) : ""}`;
      this.#emit("closed", closed);
      onClosed(new Error(closed));
    });
    client.addListener(AnamEvent.SERVER_WARNING, (m) => this.#emit("warning", m));
    // start phases (QA / the card's status line): session ready, WebRTC up, video track, first frame
    for (const [ev, name] of [[AnamEvent.SESSION_READY, "session_ready"], [AnamEvent.CONNECTION_ESTABLISHED, "connected"],
      [AnamEvent.VIDEO_STREAM_STARTED, "video_track"], [AnamEvent.VIDEO_PLAY_STARTED, "first_frame"]]) {
      client.addListener(ev, () => this.#emit("phase", name));
    }
    const played = new Promise((res) => client.addListener(AnamEvent.VIDEO_PLAY_STARTED, res));
    let timer;
    const timeout = new Promise((_, rej) => { timer = setTimeout(() => rej(new Error(closed || "Anam start timed out")), timeoutMs); });
    try {
      await Promise.race([client.streamToVideoElement(this.videoElementId), timeout, closedP]);
      this.#emit("phase", "stream_resolved");
      await Promise.race([played, timeout, closedP]);
    } finally { clearTimeout(timer); }
    if (closed) throw new Error(closed);
    this.input = client.createAgentAudioInputStream({ encoding: "pcm_s16le", sampleRate: ANAM_RATE, channels: 1 });
    this.#emit("start");
    return this;
  }

  /** one turn of audio: PCM16 LE mono at ANAM_RATE; chunks of ~100 ms, sent faster than real time */
  sendTurn(bytes) {
    if (!this.input) throw new Error("AnamAvatar has not started");
    const step = ANAM_RATE * 2 / 10;
    for (let i = 0; i < bytes.length; i += step) this.input.sendAudioChunk(bytes.subarray(i, Math.min(bytes.length, i + step)));
    this.input.endSequence();
  }

  /** streaming: PCM16 LE mono at ANAM_RATE, any size; the sequence stays open until endSequence() */
  sendChunk(bytes) {
    if (!this.input) throw new Error("AnamAvatar has not started");
    this.input.sendAudioChunk(bytes);
  }

  endSequence() {
    try { this.input?.endSequence(); } catch (e) {}
  }

  interrupt() {
    try { this.client?.interruptPersona(); } catch (e) {}
    try { this.input?.endSequence(); } catch (e) {}
  }

  async stop() {
    const client = this.client;
    this.client = null; this.input = null;
    if (client) await client.stopStreaming();
  }
}
