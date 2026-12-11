/* LAM TEST stage (?avatar=lam, 2026-12-07). Neha's own one-photo Gaussian head (aigc3d/LAM, LAM-20K weights, made on CPU
   from face/portrait/neha_toyota_edit_raw_1024x1360.png only) rendered in the visitor's browser with
   gaussian-splat-renderer-for-lam (MIT, vendor/lam/). It is ONLY the face: the card keeps its own audio (/tts clips), mic,
   barge-in, captions and flows. Every frame the mouth (jawOpen + a little mouthLowerDown / mouthFunnel) follows what is
   actually being heard (signals().jaw), she blinks on a natural timer, and the card's react() states pick the renderer's
   body/head animation (Idle / Listening / Thinking / Responding).
   LICENCE: the LAM model weights (and so this avatar asset, vendor/lam/neha_oac.zip) are NON-COMMERCIAL: test mode only.
   The bundle imports a WebGPU debug helper from greggman.github.io: embed.html's import map points it at vendor/lam/noop.js. */
const BUNDLE = "/vendor/lam/gaussian-splat-renderer-for-lam.module.js";

const NAMES = ["browDownLeft", "browDownRight", "browInnerUp", "browOuterUpLeft", "browOuterUpRight", "mouthCheekPuff",
  "cheekSquintLeft", "cheekSquintRight", "eyeBlinkLeft", "eyeBlinkRight", "eyeLookDownLeft", "eyeLookDownRight",
  "eyeLookInLeft", "eyeLookInRight", "eyeLookOutLeft", "eyeLookOutRight", "eyeLookUpLeft", "eyeLookUpRight",
  "eyeSquintLeft", "eyeSquintRight", "eyeWideLeft", "eyeWideRight", "jawForward", "jawLeft", "jawOpen", "jawRight",
  "mouthClose", "mouthDimpleLeft", "mouthDimpleRight", "mouthFrownLeft", "mouthFrownRight", "mouthFunnel", "mouthLeft",
  "mouthLowerDownLeft", "mouthLowerDownRight", "mouthPressLeft", "mouthPressRight", "mouthPucker", "mouthRight",
  "mouthRollLower", "mouthRollUpper", "mouthShrugLower", "mouthShrugUpper", "mouthSmileLeft", "mouthSmileRight",
  "mouthStretchLeft", "mouthStretchRight", "mouthUpperUpLeft", "mouthUpperUpRight", "noseSneerLeft", "noseSneerRight",
  "tongueOut"];
const WARM = { smile: { enthusiastic: 0.22, happy: 0.2, warm: 0.16, friendly: 0.16, excited: 0.22 },
  brow: { empathetic: 0.25, sorry: 0.3, concerned: 0.3, sad: 0.3 } };
// the card's react() states -> the renderer's chat states (they choose the template body/head animation)
const CHAT = { listening: "Listening", backchannel: "Listening", thinking: "Idle", talking: "Responding" };   // thinking: the renderer's own
// "Thinking" body animation pushes the head toward the camera (rx_thinking.png, 2026-12-08); RXD.thinking does it instead
/* Visemes (2026-12-08, owner: "bolte time kaise lag rahi hai, fix that"). The card's /tts_cues mouth classes
   (llm/visemes.py), read under the same clip clock as the 2D lips (embed.html exposes the cue as signals().cue), as
   ARKit targets for LAM's mouth. Openings are kept natural: jaw at most ~0.3, teeth only lightly visible.
     A p/b/m closed   B t/d/n/s/r, short e   C a/aa open   D i/ee wide   E o/au round   F u/oo/w pucker
     G f/v lip under teeth   H l   X rest */
const VIS = {
  // rest: relaxed, lips visibly parted (owner 2026-12-08 again: "band kr ke rki h") - no press, no mouthClose anywhere
  X: { jawOpen: 0.06, mouthLowerDownLeft: 0.16, mouthLowerDownRight: 0.16, mouthUpperUpLeft: 0.07, mouthUpperUpRight: 0.07 },
  // the only closure: p / b / m, brief (30 ms closing ease), a soft touch rather than a press
  A: { jawOpen: 0.01, mouthPressLeft: 0.06, mouthPressRight: 0.06 },
  // speech: clear but modest openings, about the 2D card's LivePortrait lips; vowels open visibly
  B: { jawOpen: 0.12, mouthLowerDownLeft: 0.3, mouthLowerDownRight: 0.3, mouthUpperUpLeft: 0.15, mouthUpperUpRight: 0.15, mouthStretchLeft: 0.08, mouthStretchRight: 0.08 },
  C: { jawOpen: 0.27, mouthLowerDownLeft: 0.38, mouthLowerDownRight: 0.38, mouthUpperUpLeft: 0.18, mouthUpperUpRight: 0.18 },
  D: { jawOpen: 0.13, mouthStretchLeft: 0.22, mouthStretchRight: 0.22, mouthSmileLeft: 0.1, mouthSmileRight: 0.1, mouthLowerDownLeft: 0.26, mouthLowerDownRight: 0.26, mouthUpperUpLeft: 0.15, mouthUpperUpRight: 0.15 },
  E: { jawOpen: 0.2, mouthFunnel: 0.4, mouthPucker: 0.1, mouthLowerDownLeft: 0.18, mouthLowerDownRight: 0.18 },
  F: { jawOpen: 0.09, mouthPucker: 0.42, mouthFunnel: 0.25, mouthLowerDownLeft: 0.08, mouthLowerDownRight: 0.08 },
  G: { jawOpen: 0.07, mouthRollLower: 0.28, mouthUpperUpLeft: 0.16, mouthUpperUpRight: 0.16 },
  H: { jawOpen: 0.16, mouthLowerDownLeft: 0.26, mouthLowerDownRight: 0.26, mouthUpperUpLeft: 0.12, mouthUpperUpRight: 0.12 },
};
const MOUTH = [...new Set(Object.values(VIS).flatMap((o) => Object.keys(o)))];
const JAW_MAX = 0.32;   // open vowels peak ~0.15-0.2: no gaping jaw, no lower teeth / tongue
/* Reactions (Phase E, 2026-12-08). Blended ADDITIVELY on top of the lip-sync and the idle layer, each eased in / out
   (no snaps) and clamped. bs: ARKit deltas at intensity 1; yaw / pitch / roll: head offsets in degrees; nod: a pitch
   pulse (degrees) over ms. hold: stays until cleared (bot states); otherwise it ends after ms.
   While she speaks the lip-sync owns the mouth: reaction mouth channels are scaled down (press: off, smile: 25 %). */
const RXD = {
  listening: { hold: true, bs: { browInnerUp: 0.1 }, roll: 0.5, pitch: 0.4 },
  thinking: { hold: true, bs: { browInnerUp: 0.22, mouthPressLeft: 0.08, mouthPressRight: 0.08, eyeLookUpLeft: 0.3, eyeLookUpRight: 0.3,
    eyeLookOutLeft: 0.22, eyeLookInRight: 0.22 }, yaw: 0.8, pitch: -0.6 },
  smile: { ms: 2200, bs: { mouthSmileLeft: 0.5, mouthSmileRight: 0.5, cheekSquintLeft: 0.3, cheekSquintRight: 0.3,
    eyeSquintLeft: 0.15, eyeSquintRight: 0.15 } },
  brows: { ms: 900, bs: { browInnerUp: 0.5, browOuterUpLeft: 0.45, browOuterUpRight: 0.45 } },
  nod: { ms: 420, nod: 3.5 },
};
const RX_TRANSIENT = ["smile", "brows", "nod"];
const RX_KEYS = [...new Set(Object.values(RXD).flatMap((d) => Object.keys(d.bs || {})))];   // zeroed each frame, then re-added
const CAP = (k) => (k.startsWith("eyeBlink") ? 1 : k === "jawOpen" ? JAW_MAX : 0.6);
/* face1's uniform plate (vendor/lam/neha_body.webp = the photo's rows 700..1359, alpha faded in over rows 770..880,
   i.e. from under the chin); the photo's eye centres (tracking landmarks mapped back to the 1024x1360 photo) align it */
/* the plate is the 2D card's own stage (bench/lam_plate2d.mjs: the half-body card as it draws face1, no UI, 840x1240 =
   a 420x620 card at 2x); its eyes (template-matched): mid (422.6, 451.6), 128.4 px apart. The LAM camera is framed so
   her eyes land exactly there, at the plate's scale */
const BODY = { url: "/vendor/lam/card2d_plate.webp?v=20261208r1", w: 840, h: 1240, eyeMid: [412.5, 398.5], eyeDist: 137 };   // eye centres: OpenCV eye detector on the plate (the earlier template estimate was ~50 px low)
/* owner 2026-12-08 (5th): "double head" - the plate is now HEADLESS (the 2D head and hair above the collar replaced by
   the backdrop, fitted as a smooth surface; bench note in the report), and the LAM canvas shows everything above the
   collar line (plate rows 700..745 fade), so exactly one head - hers - is drawn */
/* owner 2026-12-08 (4th): "exactly like the 2D card" - the whole face1 portrait is the plate (real uniform, hair, backdrop);
   the LAM canvas is masked to the head (an ellipse that ends under the chin), so its soft splat shoulders never show */
/* owner 2026-12-08 (5th, approved): "2D card ka asli muh lagao LAM par" - the 2D card's own mouth (its LivePortrait lip
   atlas, drawn by the card's puppet under the same cue clock: real lips and teeth) is copied each frame from the
   puppet canvas (#puppet, 640x852 portrait space) over LAM's mouth, feathered. Portrait -> plate: x 1.145 + 52.9,
   y 1.145 + 138.8 (template match of avatar_puppet/base.webp in card2d_plate, score 0.985). BOX = the copied region */
const M2D = { s: 1.145, ox: 52.9, oy: 138.8, box: [228, 300, 408, 424] };   // nostrils (y 306) stay LAM's: the top fades out above the lip
const FACEMASK = { cy: num0("lamfcy", 1.664), rx: num0("lamfrx", 0.062), ry: num0("lamfry", 0.088), solid: num0("lamfs", 0.7) };   // ends above the jaw line: jaw and chin are the photo's (no lighter jaw edge)
const EYES = { y: 1.692, z: 0.066, half: 0.031 };    // skin.glb eyeball centres
const MOUTH3D = { x: 0.025, seam: 1.633, z: 0.094 };   // lip seam as rendered (skin.glb midline seam 1.6275 + the splats' own lift, measured on screen) and the corners' half-width
function num0(k, d) { const v = parseFloat(new URLSearchParams(location.search).get(k)); return Number.isFinite(v) ? v : d; }
const BG = "#f6dcc8";   // the card's warm peach (.sun gradients, 50 % stop): the canvas clears to it, the vignette fades into it

/* Same budget as th_stage.js: desktop (dpr 1-1.5) renders at 1.5-2.5x for a crisper face; phones stay at <= 2x. */
function pixelRatio() {
  const dpr = window.devicePixelRatio || 1;
  const phone = window.matchMedia && matchMedia("(pointer: coarse)").matches;
  return phone ? Math.min(3, dpr * 1.5) : Math.min(3, Math.max(2.5, dpr * 2));   // HD face (owner 2026-12-08): the face box renders ~2.5-3x screen res, downscaled
}

function css() {
  if (document.getElementById("lam-css")) return;
  const s = document.createElement("style");
  s.id = "lam-css";
  s.textContent = `
  #nprogress { display:none !important; }    /* the bundle's own download bar */
  .lamwrap { background:${BG}; }
  .lamwrap canvas:not(.lam2dmouth) { position:absolute; inset:0; width:100% !important; height:100% !important; display:block; z-index:1; }
  .lamwrap.lamsharp canvas:not(.lam2dmouth) { filter:url(#lamsharp); }
  .lamwrap { transform-origin:50% 60%; will-change:transform; }
  /* 2026-12-08: behind the (transparent-cleared) splat canvas. The one-photo head has no mouth cavity: where the lips
     part, the canvas is see-through, so a soft dark mouth with a row of off-white upper teeth sits behind the lips and
     shows only through that gap (jaw-driven). Below the neck, face1's own uniform (a plate cut from the photo, faded in
     under the chin) gives the 2D card's head-and-shoulders framing. */
  .lamwrap .lammouth { position:absolute; left:0; top:0; z-index:2; pointer-events:none; opacity:0; border-radius:50%;
    background:
      radial-gradient(ellipse 56% 62% at 50% -6%, rgba(240,234,226,var(--t,0)) 0 68%, rgba(214,200,192,calc(var(--t,0)*.7)) 74%, rgba(214,200,192,0) 80%),
      radial-gradient(ellipse 50% 50% at 50% 50%, rgba(92,28,36,.95) 0%, rgba(108,36,44,.92) 55%, rgba(140,58,66,.55) 82%, rgba(160,80,88,0) 100%);
    filter: blur(0.45px); }
  .lamwrap .lam2dmouth { position:absolute; left:0; top:0; z-index:2; pointer-events:none; transform-origin:0 0;
    -webkit-mask-image: radial-gradient(ellipse 50% 50% at 50% 40%, #000 62%, transparent 100%), linear-gradient(180deg, transparent 0 7%, #000 18%);
    -webkit-mask-composite: source-in;
    mask-image: radial-gradient(ellipse 50% 50% at 50% 40%, #000 62%, transparent 100%), linear-gradient(180deg, transparent 0 7%, #000 18%);
    mask-composite: intersect; }
  .lamwrap .lamface { position:absolute; left:0; top:0; z-index:1; pointer-events:none; }
  .lamwrap .lambody { position:absolute; left:0; top:0; z-index:0; pointer-events:none; display:none; }
  .lamwrap.lambodyon .lambody { display:block; }
  .lamwrap.lambodyon .lamveil { background: none; }
  /* head and shoulders: the one-photo model is soft below the collarbones, so the bottom fades into the backdrop and a
     soft vignette keeps the edges warm; a faint top light like the 2D card's .sun */
  .lamwrap .lamveil { position:absolute; inset:0; pointer-events:none; z-index:3;
    background:
      linear-gradient(180deg, rgba(246,220,200,0) 50%, rgba(246,220,200,.75) 62%, ${BG} 74%),
      radial-gradient(ellipse 60% 56% at 50% 36%, rgba(246,220,200,0) 60%, rgba(246,220,200,.6) 84%, ${BG} 100%),
      radial-gradient(ellipse 70% 40% at 50% 0%, rgba(255,246,236,.35), rgba(255,246,236,0) 70%); }`;
  document.head.appendChild(s);
  // the face layer: a mild unsharp (3x3 kernel, centre 1.8) so the splat face matches the photo plate's crispness, and a
  // touch less saturation (measured: LAM cheeks ~2-3 % redder than the plate)
  if (!document.getElementById("lamsharp")) {
    const d = document.createElement("div");
    d.innerHTML = '<svg width="0" height="0" style="position:absolute" aria-hidden="true"><filter id="lamsharp" color-interpolation-filters="sRGB">' +
      '<feConvolveMatrix order="3" preserveAlpha="true" kernelMatrix="0 -0.2 0 -0.2 1.8 -0.2 0 -0.2 0"/><feColorMatrix type="saturate" values="0.95"/></filter></svg>';
    document.body.appendChild(d.firstChild);
  }
}

export async function start({ stage, url = "/vendor/lam/neha_oac.zip?v=20261208r2",   // ?v=: the asset is cached 1 h (and by the tunnel); bump on every new asset
                              signals, onLost, timeoutMs = 90000 }) {
  css();
  const node = document.createElement("div");
  node.id = "lam"; node.className = "lamwrap";
  if (new URLSearchParams(location.search).get("lamsharp") !== "0") node.classList.add("lamsharp");
  stage.appendChild(node);
  const q = new URLSearchParams(location.search);
  const num = (k, d) => { const v = parseFloat(q.get(k)); return Number.isFinite(v) ? v : d; };
  // framing (avatar space, metres; 2026-12-08 owner: "looks up" - the camera was ~2 cm under her eyes and tilted 9 deg
  // down at the chest, so she read as chin-up, looking over the viewer). Now the camera sits exactly at her eye height
  // (skin.glb eyeball centres: y 1.692), looks LEVEL at the eyes from d, and the head is placed high in the card the
  // way the 2D face1 card frames it by an off-axis view shift (setViewOffset: no tilt, the gaze stays straight at you)
  const F = { d: num("lamd", 0.6), eye: num("lameye", 1.692), shift: num("lamsh", 0.17), body: q.get("lambody") !== "0", xs: 0, mask: "" };
  const mouthEl = document.createElement("div"); mouthEl.className = "lammouth"; node.appendChild(mouthEl);
  const bodyEl = document.createElement("img"); bodyEl.className = "lambody"; bodyEl.alt = "";
  if (F.body) { bodyEl.src = BODY.url; node.appendChild(bodyEl); bodyEl.onload = () => node.classList.add("lambodyon"); }
  // HD + speed (owner 2026-12-08 "face quality HD"): LAM renders ONLY a box around the face (the rest of the card is the
  // photo), so it can render at ~3x pixels and take an unsharp filter for less GPU work than the old full-card canvas
  const fb = document.createElement("div"); fb.className = "lamface"; node.appendChild(fb);
  const FB = { x: 0, y: 0, w: 0, h: 0 };
  const pup = document.getElementById("puppet");
  F.m2d = F.body && q.get("lammouth") !== "lam" && !!pup;
  const m2d = document.createElement("canvas"); m2d.className = "lam2dmouth";
  if (F.m2d) { m2d.width = M2D.box[2] - M2D.box[0]; m2d.height = M2D.box[3] - M2D.box[1]; node.appendChild(m2d); mouthEl.style.display = "none"; }
  const m2c = m2d.getContext("2d");
  const S = { chat: "Idle", state: "idle", emotion: null, jaw: 0, nextBlink: performance.now() + 1500, blinkAt: -1, blinks: 0,
    t0: performance.now(), glanceUntil: 0, glanceX: 0, glanceY: 0, nextGlance: performance.now() + 5000,
    m: Object.fromEntries(MOUTH.map((k) => [k, 0])), lastT: performance.now(), ampPk: 0.3, browK: 0, nod: 0, nodV: 0,
    lastV: "X", lastSpeakAt: 0, wasSpeaking: false, lastBlinkEnd: 0, blinkMs: 150, sacX: 0, sacY: 0, nextSac: 0,
    rx: {}, prevSpeaking: false, question: false, micOn: 0, micQuietAt: 0, lastMicNod: 0 };
  const W = Object.fromEntries(NAMES.map((n) => [n, 0]));
  let renderer = null, alive = true;

  function blink(now) {
    if (S.blinkAt < 0 && now >= S.nextBlink) S.blinkAt = now;
    if (S.blinkAt < 0) return 0;
    const p = (now - S.blinkAt) / S.blinkMs;    // 120-180 ms closing + opening
    if (p >= 1) {
      S.blinkAt = -1; S.lastBlinkEnd = now; S.blinkMs = 120 + Math.random() * 60;
      const dbl = Math.random() < 0.15;         // now and then a quick double blink
      S.nextBlink = now + (dbl ? 220 : 2400 + Math.random() * 3600);
      return 0;
    }
    return Math.sin(Math.PI * p);
  }

  /* the mouth layer follows the head (projected each frame); the body plate stays put (the head turns over it) */
  function proj(cam, x, y, z, W, H) {
    const m = cam.matrixWorldInverse.elements, p = cam.projectionMatrix.elements;
    const vx = m[0] * x + m[4] * y + m[8] * z + m[12], vy = m[1] * x + m[5] * y + m[9] * z + m[13], vz = m[2] * x + m[6] * y + m[10] * z + m[14];
    const X = p[0] * vx + p[4] * vy + p[8] * vz + p[12], Y = p[1] * vx + p[5] * vy + p[9] * vz + p[13], Wc = p[3] * vx + p[7] * vy + p[11] * vz + p[15];
    return [(X / Wc + 1) / 2 * W, (1 - Y / Wc) / 2 * H];
  }
  function copy2dMouth() {
    if (!F.m2d || !pup.width) return;
    const b = M2D.box, sx = pup.width / 640, sy = pup.height / 852;
    m2c.clearRect(0, 0, m2d.width, m2d.height);
    m2c.drawImage(pup, b[0] * sx, b[1] * sy, (b[2] - b[0]) * sx, (b[3] - b[1]) * sy, 0, 0, m2d.width, m2d.height);
  }
  function place(cam) {
    copy2dMouth();
    const W = node.clientWidth, H = node.clientHeight; if (!W || !H) return;
    cam.updateMatrixWorld();
    // the one-photo head has no mouth cavity (its gap shows pale inner-lip splats): a soft dark mouth with a row of
    // off-white upper teeth is drawn over the gap, sized from the same eased mouth channels the splats are driven by
    const pa = proj(cam, -MOUTH3D.x, MOUTH3D.seam, MOUTH3D.z, FB.w, FB.h), pb = proj(cam, MOUTH3D.x, MOUTH3D.seam, MOUTH3D.z, FB.w, FB.h);
    const a = [pa[0] + FB.x, pa[1] + FB.y], b = [pb[0] + FB.x, pb[1] + FB.y];
    const ch = window.__lamPose && window.__lamPose.jawOpen != null ? window.__lamPose : S.m, g = (k) => ch[k] || 0;
    const jw = g("jawOpen"), open = jw + 0.6 * 0.5 * (g("mouthLowerDownLeft") + g("mouthLowerDownRight")) + 0.3 * 0.5 * (g("mouthUpperUpLeft") + g("mouthUpperUpRight"))
      + 0.5 * g("mouthFunnel") + 0.25 * g("mouthPucker") - 0.6 * 0.5 * (g("mouthPressLeft") + g("mouthPressRight")) - 0.5 * g("mouthRollLower");
    const mw = Math.hypot(b[0] - a[0], b[1] - a[1]);
    const w = mw * Math.max(0.35, 0.84 - 0.7 * g("mouthFunnel") - 0.8 * g("mouthPucker") + 0.2 * 0.5 * (g("mouthStretchLeft") + g("mouthStretchRight")));
    const h = Math.max(0, open - 0.11) * mw * 0.64;           // C (aa): ~15 px gap on a 68 px mouth; rest (0.16): a hairline
    const cx = (a[0] + b[0]) / 2, cy = (a[1] + b[1]) / 2 + 0.36 * h + 0.5;
    mouthEl.style.width = w.toFixed(1) + "px"; mouthEl.style.height = Math.max(1, h).toFixed(1) + "px";
    mouthEl.style.transform = `translate(${(cx - w / 2).toFixed(1)}px,${(cy - h / 2).toFixed(1)}px)`;
    const sm = (e0, e1, x) => { const t = Math.max(0, Math.min(1, (x - e0) / (e1 - e0))); return t * t * (3 - 2 * t); };
    mouthEl.style.opacity = sm(1.5, 5, h).toFixed(3);
    mouthEl.style.setProperty("--t", (0.85 * sm(0.12, 0.2, jw)).toFixed(3));   // upper teeth: on open vowels only
    if (!F.body) return;
    const cvs = node.querySelector("canvas:not(.lam2dmouth)");
    if (cvs && cvs.dataset.m !== F.mask) { cvs.style.webkitMaskImage = F.mask; cvs.style.maskImage = F.mask; cvs.dataset.m = F.mask; }
  }
  /* framing: the plate covers the card (like object-fit: cover, top-aligned); the camera distance and the off-axis
     window put her eyes on the plate's eyes (at its scale), so head and body line up at every card size */
  let lastFrameKey = "";
  function framing(cam) {
    const W = node.clientWidth, H = node.clientHeight; if (!W || !H) return;
    const fov = cam ? cam.fov : 50;
    const key = W + "x" + H + ":" + fov + ":" + !!(renderer && renderer.viewer); if (key === lastFrameKey) return; lastFrameKey = key;
    const f = (H / 2) / Math.tan(fov * Math.PI / 360);
    if (F.body) {
      const k = Math.max(W / BODY.w, H / BODY.h), left = (W - BODY.w * k) / 2;
      bodyEl.style.width = (BODY.w * k).toFixed(1) + "px";
      bodyEl.style.transform = `translate(${left.toFixed(1)}px,0px)`;
      const ex = left + BODY.eyeMid[0] * k, ey = BODY.eyeMid[1] * k, ed = BODY.eyeDist * k;
      F.d = EYES.z + 2 * EYES.half * f / ed; F.shift = (H / 2 - ey) / H; F.xs = (W / 2 - ex) / W;
    }
    if (F.m2d && F.body) { const k = Math.max(W / BODY.w, H / BODY.h), left = (W - BODY.w * k) / 2, b = M2D.box;
      const x = left + (b[0] * M2D.s + M2D.ox) * k, y = (b[1] * M2D.s + M2D.oy) * k, sc = M2D.s * k;
      m2d.style.transform = `translate(${x.toFixed(2)}px,${y.toFixed(2)}px) scale(${sc.toFixed(4)})`; }
    // FACE-ONLY mask: hair, ears, neck, coat and backdrop are the 2D card's real photo; LAM draws only the face
    // (forehead to chin, cheek to cheek, inside the hairline), feathered into the photo's own face under it (the LAM
    // asset was refined to this very photo, so the two faces coincide at rest) - one head, real hair, live face
    const km = f / (F.d - EYES.z), ex2 = W / 2 - F.xs * W, ey2 = H / 2 - F.shift * H, mcy = ey2 + (EYES.y - FACEMASK.cy) * km;
    const rx = FACEMASK.rx * km, ry = FACEMASK.ry * km;
    FB.w = Math.ceil(rx * 2.3); FB.h = Math.ceil(ry * 2.3); FB.x = Math.round(ex2 - FB.w / 2); FB.y = Math.round(mcy - FB.h / 2);
    fb.style.width = FB.w + "px"; fb.style.height = FB.h + "px"; fb.style.transform = `translate(${FB.x}px,${FB.y}px)`;
    const v = renderer && renderer.viewer;
    if (v && v.renderer) v.renderer.setSize(FB.w, FB.h);
    F.mask = `radial-gradient(ellipse ${rx.toFixed(1)}px ${ry.toFixed(1)}px at ${(ex2 - FB.x).toFixed(1)}px ${(mcy - FB.y).toFixed(1)}px, #000 ${FACEMASK.solid * 100}%, transparent 100%)`;
  }
  /* whole upper body motion (owner 2026-12-08: "pura body bolte time motion krna chahiye"): the plate, the LAM face and
     the 2D mouth move TOGETHER as one picture (one transform on the wrapper) - breathing (shoulders rise / fall),
     a slow sway from the waist, a bob with the voice's loudness - so hair and coat can never shear or tear. Calm while
     listening, livelier while she speaks (amplitudes ease between the two over ~0.7 s) */
  const BM = { amp: 0, lvl: 0, last: 0 };
  function bodyMotion(now, speaking) {
    if (!F.body) return;
    const t = (now - S.t0) / 1000, dt = Math.min(0.05, (now - (BM.last || now)) / 1000); BM.last = now;
    BM.amp += ((speaking ? 1 : 0) - BM.amp) * (1 - Math.exp(-dt / 0.7));
    BM.lvl += ((speaking ? Math.min(1, S.level || 0) : 0) - BM.lvl) * (1 - Math.exp(-dt / 0.12));
    const H = node.clientHeight || 620, br = Math.sin(2 * Math.PI * t / 4.4);
    const sway = (0.55 + 0.75 * BM.amp) * Math.sin(2 * Math.PI * t / 7.3) + (0.12 + 0.22 * BM.amp) * Math.sin(2 * Math.PI * t / 3.1 + 1);
    const bob = (-0.006 * br - 0.012 * BM.lvl * BM.amp - 0.003 * BM.amp * Math.sin(2 * Math.PI * t / 1.7)) * H;
    const sy = 1 + 0.006 * br + 0.006 * BM.amp * BM.lvl;
    node.style.transform = `translate(0px,${bob.toFixed(2)}px) rotate(${sway.toFixed(3)}deg) scale(1.05,${(1.05 * sy).toFixed(4)})`;
  }
  function camera(now, speaking) {
    bodyMotion(now, speaking);
    const v = renderer && renderer.viewer; if (!v || !v.camera) return;
    const t = (now - S.t0) / 1000;
    // small, slow head motion (seen as a turn of the head: the backdrop is flat); a bit livelier while she speaks;
    // |yaw| <= ~7 deg, far inside the +-15-20 deg where the one-photo model still holds up
    const live = (speaking ? 1.3 : 1) * 0.35;   // the hair is the still photo: the face may only turn a hair's breadth   // idle sway about +-2 deg, a little livelier while she speaks
    const P = S.pose || { yaw: 0, pitch: 0, roll: 0 };
    let yaw = (1.4 * Math.sin(t * 0.31) + 0.7 * Math.sin(t * 0.73 + 1.3)) * live + P.yaw;
    let pitch = 0.6 * Math.sin(t * 0.43 + 0.5) + S.nod + P.pitch;   // + small nods on stressed syllables (mouth()), reactions
    const roll = (0.2 * Math.sin(t * 0.23 + 2) + P.roll) * Math.PI / 180;
    yaw = Math.max(-12, Math.min(12, yaw));
    if (typeof window.__lamYaw === "number") { yaw = window.__lamYaw; pitch = 0; }   // dev / evidence only (bench)
    yaw *= Math.PI / 180; pitch = Math.max(-9, Math.min(9, pitch)) * Math.PI / 180;
    framing(v.camera);
    const by = F.eye + 0.0015 * Math.sin(t * 2 * Math.PI / 4.2);   // + breathing
    // orbit around her eyes: at pitch 0 the camera is level with them (a nod = the camera passing over / under)
    v.camera.position.set(F.d * Math.sin(yaw) * Math.cos(pitch), by + F.d * Math.sin(pitch), F.d * Math.cos(yaw) * Math.cos(pitch));
    if (v.controls) v.controls.target.set(0, by, 0);
    v.camera.up.set(Math.sin(roll), Math.cos(roll), 0);   // a head tilt is the camera rolled the other way
    v.camera.lookAt(0, by, 0);
    const cv = renderer.viewer.renderer && renderer.viewer.renderer.domElement, cw = (cv && cv.width) || 0, ch = (cv && cv.height) || 0;
    const W = node.clientWidth, H = node.clientHeight;
    if (cw && ch && FB.w && W && v.camera.setViewOffset) {
      // the canvas is the face box: a window into the full card-sized view (whose window slides so the eyes land on the
      // plate's eyes)
      const r = cw / FB.w, fw = Math.round(W * r), fh = Math.round(H * r), ox = Math.round((F.xs * W + FB.x) * r), oy = Math.round((F.shift * H + FB.y) * r);
      const vw = v.camera.view;
      if (Math.abs(v.camera.aspect - W / H) > 1e-6 || !vw || vw.fullWidth !== fw || vw.fullHeight !== fh || vw.offsetX !== ox || vw.offsetY !== oy || vw.width !== cw || vw.height !== ch) {
        v.camera.aspect = W / H; v.camera.setViewOffset(fw, fh, ox, oy, cw, ch);
      }
    }
    place(v.camera);
  }

  /* the mouth: viseme targets from the cue under the clip clock, co-articulated (each channel eases toward its target:
     ~50 ms attack, ~80 ms release; p/b/m closures attack in ~30 ms so the lips really meet; the next cue's shape is
     blended in over the last 60 ms of a cue). The jaw scales with the syllable's loudness (amplitude is only a gain);
     no cue (non-Edge voice, cue not ready): a small amplitude-only jaw as a fallback. Returns the jaw (0..JAW_MAX). */
  function mouth(now, s) {
    const dt = Math.min(0.05, Math.max(0.001, (now - S.lastT) / 1000)); S.lastT = now;
    const c = s.cue && now - (s.cue.at || 0) < 150 ? s.cue : null;
    const tgt = { ...VIS.X };   // not speaking: the relaxed, slightly parted rest
    let v = "X";
    if (s.speaking && c) {
      v = c.v || "X";
      const amp = Math.max(0, c.amp || 0);
      S.ampPk = Math.max(amp, S.ampPk * Math.exp(-dt / 2.5));                     // the sentence's loud level, slow decay
      const loud = Math.min(1.0, 0.62 + 0.38 * (amp / Math.max(0.05, S.ampPk)));    // quiet syllables part, loud ones open
      const base = VIS[v] || VIS.X;
      for (const k of MOUTH) tgt[k] = 0;
      for (const k in base) tgt[k] = base[k] * (v !== "X" && (k === "jawOpen" || k.startsWith("mouthLowerDown")) ? loud : 1);
      const left = (c.e || 0) - (c.tc || 0);
      if (v !== "A" && c.next && c.next !== v && left < 0.06 && left > 0) {        // anticipate the next shape
        const k2 = 0.35 * (1 - left / 0.06), nb = VIS[c.next] || VIS.X;
        for (const k of MOUTH) tgt[k] = (tgt[k] || 0) * (1 - k2) + (nb[k] || 0) * k2;
      }
      // stressed syllable onset: a small brow lift and nod
      if (v !== S.lastV && "CDEH".includes(v) && amp > 0.8 * S.ampPk) { S.browK = 1; S.nodV += 1.6; }
    } else if (s.speaking) {
      const lv = Math.max(0, Math.min(1, s.level != null ? s.level : s.jaw || 0));
      tgt.jawOpen = 0.06 + 0.16 * lv; tgt.mouthLowerDownLeft = tgt.mouthLowerDownRight = 0.16 + 0.18 * lv;
    }
    S.lastV = v;
    for (const k of MOUTH) {
      const t = Math.min(k === "jawOpen" ? JAW_MAX : 0.6, (tgt[k] || 0) * (F.m2d ? 0.3 : 1))   /* the 2D mouth leads: LAM's jaw only follows a little */, cur = S.m[k];
      const tau = v === "A" && (k.startsWith("mouthPress") || k === "jawOpen" || k.startsWith("mouthLowerDown")) ? 0.03 : t > cur ? 0.05 : 0.08;
      S.m[k] = cur + (t - cur) * (1 - Math.exp(-dt / tau));
    }
    S.browK *= Math.exp(-dt / 0.35);
    // nod: a damped spring kicked on stress (degrees, at most ~1.5)
    S.nodV += (-S.nod * 60 - S.nodV * 9) * dt; S.nod = Math.max(-1.5, Math.min(1.5, S.nod + S.nodV * dt * 6));
    // phrase ends (speech -> 300 ms quiet): a blink, if none in the last 1.2 s
    const speakingNow = s.speaking && v !== "X";
    if (speakingNow) S.lastSpeakAt = now;
    if (!speakingNow && S.wasSpeaking && now - S.lastSpeakAt > 300 && S.blinkAt < 0 && now - S.lastBlinkEnd > 1200) {
      S.nextBlink = Math.min(S.nextBlink, now + 60); S.wasSpeaking = false;
    }
    if (speakingNow) S.wasSpeaking = true;
    S.jaw = S.m.jawOpen;
    return S.m.jawOpen;
  }

  /* reaction layer: eases every reaction toward its target, returns the additive blendshape deltas + head offsets */
  function reactions(now, s, dt) {
    const out = { bs: {}, yaw: 0, pitch: 0, roll: 0 };
    for (const [name, r] of Object.entries(S.rx)) {
      const d = RXD[name];
      if (r.end && now >= r.end) r.target = 0;
      const tgt = d.hold && s.speaking ? 0 : r.target;   // listening / thinking pose yields while she speaks
      r.w += (tgt - r.w) * (1 - Math.exp(-dt / (tgt > r.w ? 0.15 : 0.3)));   // in ~150 ms, out ~300 ms
      if (d.nod) {   // a pitch pulse: down and back over ms
        const p = (now - r.t0) / d.ms;
        out.pitch += p >= 0 && p < 1 ? r.i * d.nod * Math.sin(Math.PI * p) : 0;
        if (p >= 1) delete S.rx[name];
        continue;
      }
      if (r.target === 0 && r.w < 0.005) { delete S.rx[name]; continue; }
      for (const k in d.bs || {}) {
        let v = d.bs[k] * r.w;
        if (s.speaking && k.startsWith("mouth")) v *= k.startsWith("mouthPress") ? 0 : 0.25;   // the lip-sync wins
        out.bs[k] = (out.bs[k] || 0) + v;
      }
      out.yaw += (d.yaw || 0) * r.w; out.pitch += (d.pitch || 0) * r.w; out.roll += (d.roll || 0) * r.w;
    }
    return out;
  }
  function setReaction(name, intensity = 1, durationMs) {
    const d = RXD[name], now = performance.now();
    if (name === "blink") { if (S.blinkAt < 0) S.nextBlink = now; return; }
    if (name === "greeting") { setReaction("smile", 0.9 * intensity, durationMs || 1800); setReaction("nod", 0.7 * intensity); return; }
    if (!d) return;
    const i = Math.max(0, Math.min(1, intensity));
    const prev = S.rx[name];
    S.rx[name] = { i, target: i, w: prev ? prev.w : 0, t0: now, end: d.hold && !durationMs ? 0 : now + (durationMs || d.ms) };
  }
  function clearReaction(name) { const r = S.rx[name]; if (r) { r.target = 0; r.end = 0; if (RXD[name].nod) delete S.rx[name]; } }
  /* barge-in / a new turn: the talking reactions ease out (no snap), the bot state's own hold stays */
  function resetReactions() { for (const n of RX_TRANSIENT) clearReaction(n); S.browK = 0; S.nodV = 0; S.question = false; S.resetAt = performance.now(); }

  function frame() {
    const now = performance.now();
    if (!alive) return W;
    const s = (signals && signals()) || {}; S.level = s.level || 0;
    const j = mouth(now, s);
    // the renderer's chat state: Responding while a clip is heard, else what the card's last react() said
    S.chat = s.speaking ? "Responding" : (S.state === "talking" ? "Idle" : (CHAT[S.state] || "Idle"));
    const dt = Math.min(0.05, Math.max(0.001, (now - (S.lastF || now)) / 1000)); S.lastF = now;
    // the bot's sentence ended with "?": brows up as she finishes it
    if (S.prevSpeaking && !s.speaking && S.question && !(now - (S.resetAt || 0) < 600)) setReaction("brows", 0.9);
    if (s.speaking) S.question = !!s.question;
    S.prevSpeaking = !!s.speaking;
    // listening: a small nod in the customer's pauses (mic: speech >= 0.6 s, then 0.35 s quiet; at most every 2.5 s)
    if (S.state === "listening" && s.mic != null) {
      if (s.mic > 0.5) { S.micOn = S.micOn || now; S.micQuietAt = 0; }
      else if (S.micOn) {
        S.micQuietAt = S.micQuietAt || now;
        if (now - S.micQuietAt > 350) {
          if (S.micQuietAt - S.micOn > 600 && now - S.lastMicNod > 2500) { setReaction("nod", 0.45); S.lastMicNod = now; }
          S.micOn = 0; S.micQuietAt = 0;
        }
      }
    }
    const RX = reactions(now, s, dt); S.pose = RX;
    const b = blink(now); S.b = b;
    // saccades: tiny eye jumps every 0.6-1.8 s (people never hold their eyes dead still)
    if (now >= S.nextSac) { S.sacX = (Math.random() - 0.5) * 0.1; S.sacY = (Math.random() - 0.5) * 0.06; S.nextSac = now + 600 + Math.random() * 1200; }
    // glances: while listening she keeps eye contact; otherwise now and then a short look aside
    if (now >= S.nextGlance && S.state !== "listening") {
      S.glanceUntil = now + 500 + Math.random() * 700;
      S.glanceX = (Math.random() < 0.5 ? -1 : 1) * (0.15 + Math.random() * 0.2); S.glanceY = Math.random() * 0.12;
      S.nextGlance = now + 4000 + Math.random() * 5000;
    }
    const gl = now < S.glanceUntil && S.state !== "listening";
    const gx = (gl ? S.glanceX : 0) + S.sacX, gy = (gl ? S.glanceY : 0) + S.sacY;   // thinking: its gaze is in RXD.thinking
    const smile = (S.state === "talking" && WARM.smile[S.emotion]) || (S.state === "listening" ? 0.1 : 0.06);
    const brow = (S.state === "talking" && WARM.brow[S.emotion]) || (S.state === "listening" ? 0.08 : 0);
    for (const k of RX_KEYS) W[k] = 0;
    for (const k of MOUTH) W[k] = S.m[k];
    W.mouthSmileLeft = W.mouthSmileRight = Math.min(0.35, S.m.mouthSmileLeft + smile * (1 - j * 2));
    W.browInnerUp = Math.min(0.4, brow + 0.12 * S.browK);
    W.browOuterUpLeft = W.browOuterUpRight = 0.1 * S.browK;
    W.eyeBlinkLeft = W.eyeBlinkRight = b;
    W.eyeLookOutLeft = Math.max(0, -gx); W.eyeLookInRight = Math.max(0, -gx);   // looking to her right
    W.eyeLookInLeft = Math.max(0, gx); W.eyeLookOutRight = Math.max(0, gx);
    W.eyeLookUpLeft = W.eyeLookUpRight = Math.max(0, gy); W.eyeLookDownLeft = W.eyeLookDownRight = Math.max(0, -gy);
    for (const k in RX.bs) W[k] = (W[k] || 0) + RX.bs[k];
    for (const k in W) W[k] = Math.max(0, Math.min(CAP(k), W[k]));   // clamp everything
    camera(now, !!s.speaking);
    if (window.__lamPose) Object.assign(W, window.__lamPose);   // bench/lam_visemes.mjs: a fixed pose for checks
    return W;
  }

  try {
    const T0 = performance.now(), tm = (window.__lamT = {}), mark = (k) => { tm[k] = Math.round(performance.now() - T0); };
    const GS = await import(BUNDLE); mark("bundle");
    framing(null);   // the face box before the renderer sizes its canvas to it
    renderer = await GS.GaussianSplatRenderer.getInstance(fb, url, {
      getChatState: () => S.chat, getExpressionData: frame, backgroundColor: "0x" + BG.slice(1),
      loadProgress: (p) => { if (p >= 1) S.loaded = true; } });
    if (!renderer || !renderer.viewer) throw new Error("LAM renderer did not start");
    mark("instance");
    window.__lamR = renderer;   // for bench/lam_*.mjs (headless checks)
    const v = renderer.viewer;
    // no "reveal" animation: the viewer grows the splats in from the centre at a per-FRAME rate, which on a busy page
    // (greeting audio, lip-sync) showed a half-transparent ghost for seconds. Instant: the whole head at once.
    v.sceneRevealMode = 2;   // SceneRevealMode.Instant
    // sharpness: render above the screen's own pixel ratio (the viewer takes window.devicePixelRatio at construction)
    const pr = num("lampr", pixelRatio());
    v.devicePixelRatio = pr;
    if (v.splatMesh) v.splatMesh.devicePixelRatio = pr;
    if (v.renderer) { v.renderer.setPixelRatio(pr); v.renderer.setSize(FB.w || node.clientWidth, FB.h || node.clientHeight); }
    // the card is not a 3D viewer: no orbiting by mouse / arrow keys (the visitor types in the card)
    for (const c of [v.controls, v.perspectiveControls, v.orthographicControls]) {
      if (!c) continue;
      c.enabled = false; c.enableDamping = false;
      try { c.stopListenToKeyEvents && c.stopListenToKeyEvents(); } catch (e) {}
    }
    const veil = document.createElement("div"); veil.className = "lamveil"; node.appendChild(veil);
    // ready once the splat scene is in AND its first depth sort is done (addSplatScene finishes after getInstance
    // returns; until splatRenderReady the viewer draws nothing, and the 2D face stays up meanwhile)
    const t0 = performance.now();
    while (!(S.loaded && v.splatRenderReady && v.splatMesh && v.splatMesh.getSplatCount() > 0)) {
      if (performance.now() - t0 > timeoutMs) throw new Error("LAM splats did not load");
      await new Promise((r) => setTimeout(r, 100));
    }
    mark("splats");
    v.forceRenderNextFrame && v.forceRenderNextFrame();
    for (let n = 0; n < 2; n++) await new Promise((r) => requestAnimationFrame(r));   // two drawn frames before the fade-in
    mark("shown");
    setTimeout(() => alive && setReaction("greeting"), 300);   // session start: a smile and a small nod as she appears
  } catch (e) {
    alive = false;
    try { renderer && renderer.dispose(); } catch (_) {}
    node.remove();
    throw e;
  }
  const lost = (e) => { e.preventDefault(); onLost && onLost(); };
  const cvs = node.querySelector("canvas:not(.lam2dmouth)");
  cvs && cvs.addEventListener("webglcontextlost", lost);
  return {
    renderer,
    get state() { return { chat: S.chat, state: S.state, jaw: S.jaw, blink: S.b, rx: Object.fromEntries(Object.entries(S.rx).map(([k, r]) => [k, +r.w.toFixed(2)])) }; },
    setReaction, clearReaction, resetReactions,
    /* the card's react(): a sentence starts ("talking") or the turn changes state */
    react(state, gesture, emotion) {
      const prev = S.state;
      S.state = state || "idle";
      if (state === "talking") {
        S.emotion = emotion || null;
        clearReaction("thinking"); clearReaction("listening");
        const sm = WARM.smile[emotion];
        if (sm) setReaction("smile", Math.min(1, sm * 4), 2000);       // positive emotion / good news
      } else if (state === "greeting") setReaction("greeting");
      else if (state === "listening" || state === "backchannel") {
        if (S.prevSpeaking || prev === "thinking") resetReactions();   // barge-in (she is cut while audible): talking reactions ease out
        clearReaction("thinking"); setReaction("listening", 1);
        S.glanceUntil = 0;
        if (state === "backchannel") setReaction("nod", 0.4);
      } else if (state === "thinking") { clearReaction("listening"); setReaction("thinking", 1); }
      else if (state === "idle") { clearReaction("thinking"); clearReaction("listening"); }
    },
    dispose() {
      alive = false;
      cvs && cvs.removeEventListener("webglcontextlost", lost);
      try { renderer && renderer.dispose(); } catch (e) {}
      renderer = null; node.remove();
    },
  };
}
