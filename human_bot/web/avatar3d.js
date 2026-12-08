/* 3D stage for the Neha card (embed.html): the 2D puppet canvas (photo + v2 lip-sync mouth + blinks + expression
   morphs) is the live texture of a finely tessellated, depth-displaced mesh, so a head turn shows real parallax
   (nose against cheeks, face against hair, head against the backdrop) and the lighting shifts with the turn.

     assets   /avatar_3d/mesh.json + mesh.bin (depth + head-rotation weight grid), normal.png, matte.png, bg.png
              (tran_moment/avatar_3d/build_depth.py: Depth Anything V2 Small + landmark calibration, offline)
     rest     every vertex is pre-compensated for the camera's perspective, so the rest pose reproduces the photo
              pixel for pixel; only motion reveals depth
     set      (round 3, 2026-11-28, "AI sales-assistant video call" look) a softly blurred, warm office behind her,
              painted procedurally at start-up (no photo, no third-party asset): wall, window light, shelf / plant
              shapes and bokeh, two layers with their own slow parallax against the head; the hair edge gets a
              little of that light (light wrap) so the cut-out sits in the room instead of on it
     framing  medium close-up, mid-chest up, eyes ~30 % from the top, filling the stage (portrait card, phone, 3:2
              landscape). The photo's body ends at its left / right edges and its crown at row 0: an extension
              (painted from the photo's own edge columns + matte at start-up) continues the shoulders / arms
              sideways and the crown upward, so a wide frame or a nod never shows a cut edge
     motion   head yaw / pitch / roll about a pivot at the top of the neck (critically damped springs): the card's own
              phrase-timed pose (POSE) + speech nods on stressed syllables + breathing + a slow random walk + gesture
              accents + (round 3) a glance aside with a small head turn while she thinks, brows up on questions /
              emphasis, acknowledging nods (sometimes double) while she listens, the odd turn-and-return while she
              talks. The torso follows ~12 %, the neck blends. Eyes stay on the camera (counter-rotation) with
              saccades. Clamped to what one photo's depth supports (yaw 9, pitch 5, roll 2.6 deg).
     light    relative: shading(rotated normal) / shading(rest normal), so at rest the photo is untouched and a turn
              brightens / darkens the planes of the face a little (never re-lit, never plastic)
     frame    driven by the card's own rAF (puppetDraw calls frame()): the texture is uploaded in the same frame the
              2D canvas was drawn, so the lips are never a frame late; nothing runs while the tab is hidden.
   MIT three.js r160, vendored (human_bot/web/vendor). */
import * as THREE from "./vendor/three.module.min.js";

const DEG = Math.PI / 180;
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const softClamp = (v, lim) => lim * Math.tanh(v / lim);
const sstep = (a, b, x) => { const t = clamp((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); };

/* critically damped spring (no overshoot), frame-rate independent via sub-steps */
class Spring {
  constructor(hz) { this.w = 2 * Math.PI * hz; this.x = 0; this.v = 0; this.t = 0; }
  step(dt) {
    const n = Math.max(1, Math.ceil(dt / 0.008)), h = dt / n, w = this.w;
    for (let i = 0; i < n; i++) { this.v += (w * w * (this.t - this.x) - 2 * w * this.v) * h; this.x += this.v * h; }
    return this.x;
  }
}
/* Ornstein-Uhlenbeck random walk: aperiodic, mean-reverting drift */
class Walk {
  constructor(sigma, tau) { this.s = sigma; this.tau = tau; this.x = 0; }
  step(dt) {
    const g = Math.sqrt(-2 * Math.log(Math.random() + 1e-9)) * Math.cos(2 * Math.PI * Math.random());
    this.x += (-this.x / this.tau) * dt + this.s * Math.sqrt(2 * dt / this.tau) * g;
    return this.x;
  }
}

const EXT_X = 200, EXT_T = 16;   // body extension: px added left + right of the photo, rows added above it (crown)

/* the room behind her, shared by the backdrop pass and the face's light wrap: screen uv -> room colour */
const ROOM = /* glsl */`
  uniform sampler2D uFar;
  uniform sampler2D uNear;
  uniform vec4 uRoomFit;        // cover fit of the room into the stage: scale.xy, offset.xy (uv units)
  uniform vec4 uRoomOff;        // parallax: far.xy, near.xy (uv units)
  uniform vec2 uRes;            // drawing buffer px
  vec3 room(vec2 s) {
    vec2 u = s * uRoomFit.xy + uRoomFit.zw;
    vec3 far = texture2D(uFar, u + uRoomOff.xy).rgb;
    vec4 near = texture2D(uNear, u + uRoomOff.zw);
    return mix(far, near.rgb, near.a);
  }`;

const VS = /* glsl */`
  uniform vec2 uImg;
  uniform vec4 uDom;            // mesh domain in image px: x0, y0, width, height (the photo + its extension)
  uniform vec3 uCam;            // camera rest position (world): perspective pre-compensation
  uniform vec3 uPivot;          // neck pivot (world)
  uniform mat3 uRot;            // head rotation
  uniform vec3 uBodyPivot;
  uniform mat3 uBodyRot;        // whole-body sway
  uniform float uBreath;        // chest rise (px)
  uniform float uBrow;          // brow lift (px)
  uniform vec4 uBrows;          // brow points l.xy, r.xy (image px)
  uniform float uChinY;
  uniform float uJaw;           // jaw opening 0..1 (the 2D lips' aperture)
  uniform float uRound;         // lip rounding 0..1 (O / U)
  uniform vec3 uHeadOff;        // head translation (px, world): the vertical part of nods, a slow bob
  uniform vec4 uJawBox;         // mouth centre x, mouth line y, chin y, half width
  attribute float aZ;
  attribute float aW;
  varying vec2 vPx;
  varying float vW;
  void main() {
    vec2 px = uDom.xy + vec2(uv.x, 1.0 - uv.y) * uDom.zw;
    vPx = px;
    // brow lift: a soft patch over each brow (never reaches the eyelids)
    vec2 dl = (px - uBrows.xy) / vec2(40.0, 16.0), dr = (px - uBrows.zw) / vec2(40.0, 16.0);
    px.y -= uBrow * (exp(-dot(dl, dl)) + exp(-dot(dr, dr)));
    // jaw: the chin and the lower cheeks drop a little with the mouth, fading out toward the ears and the neck. The
    // lips themselves are the pack's: round 3 keeps this to the chin + the middle of the lower lip (the old 2 px drop
    // reached the corners and opened a second, 3D slit there: "lips left-right not good", 2026-11-28), and the O / U
    // corner pull is the pack's alone (both together pinched the corners)
    float dx = px.x - uJawBox.x, mw = uJawBox.w;
    vec2 dj = vec2(dx / (mw * 2.0), (px.y - uJawBox.z) / ((uJawBox.z - uJawBox.y) * 1.5));
    float below = smoothstep(uJawBox.y - 2.0, uJawBox.y + 9.0, px.y);
    float lipX = 1.0 - smoothstep(mw * 0.35, mw * 0.8, abs(dx));
    float chinM = exp(-dot(dj, dj));
    float fall = 1.0 - smoothstep(uJawBox.z + 10.0, uJawBox.z + 60.0, px.y);
    px.y += uJaw * below * fall * max(0.8 * lipX, 7.0 * chinM);   // image y is down: the lower face drops
    // the upper lip's middle lifts a touch with the opening (the pack lifts it too; this is the skin above it)
    float above = smoothstep(uJawBox.y + 1.0, uJawBox.y - 5.0, px.y) * (1.0 - smoothstep(uJawBox.y - 28.0, uJawBox.y - 10.0, px.y));
    px.y -= uJaw * 0.8 * above * lipX;
    // breathing: the chest and shoulders rise a little, the head rides on it
    float chest = smoothstep(uChinY - 40.0, uChinY + 160.0, px.y);
    px.y -= uBreath * (1.0 - 0.35 * chest);
    vec3 P = vec3(px.x - 0.5 * uImg.x, 0.5 * uImg.y - px.y, aZ);
    P.xy = uCam.xy + (P.xy - uCam.xy) * ((uCam.z - aZ) / uCam.z);
    P = mix(P, uPivot + uRot * (P - uPivot) + uHeadOff, aW);
    P = uBodyPivot + uBodyRot * (P - uBodyPivot);
    vW = aW;
    gl_Position = projectionMatrix * viewMatrix * vec4(P, 1.0);
  }`;

const FS = /* glsl */`
  uniform sampler2D uTex;
  uniform sampler2D uMatte;
  uniform sampler2D uBg;
  uniform sampler2D uNormal;
  uniform sampler2D uExt;
  uniform vec2 uImg;
  uniform vec4 uXf;             // source uv transform (scale.xy, offset.xy): the talk video's cover fit
  uniform mat3 uRot;
  uniform vec3 uL;
  uniform float uLightK;
  uniform float uWrap;          // light wrap: room light on the hair edge
  uniform vec4 uEyeL;           // centre.xy, radius.xy (image px)
  uniform vec4 uEyeR;
  uniform vec2 uGaze;           // iris shift in image px (x right, y down)
  varying vec2 vPx;
  varying float vW;
  ${ROOM}
  float eyeMask(vec2 px, vec4 e) { return 1.0 - smoothstep(0.45, 1.0, length((px - e.xy) / e.zw)); }
  void main() {
    vec2 px = vPx;
    vec2 vUv = vec2(px.x / uImg.x, 1.0 - px.y / uImg.y);
    vec3 fg; float a;
    if (px.x < 0.0 || px.x > uImg.x || px.y < 0.0) {
      // the extension (shoulders / arms beyond the photo's edges, the crown above row 0): straight colour + alpha
      vec4 e = texture2D(uExt, vec2((px.x + ${EXT_X.toFixed(1)}) / (uImg.x + ${(2 * EXT_X).toFixed(1)}), 1.0 - (px.y + ${EXT_T.toFixed(1)}) / (uImg.y + ${EXT_T.toFixed(1)})));
      a = e.a; fg = e.rgb * a;
    } else {
      float e = eyeMask(px, uEyeL) + eyeMask(px, uEyeR);
      vec2 suv = vUv + vec2(-uGaze.x / uImg.x, uGaze.y / uImg.y) * e;
      vec3 col = texture2D(uTex, suv * uXf.xy + uXf.zw).rgb;
      a = texture2D(uMatte, vUv).r;
      vec3 bg = texture2D(uBg, vUv).rgb;
      vec3 n0 = texture2D(uNormal, vUv).rgb * 2.0 - 1.0;
      vec3 n1 = normalize(mix(n0, uRot * n0, vW));
      float l0 = 0.6 + 0.4 * max(dot(n0, uL), 0.0), l1 = 0.6 + 0.4 * max(dot(n1, uL), 0.0);
      float f = mix(1.0, clamp(l1 / l0, 0.9, 1.1), uLightK * a);
      // the photo's edge pixels already hold (1 - a) of its dark studio backdrop: take it out (premultiplied over
      // the room)
      fg = max(col - (1.0 - a) * bg, 0.0) * f;
    }
    // light wrap: the room's light bleeds a little into the semi-transparent edge (hair strands, shoulder line),
    // so a dark fringe never outlines her against the bright wall
    float w = uWrap * a * (1.0 - a) * 4.0;
    fg += w * room(gl_FragCoord.xy / uRes) * 0.5;
    gl_FragColor = vec4(fg, a);
  }`;

const BG_VS = /* glsl */`
  void main() { gl_Position = vec4(position.xy * 2.0, 0.9999, 1.0); }`;
const BG_FS = /* glsl */`
  ${ROOM}
  void main() {
    vec2 s = gl_FragCoord.xy / uRes;
    vec3 c = room(s);
    // dither: the room is all soft gradients (8-bit steps would band on a big screen)
    float n = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453);
    gl_FragColor = vec4(c + (n - 0.5) / 255.0, 1.0);
  }`;

/* ---------- the room: painted once (canvas 2D), 3:2 so a landscape stage sees all of it and a portrait one its
   middle. Warm wall, a window's daylight on the right, a shelf + plant shape on the left, a pendant lamp, bokeh. */
function paintRoom(seed) {
  let s = seed >>> 0;
  const rnd = () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; };
  const RW = 960, RH = 640;
  const mk = () => { const c = document.createElement("canvas"); c.width = RW; c.height = RH; return c; };
  const far = mk(), near = mk();
  const f = far.getContext("2d");
  const blurOk = "filter" in f;
  const blob = (g, x, y, r, col, a) => {
    const gr = g.createRadialGradient(x, y, 0, x, y, r);
    gr.addColorStop(0, `rgba(${col},${a})`); gr.addColorStop(0.55, `rgba(${col},${a * 0.55})`); gr.addColorStop(1, `rgba(${col},0)`);
    g.fillStyle = gr; g.fillRect(x - r, y - r, 2 * r, 2 * r);
  };
  // wall: warm greige, lighter toward the window side and the top
  let gr = f.createLinearGradient(0, 0, RW, RH);
  gr.addColorStop(0, "#8f7a69"); gr.addColorStop(0.45, "#a48c78"); gr.addColorStop(1, "#7d6858");
  f.fillStyle = gr; f.fillRect(0, 0, RW, RH);
  if (blurOk) f.filter = "blur(18px)";
  // window (right): bright, slightly cool daylight, mullions; most of it off a portrait crop, its glow reaches in
  f.fillStyle = "#efe3d1"; f.fillRect(RW * 0.70, RH * 0.04, RW * 0.34, RH * 0.66);
  f.fillStyle = "rgba(120,100,86,0.55)";
  for (const x of [0.79, 0.90]) f.fillRect(RW * x, RH * 0.0, RW * 0.012, RH * 0.72);
  f.fillRect(RW * 0.70, RH * 0.36, RW * 0.34, RH * 0.012);
  // a soft curtain edge
  f.fillStyle = "rgba(196,170,146,0.85)"; f.fillRect(RW * 0.655, 0, RW * 0.05, RH * 0.8);
  // shelf / cabinet (left): dark wood bands, books as a few muted blocks
  f.fillStyle = "#5c4637"; f.fillRect(-20, RH * 0.30, RW * 0.30, RH * 0.75);
  f.fillStyle = "#4a382c";
  for (const y of [0.40, 0.58, 0.76]) f.fillRect(-20, RH * y, RW * 0.30, RH * 0.022);
  const books = ["#7b5a45", "#93715a", "#6a4c3c", "#a08068", "#5f4a3f", "#86664f"];
  for (let i = 0; i < 9; i++) { f.fillStyle = books[i % books.length]; f.fillRect(RW * (0.02 + i * 0.028), RH * (0.31 + (i % 3) * 0.003), RW * 0.022, RH * 0.085); }
  // plant (left of centre): a dark green mass
  for (let i = 0; i < 14; i++) blob(f, RW * (0.24 + 0.07 * (rnd() - 0.5)), RH * (0.42 + 0.22 * rnd()), RH * (0.05 + 0.05 * rnd()), "70,84,58", 0.75);
  // desk line / lower room: a little darker (mostly behind her shoulders)
  gr = f.createLinearGradient(0, RH * 0.62, 0, RH);
  gr.addColorStop(0, "rgba(70,54,44,0)"); gr.addColorStop(1, "rgba(60,46,38,0.85)");
  f.fillStyle = gr; f.fillRect(0, RH * 0.62, RW, RH * 0.38);
  if (blurOk) f.filter = "blur(26px)";
  // light: window glow spilling onto the wall, a warm pendant lamp top-left, a little fill behind her head
  blob(f, RW * 0.80, RH * 0.30, RH * 0.55, "255,240,220", 0.45);
  blob(f, RW * 0.30, RH * 0.06, RH * 0.30, "255,214,160", 0.55);
  blob(f, RW * 0.50, RH * 0.28, RH * 0.42, "214,190,166", 0.35);
  // depth of field: the far layer is the most blurred; a final pass flattens what is left of the edges
  if (blurOk) { f.filter = "blur(10px)"; f.drawImage(far, 0, 0); f.filter = "none"; }
  // vignette (subtle, keeps the eye on her)
  gr = f.createRadialGradient(RW * 0.5, RH * 0.42, RH * 0.25, RW * 0.5, RH * 0.5, RW * 0.62);
  gr.addColorStop(0, "rgba(30,20,14,0)"); gr.addColorStop(1, "rgba(30,20,14,0.42)");
  f.fillStyle = gr; f.fillRect(0, 0, RW, RH);
  // near layer: out-of-focus highlights (bokeh) - lamp and window speculars, a couple of brand-red accents, faint
  const n = near.getContext("2d");
  if (blurOk) n.filter = "blur(2.5px)";
  const disc = (x, y, r, col, a) => {
    const g2 = n.createRadialGradient(x, y, r * 0.15, x, y, r);
    g2.addColorStop(0, `rgba(${col},${a * 0.75})`); g2.addColorStop(0.82, `rgba(${col},${a})`); g2.addColorStop(1, `rgba(${col},0)`);
    n.fillStyle = g2; n.beginPath(); n.arc(x, y, r, 0, 6.2832); n.fill();
  };
  const spots = [[0.72, 0.12], [0.84, 0.20], [0.93, 0.08], [0.76, 0.52], [0.88, 0.46], [0.36, 0.10], [0.22, 0.16], [0.12, 0.08],
                 [0.60, 0.07], [0.66, 0.60], [0.08, 0.30], [0.95, 0.62], [0.42, 0.04], [0.54, 0.16]];
  for (const [x, y] of spots) {
    const warm = rnd() < 0.7;
    disc(RW * (x + 0.02 * (rnd() - 0.5)), RH * (y + 0.02 * (rnd() - 0.5)), 10 + 22 * rnd(), warm ? "255,214,160" : "255,246,232", 0.10 + 0.14 * rnd());
  }
  disc(RW * 0.15, RH * 0.55, 16, "214,58,64", 0.10); disc(RW * 0.86, RH * 0.70, 12, "214,58,64", 0.08);
  return { far, near, aspect: RW / RH };
}

/* ---------- the extension: shoulders / arms beyond the photo's left / right edge and the crown above row 0, painted
   from the photo's own edge columns + its matte (start-up, once). Straight (non-premultiplied) RGBA, laid out as the
   photo padded by EXT_X left / right and EXT_T on top. */
function paintExtension(srcCanvas, matteImg, W, H) {
  const EW = W + 2 * EXT_X, EH = H + EXT_T;
  const rd = (im) => { const c = document.createElement("canvas"); c.width = W; c.height = H; const g = c.getContext("2d", { willReadFrequently: true }); g.drawImage(im, 0, 0, W, H); return g.getImageData(0, 0, W, H).data; };
  const src = rd(srcCanvas), mat = rd(matteImg);
  const A = (x, y) => mat[(y * W + x) * 4] / 255;
  const out = new ImageData(EW, EH);
  const o = out.data;
  const put = (x, y, r, g, b, a) => { const i = (y * EW + x) * 4; o[i] = r; o[i + 1] = g; o[i + 2] = b; o[i + 3] = a; };
  // the photo itself (so the texture filters smoothly across the boundary)
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) { const i = (y * W + x) * 4; put(x + EXT_X, y + EXT_T, src[i], src[i + 1], src[i + 2], mat[i]); }
  // sides
  for (const side of [-1, 1]) {
    const xe = side < 0 ? 0 : W - 1, inw = side < 0 ? 1 : -1;
    const topAt = (x) => { for (let y = 0; y < H; y++) if (A(x, y) > 0.5) return y; return H; };
    const yE = topAt(xe);
    if (yE >= H - 4) continue;   // nothing of her reaches this edge
    const yIn = topAt(xe + inw * 40);
    const slope = clamp((yE - yIn) / 40, 0, 2.5);   // px down per px outward (the shoulder line falling to the arm)
    // per-row colour of the edge columns (median-ish: mean of 4 columns)
    const edge = [];
    for (let y = 0; y < H; y++) { let r = 0, g = 0, b = 0; for (let k = 0; k < 4; k++) { const i = (y * W + xe + inw * k) * 4; r += src[i]; g += src[i + 1]; b += src[i + 2]; } edge.push([r / 4, g / 4, b / 4]); }
    const dMax = 118;   // arm's outer edge, px beyond the photo
    for (let d = 1; d <= EXT_X; d++) {
      const x = side < 0 ? EXT_X - d : EXT_X + W - 1 + d;
      const top = yE + slope * d + 0.006 * d * d;
      const armA = 1 - sstep(dMax - 4, dMax + 4, d);
      for (let y = 0; y < H; y++) {
        let a = sstep(top - 1.2, top + 1.2, y) * armA;
        if (a <= 0.002) continue;
        const ys = clamp(Math.round(y - (top - yE)), yE, H - 1);    // the edge column's pattern follows the contour
        const c = edge[ys], sh = 1 - 0.38 * Math.pow(d / dMax, 2);
        const rim = 1 + 0.18 * Math.exp(-Math.pow((y - top - 3) / 4, 2));   // the shoulder's top catches a little light
        put(x, y + EXT_T, c[0] * sh * rim, c[1] * sh * rim, c[2] * sh * rim, a * 255);
      }
    }
  }
  // crown: the head outline continued above row 0 (half width^2 is ~linear in y near the top of an ellipse)
  const span = (y) => { let l = -1, r = -1; for (let x = 0; x < W; x++) if (A(x, y) > 0.5) { if (l < 0) l = x; r = x; } return l < 0 ? null : [l, r]; };
  const s0 = span(0), s1 = span(16);
  if (s0 && s1) {
    const cx = (s0[0] + s0[1]) / 2, h0 = (s0[1] - s0[0]) / 2, h1 = (s1[1] - s1[0]) / 2;
    const k = Math.max(1, (h1 * h1 - h0 * h0) / 16);
    for (let t = 1; t <= EXT_T; t++) {
      const hw2 = h0 * h0 - k * t;
      const hw = hw2 > 0 ? Math.sqrt(hw2) : 0;
      for (let x = 0; x < W; x++) {
        const a = hw > 0 ? 1 - sstep(hw - 1.5, hw + 1.5, Math.abs(x - cx)) : 0;
        if (a <= 0) continue;
        const xs = clamp(Math.round(cx + (x - cx) * h0 / Math.max(hw, 1)), 0, W - 1);
        const i = xs * 4;   // row 0
        const sh = 1 - 0.25 * t / EXT_T;
        put(x + EXT_X, EXT_T - t, src[i] * sh, src[i + 1] * sh, src[i + 2] * sh, a * 255);
      }
    }
  }
  const c = document.createElement("canvas"); c.width = EW; c.height = EH;
  c.getContext("2d").putImageData(out, 0, 0);
  return c;
}

function gridGeometry(meta, zq, wq, NX, NY, dom) {
  const [GW, GH] = meta.grid, [z0, z1] = meta.z, W = meta.width, H = meta.height;
  const samp = (arr, gx, gy) => {
    gx = clamp(gx, 0, GW - 1); gy = clamp(gy, 0, GH - 1);
    const x0 = Math.min(GW - 2, Math.floor(gx)), y0 = Math.min(GH - 2, Math.floor(gy)), fx = gx - x0, fy = gy - y0;
    const a = arr[y0 * GW + x0], b = arr[y0 * GW + x0 + 1], c = arr[(y0 + 1) * GW + x0], d = arr[(y0 + 1) * GW + x0 + 1];
    return ((a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy) / 65535;
  };
  // columns: dense over the photo, sparser over the extension (flat-ish shoulders); rows: uniform
  const xsIn = Math.round(NX * 0.7), xsSide = Math.floor((NX - xsIn) / 2);
  const cols = [];
  for (let i = 0; i < xsSide; i++) cols.push(dom[0] + (i / xsSide) * -dom[0]);
  for (let i = 0; i < xsIn; i++) cols.push((i / (xsIn - 1)) * W);
  for (let i = 1; i <= xsSide; i++) cols.push(W + (i / xsSide) * (dom[0] + dom[2] - W));
  const NXr = cols.length;
  const N = NXr * NY;
  const uv2 = new Float32Array(N * 2), az2 = new Float32Array(N), aw2 = new Float32Array(N), pos2 = new Float32Array(N * 3);
  for (let j = 0; j < NY; j++) for (let i = 0; i < NXr; i++) {
    const k = j * NXr + i, x = cols[i], y = dom[1] + (j / (NY - 1)) * dom[3];
    uv2[2 * k] = (x - dom[0]) / dom[2]; uv2[2 * k + 1] = 1 - (y - dom[1]) / dom[3];
    // outside the photo the depth / weight of its border carry on (the torso is a smooth surface there)
    az2[k] = z0 + (z1 - z0) * samp(zq, (x / W) * (GW - 1), (y / H) * (GH - 1));
    aw2[k] = samp(wq, (x / W) * (GW - 1), (y / H) * (GH - 1));
  }
  const idx = new Uint32Array((NXr - 1) * (NY - 1) * 6);
  let p = 0;
  for (let j = 0; j < NY - 1; j++) for (let i = 0; i < NXr - 1; i++) {
    const a = j * NXr + i, b = a + 1, c = a + NXr, d = c + 1;
    idx[p++] = a; idx[p++] = c; idx[p++] = b; idx[p++] = b; idx[p++] = c; idx[p++] = d;
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos2, 3));   // unused (the shader places vertices), needed by three
  g.setAttribute("uv", new THREE.BufferAttribute(uv2, 2));
  g.setAttribute("aZ", new THREE.BufferAttribute(az2, 1));
  g.setAttribute("aW", new THREE.BufferAttribute(aw2, 1));
  g.setIndex(new THREE.BufferAttribute(idx, 1));
  g.boundingSphere = new THREE.Sphere(new THREE.Vector3(), 1e5);  // never frustum-culled
  return g;
}

function loadTex(url) {
  return new Promise((res, rej) => new THREE.TextureLoader().load(url, (t) => {
    t.colorSpace = THREE.NoColorSpace; t.minFilter = THREE.LinearFilter; t.generateMipmaps = false; res(t);
  }, undefined, rej));
}
function canvasTex(c) {
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.NoColorSpace; t.minFilter = THREE.LinearFilter; t.magFilter = THREE.LinearFilter; t.generateMipmaps = false;
  t.wrapS = t.wrapT = THREE.ClampToEdgeWrapping;
  return t;
}

/**
 * opts: stage (element to put the WebGL canvas in), source (the 2D puppet canvas), key() (the 2D canvas' content key:
 * changes whenever it was redrawn), video() (a playing lip-sync video to use instead, or null), signals() ->
 * { speaking, amp, state, pose: {x, y, roll}, reduce, question }, gest (gesture element: its g-* classes add
 * accents), onLost() (WebGL context lost: the caller shows the 2D canvas again), base (asset URL prefix),
 * room (false: the old plain backdrop plate instead of the office)
 */
export async function start(opts) {
  const base = opts.base || "/avatar_3d/";
  const [meta, bin] = await Promise.all([
    fetch(base + "mesh.json").then((r) => { if (!r.ok) throw new Error("no mesh.json"); return r.json(); }),
    fetch(base + "mesh.bin").then((r) => { if (!r.ok) throw new Error("no mesh.bin"); return r.arrayBuffer(); }),
  ]);
  const [GW, GH] = meta.grid, n = GW * GH;
  const zq = new Uint16Array(bin, 0, n), wq = new Uint16Array(bin, n * 2, n);
  const W = meta.width, H = meta.height;

  const canvas = document.createElement("canvas");
  canvas.className = "av3d";
  canvas.setAttribute("aria-hidden", "true");
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: false, alpha: false, premultipliedAlpha: true, powerPreference: "low-power", preserveDrawingBuffer: false });
  renderer.outputColorSpace = THREE.LinearSRGBColorSpace;   // textures are not decoded either: photo pixels pass through 1:1
  renderer.setClearColor(0x000000, 1);
  const [normal, matte, bgTex] = await Promise.all([loadTex(base + "normal.png"), loadTex(base + "matte.png"), loadTex(base + "bg.png")]);
  bgTex.wrapS = bgTex.wrapT = THREE.ClampToEdgeWrapping;

  const tex = new THREE.CanvasTexture(opts.source);
  tex.colorSpace = THREE.NoColorSpace; tex.minFilter = THREE.LinearFilter; tex.magFilter = THREE.LinearFilter; tex.generateMipmaps = false;
  let vtex = null, vEl = null;

  // the room and the body extension (painted once; ~30 ms)
  const useRoom = opts.room !== false;
  const R = paintRoom(20261128);   // fixed seed: the same room on every visit
  const farTex = canvasTex(R.far), nearTex = canvasTex(R.near);
  let extTex;
  try { extTex = canvasTex(paintExtension(opts.source, matte.image, W, H)); }
  catch (e) { const c = document.createElement("canvas"); c.width = c.height = 2; extTex = canvasTex(c); }

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(20, 1, 10, 1e5);
  const img = new THREE.Vector2(W, H), cam = new THREE.Vector3(0, 0, 2400);
  const toWorld = (x, y, z) => new THREE.Vector3(x - W / 2, H / 2 - y, z);
  const eye = (e) => new THREE.Vector4(e.c[0], e.c[1], e.r[0] * 0.95, e.r[1] * 1.25);
  const dom = [-EXT_X, -EXT_T, W + 2 * EXT_X, H + EXT_T];
  const roomU = {
    uFar: { value: farTex }, uNear: { value: nearTex }, uRoomFit: { value: new THREE.Vector4(1, 1, 0, 0) },
    uRoomOff: { value: new THREE.Vector4() }, uRes: { value: new THREE.Vector2(1, 1) },
  };
  const U = {
    ...roomU,
    uTex: { value: tex }, uMatte: { value: matte }, uBg: { value: bgTex }, uNormal: { value: normal }, uExt: { value: extTex },
    uImg: { value: img }, uDom: { value: new THREE.Vector4(...dom) }, uCam: { value: cam }, uPivot: { value: new THREE.Vector3() }, uRot: { value: new THREE.Matrix3() },
    uBodyPivot: { value: toWorld(W / 2, H * 1.25, 0) }, uBodyRot: { value: new THREE.Matrix3() },
    uBreath: { value: 0 }, uBrow: { value: 0 },
    uBrows: { value: new THREE.Vector4(meta.brows[0][0], meta.brows[0][1], meta.brows[1][0], meta.brows[1][1]) },
    uChinY: { value: meta.chin[1] },
    uJaw: { value: 0 }, uRound: { value: 0 }, uHeadOff: { value: new THREE.Vector3() },
    uJawBox: { value: new THREE.Vector4((meta.mouth[0][0] + meta.mouth[1][0]) / 2, (meta.mouth[0][1] + meta.mouth[1][1]) / 2, meta.chin[1], (meta.mouth[1][0] - meta.mouth[0][0]) / 2) },
    uXf: { value: new THREE.Vector4(1, 1, 0, 0) },
    uL: { value: new THREE.Vector3(-0.35, 0.45, 0.82).normalize() }, uLightK: { value: 1 }, uWrap: { value: useRoom ? 0.2 : 0 },
    uEyeL: { value: eye(meta.eyes[0]) }, uEyeR: { value: eye(meta.eyes[1]) }, uGaze: { value: new THREE.Vector2() },
  };
  const geo = gridGeometry(meta, zq, wq, 360, 352, dom);
  const mat = new THREE.ShaderMaterial({ uniforms: U, vertexShader: VS, fragmentShader: FS, transparent: true, depthTest: true, depthWrite: true,
    blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor });
  const face = new THREE.Mesh(geo, mat); face.renderOrder = 1; face.frustumCulled = false;
  // backdrop: a full-stage pass (the room); without the room, the old plate stretched over the stage
  const bgMat = useRoom
    ? new THREE.ShaderMaterial({ uniforms: roomU, vertexShader: BG_VS, fragmentShader: BG_FS, depthTest: false, depthWrite: false })
    : new THREE.ShaderMaterial({ uniforms: { uBg: { value: bgTex }, uRes: roomU.uRes }, vertexShader: BG_VS,
        fragmentShader: "uniform sampler2D uBg; uniform vec2 uRes; void main(){ gl_FragColor = vec4(texture2D(uBg, vec2(0.5, 0.6)).rgb, 1.0); }", depthTest: false, depthWrite: false });
  const bg = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), bgMat); bg.renderOrder = 0; bg.frustumCulled = false;
  scene.add(bg, face);

  // pivot (image px + depth) -> world, through the same perspective pre-compensation as the vertices
  const pivotImg = meta.pivot;
  function setPivot() {
    const p = toWorld(pivotImg[0], pivotImg[1], pivotImg[2]), k = (cam.z - p.z) / cam.z;
    U.uPivot.value.set(cam.x + (p.x - cam.x) * k, cam.y + (p.y - cam.y) * k, p.z);
  }

  /* camera framing (round 3): a medium close-up from mid-chest up, the eyes ~30 % from the top, the stage filled.
     view = the image rows [y0, y0 + V]; V shrinks a little as the stage gets wider (a 3:2 tile shows a bit more room
     around her, the shoulders continue into the extension). Sized only on a resize (ResizeObserver / dpr change). */
  const EYE_Y = (meta.eyes[0].c[1] + meta.eyes[1].c[1]) / 2, FACE_X = (meta.eyes[0].c[0] + meta.eyes[1].c[0]) / 2;
  const EYE_FRAC = clamp(+opts.eyeFrac || 0.3, 0.2, 0.42);
  const view = { y0: 0, V: H, w: 1, h: 1, cx: W / 2, cy: H / 2 };
  let sw = 0, sh = 0, dpr = 1, dirty = true;
  function layout() {
    dirty = false;
    const w = Math.max(1, Math.round(opts.stage.clientWidth)), h = Math.max(1, Math.round(opts.stage.clientHeight));
    const d = Math.min(2, window.devicePixelRatio || 1);
    if (w === sw && h === sh && d === dpr) return;
    sw = w; sh = h; dpr = d;
    renderer.setPixelRatio(dpr); renderer.setSize(w, h, false);
    U.uRes.value.set(renderer.domElement.width, renderer.domElement.height);
    const r = w / h;
    let V = 700 - 100 * sstep(0.75, 1.5, r);                       // 700 rows (portrait) .. 600 (3:2 and wider)
    V = Math.min(V, (W + 2 * EXT_X - 60) / r, H - 14);              // never wider than the photo + its extension
    let y0 = EYE_Y - EYE_FRAC * V;
    y0 = clamp(y0, 10, H - V);                                      // headroom for nods: the crown extension is ~11 px
    const cx = FACE_X, cy = y0 + V / 2;
    Object.assign(view, { y0, V, w, h, cx, cy });
    const dist = V / 2 / Math.tan(camera.fov * DEG / 2);
    cam.set(cx - W / 2, H / 2 - cy, dist);
    camera.aspect = r; camera.near = dist * 0.2; camera.far = dist * 3; camera.updateProjectionMatrix();
    camera.position.copy(cam); camera.lookAt(cam.x, cam.y, 0);
    setPivot();
    // the room: cover fit of its 3:2 canvas into the stage (+8 % for the parallax), centred a little high
    const ra = R.aspect, z = 1 / 1.08;
    if (r < ra) U.uRoomFit.value.set(z * r / ra, z, (1 - z * r / ra) / 2, (1 - z) * 0.5);
    else U.uRoomFit.value.set(z, z * ra / r, (1 - z) / 2, (1 - z * ra / r) * 0.5);
  }
  layout();
  const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(() => { dirty = true; }) : null;
  if (ro) ro.observe(opts.stage);
  window.addEventListener("resize", () => { dirty = true; });   // also catches a devicePixelRatio change (zoom)

  let lost = false;
  canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); lost = true; try { opts.onLost && opts.onLost(); } catch (_) {} });

  /* ---------------- motion ---------------- */
  const S = {
    yaw: new Spring(0.9), pitch: new Spring(0.9), roll: new Spring(0.8),      // follow the card's pose + accents
    nod: new Spring(2.4), brow: new Spring(2.6), gx: new Spring(9), gy: new Spring(9), breath: new Spring(0.6),
    camx: new Spring(0.25), camy: new Spring(0.25), jaw: new Spring(20), rnd: new Spring(4), ty: new Spring(1.6),
    lx: new Spring(1.3), ly: new Spring(1.3),                                  // look-aside (thinking glance), -1..1
  };
  const walk = { yaw: new Walk(1.6, 1.8), pitch: new Walk(0.9, 1.6), roll: new Walk(0.6, 2.2), body: new Walk(0.25, 4.0), cx: new Walk(2.5, 5), cy: new Walk(1.5, 5), ty: new Walk(3.2, 1.5) };
  // slow drift (~0.2-0.4 Hz, two incommensurate sines with random phases): the head never comes fully to rest
  const drift = { f: [0.21 + Math.random() * 0.06, 0.33 + Math.random() * 0.07, 0.27 + Math.random() * 0.05], p: [0, 1, 2].map(() => Math.random() * 6.28) };
  const st = { last: 0, env: 0, prevAmp: 0, nodAt: 0, nodPulse: 0, browPulse: 0, sacAt: 0, sacX: 0, sacY: 0, breathPh: Math.random() * 6.28,
               breathHz: 0.22, accent: { yaw: 0, pitch: 0, roll: 0, until: 0, from: 0 }, listenNodAt: 0, listenGap: 3000, lastKey: null, uploads: 0, frames: 0,
               prevState: null, prevSpeaking: false, look: 0, lookY: 0, turnAt: 0, turnGap: 4000, q: false, pose: [0, 0, 0],
               gen: 0, texW: W, texH: H, src: null };
  const accent = (yaw, pitch, roll, ms) => { const now = performance.now(); st.accent = { yaw, pitch, roll, until: now + ms, from: now }; };
  const nodKick = (deg) => { st.nodPulse = Math.max(st.nodPulse, deg); };
  // A gesture may schedule a short accent chain (g-wobble). Cancel the chain if a newer gesture took over, and never
  // fire into a hidden tab; the generation is bumped once per new g-* class, not per accent inside the chain.
  const later = (ms, f) => { const gen = st.gen; setTimeout(() => { if (!lost && !document.hidden && st.gen === gen) f(); }, ms); };
  // the card's gesture classes (g-nod, g-tilt, ...) become 3D accents (their CSS animations still run on the hidden
  // 2D layer, so the card's animationend chaining is untouched)
  const GEST = {
    "g-nod": () => nodKick(1.8), "g-slow": () => nodKick(1.2), "g-micro": () => nodKick(0.8), "g-pause": () => { nodKick(0.6); accent(0, 0.8, 0, 900); },
    "g-tilt": () => accent(0, 0, (Math.random() < 0.5 ? -1 : 1) * 2.0, 1500), "g-mtilt": () => accent(0, 0, (Math.random() < 0.5 ? -1 : 1) * 1.0, 1100),
    "g-lookup": () => accent((Math.random() < 0.5 ? -1 : 1) * 3.0, -2.6, 0.6, 1300), "g-greet": () => { accent(0, 0, -1.8, 1200); nodKick(1.6); st.browPulse = Math.max(st.browPulse, 1.6); },
    "g-lean": () => { accent(0, 1.0, 0, 1400); nodKick(0.9); }, "g-open": () => accent(0, -0.6, -0.8, 1200),
    // the customer's voice starts (embed.html hearingReact): a slight lean toward them, brows lift a little
    "g-attend": () => { accent(0, 0.7, (Math.random() < 0.5 ? -1 : 1) * 0.6, 1200); st.browPulse = Math.max(st.browPulse, 0.8); },
    "g-wobble": () => { const s = Math.random() < 0.5 ? -1 : 1; accent(0, 0.3, 1.6 * s, 260); later(270, () => accent(0, 0.2, -1.4 * s, 300)); later(580, () => accent(0, 0, 0.8 * s, 300)); },
  };
  let mo = null;
  if (opts.gest) {
    let prev = new Set(opts.gest.classList);
    mo = new MutationObserver(() => {
      const cur = new Set(opts.gest.classList);
      for (const c of cur) if (!prev.has(c) && GEST[c]) { try { st.gen++; GEST[c](); } catch (_) {} }
      prev = cur;
    });
    mo.observe(opts.gest, { attributes: true, attributeFilter: ["class"] });
  }

  const rot = new THREE.Matrix4(), eul = new THREE.Euler(), bodyM = new THREE.Matrix4();
  const LIM = { yaw: 9, pitch: 5, roll: 2.6 };
  const R_EYE = 12;   // eyeball radius in image px: the counter-rotation that keeps her eyes on the camera
  const rs = () => (Math.random() < 0.5 ? -1 : 1);

  function motion(now) {
    const dt = clamp((now - (st.last || now)) / 1000, 0, 0.05); st.last = now;
    const sg = opts.signals();
    const k = sg.reduce ? 0.3 : 1;
    const amp = sg.speaking ? (sg.amp || 0) : 0;
    const state = sg.speaking ? "talking" : sg.state;
    // ---- state changes: the moments people move on
    if (state !== st.prevState) {
      if (state === "thinking") {
        // thinking: a glance aside (eyes first, the head follows ~4 deg), mostly up-and-away, brows a touch up
        st.look = rs() * (0.75 + 0.25 * Math.random()); st.lookY = -0.35 - 0.4 * Math.random();
        st.browPulse = Math.max(st.browPulse, 0.9);
      } else if (st.prevState === "thinking") {
        st.look = 0; st.lookY = 0;
        if (state === "talking") { nodKick(1.0); st.browPulse = Math.max(st.browPulse, 1.2); }   // back to the customer: "so..."
      }
      if (state === "listening") st.listenNodAt = now + 900;
      st.prevState = state;
    }
    // loudness envelope (fast attack, slow release) and stressed-syllable onsets
    st.env += (amp - st.env) * (1 - Math.exp(-dt / (amp > st.env ? 0.07 : 0.25)));
    if (sg.speaking && amp > 0.3 && st.prevAmp <= 0.3 && now - st.nodAt > 340) {
      st.nodAt = now;
      if (Math.random() < 0.65) nodKick(0.9 + Math.random() * 1.4 * Math.min(1, amp * 1.4));   // not every syllable: stress only
      if (Math.random() < 0.4) st.browPulse = Math.max(st.browPulse, 0.9 + Math.random() * 1.0);
    }
    st.prevAmp = amp;
    // a question: brows up as the sentence starts and kept a little up through it, a small head tilt
    const q = !!(sg.speaking && sg.question);
    if (q && !st.q) { st.browPulse = Math.max(st.browPulse, 1.8); accent(rs() * 1.2, -0.6, rs() * 1.4, 1600); }
    st.q = q;
    // while talking: now and then a turn to one side and back (people do not keep their head square to the camera)
    if (sg.speaking && now - st.turnAt > st.turnGap) {
      st.turnAt = now; st.turnGap = 2800 + Math.random() * 4200;
      if (now > st.accent.until) accent(rs() * (2.5 + 2.5 * Math.random()), (Math.random() - 0.5) * 1.6, rs() * 0.8, 1100 + Math.random() * 900);
    }
    // listening: attentive, acknowledging nods every 2.2-4.5 s (one in four a double nod), a slight tilt
    if (!sg.speaking && state === "listening" && now - st.listenNodAt > st.listenGap) {
      st.listenNodAt = now; st.listenGap = 2200 + Math.random() * 2300;
      if (Math.random() < 0.7) { nodKick(0.9 + Math.random() * 0.8); if (Math.random() < 0.25) later(360 + Math.random() * 120, () => nodKick(0.7 + Math.random() * 0.4)); }
    }
    st.nodPulse *= Math.exp(-dt / 0.11); st.browPulse *= Math.exp(-dt / 0.45);
    S.nod.t = st.nodPulse; S.brow.t = st.browPulse + st.env * 0.8 + (q ? 0.7 : 0);
    // the card's phrase-timed rigid pose (POSE, % of the stage, deg) read as a real turn
    const p = sg.pose || { x: 0, y: 0, roll: 0 };
    // accents ease in and out (raised cosine over their span), never a step
    let ac = { yaw: 0, pitch: 0, roll: 0 };
    if (now < st.accent.until) { const u = (now - st.accent.from) / (st.accent.until - st.accent.from); const e = Math.sin(Math.PI * clamp(u, 0, 1)); ac = { yaw: st.accent.yaw * e, pitch: st.accent.pitch * e, roll: st.accent.roll * e }; }
    S.lx.t = st.look; S.ly.t = st.lookY;
    const listenTilt = state === "listening" ? 1.0 : 0;
    const tt = now / 1000, dr = (i, a) => a * Math.sin(2 * Math.PI * drift.f[i] * tt + drift.p[i]);
    const talkK = sg.speaking ? 1 : 0.65;
    // QA 2026-11-30: idle, the random walks (tau ~1.5-1.8 s) stacked on POSE moved the face ~15 px on a 420 px stage
    // with a ~1-1.5 s back-and-forth (POSE alone: ~5 px, one move per 2.5-6.5 s). Out of speech the fast walks are
    // damped to a trace; the slow drift and POSE carry the idle motion. Speech keeps its full liveliness.
    const walkK = sg.speaking ? 1 : 0.3;
    // POSE.x (% of the stage) as a yaw: 5.2 deg/% while she speaks; idle a listen pose of ~0.7 % at 5.2 deg/% turned
    // the face ~10 px on a 420 px stage (QA expected ~5 px), so out of speech the same pose is a smaller turn
    S.yaw.t = p.x * (sg.speaking ? 5.2 : 3.0) + ac.yaw + walk.yaw.step(dt) * walkK + dr(0, 0.9 * talkK) + S.lx.x * 4.2;
    S.pitch.t = p.y * 3.5 + ac.pitch + walk.pitch.step(dt) * walkK + st.env * 1.0 + dr(1, 0.7 * talkK) + S.ly.x * 2.4;
    S.roll.t = p.roll * 1.2 + ac.roll + walk.roll.step(dt) * walkK + listenTilt + dr(2, 0.55 * talkK) + S.lx.x * 0.8;
    // vertical head translation (px, image down = +): a nod drops the head, louder phrases sit a little lower, slow bob
    S.ty.t = p.y * 8 + walk.ty.step(dt) * talkK * walkK + st.env * 5;
    // gx/gy are stepped below, after the frame's yaw/pitch/saccade target is known: stepping them here made the iris
    // counter-rotation and every saccade trail the head by one frame.
    for (const [name, s] of Object.entries(S)) if (name !== "gx" && name !== "gy") s.step(dt);
    // breathing: one breath every ~4-5 s, slightly irregular; faster while talking
    st.breathPh += dt * 2 * Math.PI * st.breathHz;
    if (st.breathPh > 2 * Math.PI) { st.breathPh -= 2 * Math.PI; st.breathHz = (sg.speaking ? 0.27 : 0.21) + Math.random() * 0.05; }
    const breath = (1 - Math.cos(st.breathPh)) * 0.5;
    // saccades: small jumps every 0.4-2.5 s, mostly back to the camera
    if (now > st.sacAt) {
      st.sacAt = now + 400 + Math.random() * 2100;
      const away = Math.random() < (sg.speaking ? 0.45 : 0.3);
      st.sacX = away ? (Math.random() * 2 - 1) * 1.0 : (Math.random() * 2 - 1) * 0.25;
      st.sacY = away ? (Math.random() * 2 - 1) * 0.4 : 0;
    }
    let yaw = softClamp(S.yaw.x * k, LIM.yaw), pitch = softClamp((S.pitch.x + S.nod.x + breath * 0.15) * k, LIM.pitch), roll = softClamp(S.roll.x * k, LIM.roll);
    if (inst.force) [yaw, pitch, roll] = inst.force;   // QA: a fixed pose (deg)
    // eyes on the camera: counter-rotate the iris against the head turn, plus the saccade; a glance aside leads the
    // head (the eyes go further than the head turn)
    S.gx.t = -Math.sin(yaw * DEG) * R_EYE + st.sacX + S.lx.x * 4.0; S.gy.t = -Math.sin(pitch * DEG) * R_EYE * 0.8 + st.sacY + S.ly.x * 2.0;
    S.gx.step(dt); S.gy.step(dt);
    eul.set(pitch * DEG, yaw * DEG, roll * DEG, "YXZ");
    rot.makeRotationFromEuler(eul); U.uRot.value.setFromMatrix4(rot);
    bodyM.makeRotationFromEuler(eul.set(0, walk.body.step(dt) * 0.4 * DEG * k + yaw * 0.05 * DEG, walk.body.x * 0.35 * DEG * k, "YXZ"));
    U.uBodyRot.value.setFromMatrix4(bodyM);
    U.uBreath.value = breath * 1.4 * k;
    S.jaw.t = clamp(sg.jaw || 0, 0, 1); U.uJaw.value = S.jaw.x;
    S.rnd.t = clamp(sg.round || 0, 0, 1); U.uRound.value = S.rnd.x;
    U.uHeadOff.value.set(0, -(S.ty.x + S.nod.x * 5) * k, 0);   // world y is up
    U.uBrow.value = clamp(S.brow.x, 0, 3.0) * k;
    U.uGaze.value.set(S.gx.x * k, S.gy.x * k);
    // handheld-free but alive: the camera drifts a few px (parallax of head against the room)
    S.camx.t = walk.cx.step(dt) * k * (sg.speaking ? 1 : 0.5); S.camy.t = walk.cy.step(dt) * k * (sg.speaking ? 1 : 0.5);
    camera.position.set(cam.x + S.camx.x, cam.y + S.camy.x, cam.z);
    camera.lookAt(cam.x + S.camx.x * 0.6, cam.y + S.camy.x * 0.6, 0);
    // room parallax: opposite to the head's turn and the camera drift, the near (bokeh) layer more than the wall
    const px = (-yaw * 0.0016 - S.camx.x * 0.0009) * k, py = (pitch * 0.0012 + S.camy.x * 0.0009) * k;
    U.uRoomOff.value.set(px, py, px * 1.9, py * 1.9);
    st.pose = [yaw, pitch, roll];
  }

  function source() {
    const v = opts.video && opts.video();
    if (v && v.readyState >= 2 && v.videoWidth > 0) {
      if (vEl !== v) { vEl = v; if (vtex) vtex.dispose(); vtex = new THREE.VideoTexture(v); vtex.colorSpace = THREE.NoColorSpace; vtex.minFilter = THREE.LinearFilter; vtex.generateMipmaps = false; }
      // cover fit of the video into the portrait frame (same CSS: cover, centre 15 %)
      const va = v.videoWidth / v.videoHeight, ia = W / H;
      if (va > ia) { const s = ia / va; U.uXf.value.set(s, 1, (1 - s) / 2, 0); }
      else { const s = va / ia; U.uXf.value.set(1, s, 0, (1 - s) * 0.85); }
      U.uTex.value = vtex;
      U.uLightK.value = 0;   // a lip-sync video already carries its own lighting; relighting it with the still's normal map is wrong
      st.src = "video";
      return "video";
    }
    U.uTex.value = tex; U.uXf.value.set(1, 1, 0, 0);
    U.uLightK.value = 1;
    const key = opts.key();
    if (key !== st.lastKey || opts.source.width !== st.texW || opts.source.height !== st.texH) {
      st.lastKey = key; st.uploads++;
      st.texW = opts.source.width; st.texH = opts.source.height;
      if (!upload()) tex.needsUpdate = true;
    }
    st.src = "canvas";
    return "canvas";
  }
  /* round 3 perf: everything the card redraws between frames (lips, blinks, brows, smile morphs) lies in the face, so
     only that rectangle (~20 % of the canvas) is re-uploaded; a full upload at most once a second keeps anything else
     (a new base, a size change) from going stale for long. texSubImage2D of the whole 640x852 canvas was ~6 % of the
     main thread while she spoke. */
  const gl = renderer.getContext();
  const DR = (() => {
    const ex = meta.eyes.map((e) => e.c[0]), by = Math.min(meta.brows[0][1], meta.brows[1][1]);
    const x0 = Math.max(0, Math.floor(Math.min(...ex) - 110)), x1 = Math.min(W, Math.ceil(Math.max(...ex) + 110));
    // brow morph boxes start at y=134 (path_b/expressions.json), above by-45: include them or the top 5 rows of a
    // raised / furrowed brow stay as the last uploaded frame until a full upload happens.
    const y0 = Math.max(0, Math.floor(Math.min(by - 45, 130))), y1 = Math.min(H, Math.ceil(meta.chin[1] + 84));
    return { x0, y0, w: x1 - x0, h: y1 - y0 };
  })();
  const sub = document.createElement("canvas"); sub.width = DR.w; sub.height = DR.h;
  const subCtx = sub.getContext("2d");
  let fullAt = -1e9, fullW = 0;
  function upload() {
    const now = performance.now(), src = opts.source;
    const p = renderer.properties.get(tex);
    if (opts.partial === false || !p.__webglTexture || src.width !== W || src.height !== H || fullW !== src.width || now - fullAt > 1000) {
      fullAt = now; fullW = src.width; return false;   // full upload through three
    }
    subCtx.clearRect(0, 0, DR.w, DR.h);
    subCtx.drawImage(src, DR.x0, DR.y0, DR.w, DR.h, 0, 0, DR.w, DR.h);
    renderer.state.bindTexture(gl.TEXTURE_2D, p.__webglTexture);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 4);
    gl.texSubImage2D(gl.TEXTURE_2D, 0, DR.x0, H - DR.y0 - DR.h, gl.RGBA, gl.UNSIGNED_BYTE, sub);
    st.partial = (st.partial || 0) + 1;
    return true;
  }

  const inst = {
    canvas, three: THREE, meta, stats: st, view,
    get pose() { return st.pose; },
    /* image px (the portrait) -> stage CSS px at the rest pose (captions, QA) */
    toStage(x, y) { const s = view.h / view.V; return { x: view.w / 2 + (x - view.cx) * s, y: view.h / 2 + (y - view.cy) * s }; },
    frame(now) {
      if (lost || document.hidden) return;
      if (dirty) layout();
      motion(now || performance.now());
      st.src = source();
      // A pre-rendered talking-head clip has its own lips: deforming the lower face again on top of it opens a second,
      // 3D mouth. Keep the springs running so the return to the still canvas is smooth, but do not drive the shader.
      if (st.src === "video") { U.uJaw.value = 0; U.uRound.value = 0; }
      renderer.render(scene, camera);
      st.frames++;
      st.shownKey = st.lastKey;
    },
    dispose() {
      lost = true; if (mo) mo.disconnect(); if (ro) ro.disconnect();
      try { renderer.dispose(); geo.dispose(); tex.dispose(); extTex.dispose(); farTex.dispose(); nearTex.dispose(); if (vtex) vtex.dispose(); } catch (_) {}
      canvas.remove();
    },
  };
  opts.stage.appendChild(canvas);
  inst.frame(performance.now());   // first frame before the caller reveals the canvas
  return inst;
}
