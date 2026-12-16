/* TalkingHead TEST stage (?avatar=th, 2026-12-07 owner: "TalkingHead open-source free test karna hai").
   A 3D avatar rendered in the visitor's own browser (three.js + met4citizen/TalkingHead, MIT, vendor/talkinghead/),
   so it costs nothing per user. It is ONLY the face/body: the card keeps its own audio (/tts clips), mic, barge-in,
   captions and flows. Every frame the mouth (jawOpen + a little viseme_aa) follows what is actually being heard
   (signals().jaw); a sentence's emotion sets the mood, and its gesture now and then plays a hand gesture.
   NOTE: the sample avatars are NOT Neha (face1) and brunette/avaturn are non-commercial sample models: test only. */
import { TalkingHead } from "talkinghead";

const MOODS = { enthusiastic: "happy", happy: "happy", warm: "happy", friendly: "happy", excited: "happy", empathetic: "sad",
  sorry: "sad", concerned: "sad", sad: "sad" };
// our gesture names (persona / react) -> TalkingHead's built-in hand gestures
const GEST = { lean_in: "index", explain: "side", open_palm: "side", point: "index", count: "index", thumbs_up: "thumbup",
  thumbsup: "thumbup", approve: "ok", ok: "ok", shrug: "shrug", unsure: "shrug", greet: "handup", wave: "handup", hello: "handup" };

/* TalkingHead renders at modelPixelRatio * devicePixelRatio. Desktop (dpr 1-1.5) gets mild supersampling (1.5-2.5x) for a
   crisp face; phones (coarse pointer, dpr 2-3) stay at <= 2x so the GPU and battery are not hammered. */
function pixelRatio() {
  const dpr = window.devicePixelRatio || 1;
  const phone = window.matchMedia && matchMedia("(pointer: coarse)").matches;
  const eff = phone ? Math.min(dpr, 2) : Math.min(2.5, Math.max(1.5, dpr * 1.25));
  return eff / dpr;
}

/* After load: anisotropic filtering on every map and sRGB base colour. Hair and teeth: the room environment map made the
   hair rims (Fresnel) and the teeth look silvery/grey, so they keep only a soft sheen. (Alpha-to-coverage on the hair cards
   was tried and looked more strand-scratchy than the model's own blended cards, so it is not used.) Generic by material
   name, so the sample models (avaturn, brunette) get the same treatment. */
function polish(head) {
  const r = head.renderer, root = head.armature || head.scene;
  if (!r || !root) return;
  const aniso = Math.min(8, r.capabilities.getMaxAnisotropy ? r.capabilities.getMaxAnisotropy() : 1);
  root.traverse((o) => {
    if (!o.isMesh) return;
    for (const m of [].concat(o.material || [])) {
      for (const k of ["map", "normalMap", "roughnessMap", "metalnessMap", "aoMap", "emissiveMap"]) {
        const t = m[k]; if (!t) continue;
        t.anisotropy = aniso;
        if (k === "map" && t.colorSpace !== "srgb") t.colorSpace = "srgb";
        t.needsUpdate = true;
      }
      const name = ((m.name || "") + " " + (o.name || "")).toLowerCase();
      if (/hair/.test(name)) m.envMapIntensity = 0.3;
      else if (/teeth|tongue/.test(name)) m.envMapIntensity = 0.45;
    }
  });
}

export async function start({ stage, url, signals, onLost }) {
  const node = document.createElement("div");
  node.id = "th"; node.className = "thwrap";
  stage.appendChild(node);
  let head = null, lastMood = "neutral", lastGestAt = 0, jawSm = 0, externalSpeaking = false;
  head = new TalkingHead(node, {
    ttsEndpoint: null, lipsyncModules: ["en"], lipsyncLang: "en", cameraView: "upper", avatarMute: true,
    modelFPS: 30, modelPixelRatio: pixelRatio(), cameraRotateEnable: false, cameraZoomEnable: false,
    cameraPanEnable: false,
    lightDirectColor: 0x9a938d,       // TalkingHead's default key (0x8888aa) is bluish: it tinted dark hair lilac and skin grey
    avatarIdleEyeContact: 0.35, avatarIdleHeadMove: 0.4,
    avatarSpeakingEyeContact: 0.65, avatarSpeakingHeadMove: 0.88,
    update: () => {
      if (!head || !head.mtAvatar) return;
      const s = signals() || {};
      const speaking = Boolean(s.speaking);
      if (speaking !== externalSpeaking) {
        externalSpeaking = speaking;
        // The card owns playback, so TalkingHead's speakAudio() is never called. Mirror its public state
        // and restart only the head/eye loops so animFactory selects the library's speaking templates now,
        // instead of waiting for a long idle loop to expire.
        head.isSpeaking = speaking;
        head.stateName = speaking ? "speaking" : "idle";
        if (Array.isArray(head.animQueue) && typeof head.animFactory === "function") {
          for (const name of ["head", "eyes"]) {
            const i = head.animQueue.findIndex((a) => a.template?.name === name);
            if (i < 0) continue;
            const template = head.animQueue[i].template;
            head.animQueue.splice(i, 1);
            head.animQueue.push(head.animFactory(template, -1));
          }
        }
      }
      const target = speaking ? Math.max(0, Math.min(1, s.jaw || 0)) : 0;
      jawSm += (target - jawSm) * (target > jawSm ? 0.55 : 0.35);     // fast open, slightly slower close: no flicker
      const set = (k, v) => { const m = head.mtAvatar[k]; if (m) Object.assign(m, { realtime: v, needsUpdate: true }); };
      set("jawOpen", jawSm * 0.5);
      set("viseme_aa", jawSm * 0.25);      // less "aa": wide visemes pushed the tongue forward and bared the canines
      set("mouthClose", 0);
    },
  });
  try {
    await head.showAvatar({ url, body: "F", avatarMood: "neutral", lipsyncLang: "en",
      baseline: { headRotateX: -0.04, eyeBlinkLeft: 0.12, eyeBlinkRight: 0.12 } });
  } catch (e) {
    try { head.stop && head.stop(); } catch (_) {}
    node.remove();
    throw e;
  }
  try { polish(head); } catch (e) { console.warn("th polish", e && e.message); }
  const lost = (e) => { e.preventDefault(); onLost && onLost(); };
  node.querySelector("canvas")?.addEventListener("webglcontextlost", lost);
  return {
    head,
    /* a sentence starts (react "talking") or the turn changes state */
    react(state, gesture, emotion) {
      if (!head) return;
      const mood = (state === "talking" && MOODS[emotion]) || "neutral";
      if (mood !== lastMood) { try { head.setMood(mood); } catch (e) {} lastMood = mood; }
      if (state === "listening") { try { head.makeEyeContact(1500); } catch (e) {} }
      const g = GEST[gesture];
      const now = performance.now();
      if (state === "talking" && g && now - lastGestAt > 4500) {      // a gesture now and then, not on every sentence
        lastGestAt = now;
        try { head.playGesture(g, 2.2, Math.random() < 0.5); } catch (e) {}
      }
    },
    dispose() {
      try { head.stop && head.stop(); } catch (e) {}
      head = null; node.remove();
    },
  };
}
