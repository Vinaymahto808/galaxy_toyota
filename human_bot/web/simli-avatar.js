import { LogLevel, SimliClient } from "simli-client";

export class SimliAvatar {
  constructor(videoElement, audioElement, sessionToken) {
    this.videoElement = videoElement;
    this.audioElement = audioElement;
    this.sessionToken = sessionToken;
    this.client = null;
    this.handlers = new Map();
  }

  on(event, handler) {
    const handlers = this.handlers.get(event) || [];
    handlers.push(handler);
    this.handlers.set(event, handlers);
    if (this.client) this.client.on(event, handler);
    return this;
  }

  async start() {
    if (this.client) throw new Error("This SimliAvatar session has already started");
    if (!this.sessionToken) throw new Error("The server returned no Simli session token");

    const client = new SimliClient(
      this.sessionToken,
      this.videoElement,
      this.audioElement,
      null,
      LogLevel.ERROR,
    );
    this.client = client;
    for (const [event, handlers] of this.handlers) {
      for (const handler of handlers) client.on(event, handler);
    }
    client.on("video_info", (serialized) => this.#applyVideoInfo(serialized));
    await client.start();
    return this;
  }

  #applyVideoInfo(serialized) {
    try {
      const info = typeof serialized === "string" ? JSON.parse(serialized) : serialized;
      const { width, height } = info?.video_metadata || {};
      if (Number.isFinite(width) && width > 0 && Number.isFinite(height) && height > 0) {
        this.videoElement.style.aspectRatio = `${width} / ${height}`;
      }
    } catch (error) {
      console.warn("Could not read Simli video metadata:", error);
    }
  }

  sendAudioData(pcm16) {
    if (!this.client) throw new Error("SimliAvatar has not started");
    this.client.sendAudioData(pcm16);
  }

  clearBuffer() {
    this.client?.ClearBuffer();
  }

  setCamera(camera, options) {
    if (!this.client) throw new Error("SimliAvatar has not started");
    this.client.setCamera(camera, options);
  }

  setBackground(backgroundId) {
    if (!this.client) throw new Error("SimliAvatar has not started");
    this.client.setBackground(backgroundId);
  }

  setForeground(foregroundId) {
    if (!this.client) throw new Error("SimliAvatar has not started");
    this.client.setForeground(foregroundId);
  }

  async stop() {
    const client = this.client;
    this.client = null;
    if (client) await client.stop();
  }
}
