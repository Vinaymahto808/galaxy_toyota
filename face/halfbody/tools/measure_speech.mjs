// Smoothness / realism audit of the Toyota card while Neha speaks (Phase 3, 2026-12-04).
// node measure_speech.mjs <outdir> "<extra query>" [W H] [nQuestions]
// In-page probes (installed before the card's scripts):
//  - every rAF: interval, the visible face composite (topmost .on clip + lip layer + eye layer, face crop 72x96 grey)
//    -> mean |diff| to the previous sample (a jump / pop / freeze detector), clip name + frame, LIP.o / LIP.w, speaking
//  - M3.log (cuts / holds / stalls), EYES.log (blinks), body-plate translate
// Screenshots every ~80 ms for 3 s windows around the first clip switches while speaking (frames/ folder).
import { chromium } from "file:///C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright/index.mjs";
import { mkdirSync, writeFileSync } from "node:fs";
const OUT = process.argv[2].split(String.fromCharCode(92)).join("/") + "/"; mkdirSync(OUT + "frames", { recursive: true });
const QS = process.argv[3] || "";
const W = +(process.argv[4] || 420), H = +(process.argv[5] || 620), NQ = +(process.argv[6] || 3);
const PORT = +(process.env.AUDIT_PORT || 4001);   // 2026-12-05 blink pass: AUDIT_PORT=4073 audits a test instance
const QUESTIONS = ["Fortuner ka on-road price kya hai aur mileage kitna hai?",
  "Innova Hycross hybrid ke baare mein batao, family ke liye kaisi hai?",
  "Test drive kal shaam ko book ho sakti hai kya?",
  "Glanza aur Urban Cruiser Taisor mein kya fark hai?"];
const browser = await chromium.launch({ args: ["--autoplay-policy=no-user-gesture-required", "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--use-file-for-fake-audio-capture=D:/galaxy_toyota_bot/face/halfbody/tools/silence.wav"] });   // silence: the default fake mic beeps and the card "hears" it
const ctx = await browser.newContext({ viewport: { width: W, height: H } });
await ctx.grantPermissions(["microphone"], { origin: `http://127.0.0.1:${PORT}` });
await ctx.addInitScript(() => {
  const R = (window.__probe = { f: [], t0: 0, cv: null, x: null, prev: null, on: false });
  const loop = (now) => {
    requestAnimationFrame(loop);
    if (!R.on) { R.last = now; return; }
    const dt = R.last ? now - R.last : 0; R.last = now;
    const M3 = window.__hhM3, E = window.__hhEyes, L = window.__hhLIP;
    let d = -1, name = M3?.name || "", fi = -1;
    try {
      if (M3?.on) {
        const ons = M3.els.filter((e) => e.classList.contains("on"));
        const v = ons.sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1)).pop();
        if (v && v.videoWidth) {
          if (!R.cv) { R.cv = document.createElement("canvas"); R.cv.width = 72; R.cv.height = 96; R.x = R.cv.getContext("2d", { willReadFrequently: true }); }
          const x = R.x, sx = 200, sy = 110, sw = 240, sh = 320;   // face crop, portrait px
          x.clearRect(0, 0, 72, 96);
          x.drawImage(v, sx * v.videoWidth / 640, sy * v.videoHeight / 852, sw * v.videoWidth / 640, sh * v.videoHeight / 852, 0, 0, 72, 96);
          const g = E?.geo;
          for (const c of [document.querySelector("canvas.liplayer"), document.querySelector("canvas.eyelayer")]) {
            if (c && g && c.width) x.drawImage(c, g[0] * sx + g[1], g[0] * sy + g[2], g[0] * sw, g[0] * sh, 0, 0, 72, 96);
          }
          const px = x.getImageData(0, 0, 72, 96).data, grey = new Float32Array(72 * 96);
          for (let i = 0; i < grey.length; i++) grey[i] = 0.299 * px[4 * i] + 0.587 * px[4 * i + 1] + 0.114 * px[4 * i + 2];
          if (R.prev) {   // whole crop + bands: eyes (portrait y 196-250 -> rows 26-42), mouth (y 296-376 -> rows 56-80), rest
            let s = 0, se = 0, sm = 0, sr = 0, ne = 0, nm = 0, nr = 0;
            for (let i = 0; i < grey.length; i++) {
              const a = Math.abs(grey[i] - R.prev[i]), row = (i / 72) | 0; s += a;
              if (row >= 26 && row < 42) { se += a; ne++; } else if (row >= 56 && row < 80) { sm += a; nm++; } else { sr += a; nr++; }
            }
            d = s / grey.length; R.bands = [se / ne, sm / nm, sr / nr].map((z) => Math.round(z * 100) / 100);
          }
          R.prev = grey;
          const tr = M3.tracks[M3.name]; fi = tr ? Math.round((M3.frameT || v.currentTime) * (tr.fps || 24)) : -1;
        }
      }
    } catch (e) { d = -2; }
    R.f.push([Math.round(now), Math.round(dt * 10) / 10, Math.round(d * 100) / 100, name, fi,
      L ? Math.round(L.o * 1000) / 1000 : null, L ? Math.round(L.w * 1000) / 1000 : null,
      document.body.classList.contains("speaking") ? 1 : 0, document.getElementById("bodyplate")?.style.translate || "", R.bands || null,
      E && E.cf !== undefined ? E.cf : null]); R.bands = null;   // [10]: runtime lid closure drawn (-1 = baked blink held open)
  };
  requestAnimationFrame(loop);
});
const page = await ctx.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
page.on("console", (m) => { if (m.type() === "error") errors.push("console: " + m.text().slice(0, 200)); });
await page.goto(`http://127.0.0.1:${PORT}/embed?persona=galaxy-toyota${QS ? "&" + QS : ""}`, { waitUntil: "load" });
await page.waitForTimeout(3000);
await page.locator("#go").first().click().catch(() => {});
await page.evaluate(() => { window.__probe.on = true; window.__probe.t0 = performance.now(); });
const speaking = () => page.evaluate(() => document.body.classList.contains("speaking"));
async function waitTurn(maxMs) {   // until she has spoken and then been quiet for 2.5 s
  const t0 = Date.now(); let spoke = false, quietAt = 0;
  while (Date.now() - t0 < maxMs) {
    const s = await speaking();
    if (s) { spoke = true; quietAt = 0; } else if (spoke) { quietAt = quietAt || Date.now(); if (Date.now() - quietAt > 2500) return true; }
    await page.waitForTimeout(150);
  }
  return false;
}
// screenshots every ~80 ms over the first 3 s of each answer (speech start transition + first switches)
async function burst(tag, n) {
  for (let i = 0; i < n; i++) { await page.screenshot({ path: OUT + `frames/${tag}_${String(i).padStart(3, "0")}.jpg`, type: "jpeg", quality: 80 }); await page.waitForTimeout(40); }
}
await waitTurn(40000);   // greeting
const turns = [];
for (let k = 0; k < NQ; k++) {
  const field = page.locator(".field input, input[type=text], textarea").first();
  await field.fill(QUESTIONS[k % QUESTIONS.length]);
  const tSend = await page.evaluate(() => performance.now());
  await field.press("Enter");
  const t0 = Date.now();
  while (!(await speaking()) && Date.now() - t0 < 30000) await page.waitForTimeout(60);
  const tSpeak = await page.evaluate(() => performance.now());
  await burst(`q${k}`, 30);
  const tBurstEnd = await page.evaluate(() => performance.now());
  await waitTurn(60000);
  turns.push({ q: k, tSend, tSpeak, tBurstEnd });
}
// AUDIT_IDLE_S: stay on the card this long after the last answer (listening / idle blink rate; silent mic)
if (+process.env.AUDIT_IDLE_S > 0) await page.waitForTimeout(1000 * +process.env.AUDIT_IDLE_S);
const dump = await page.evaluate(() => ({ f: window.__probe.f, t0: window.__probe.t0, m3log: window.__hhM3?.log || [], eyes: window.__hhEyes?.log || [],
  cls: document.getElementById("stage").className, cuts: window.__hhM3?.cuts }));
writeFileSync(OUT + "probe.json", JSON.stringify({ W, H, QS, errors, turns, ...dump }));
console.log("frames", dump.f.length, "errors", errors.length, JSON.stringify(errors.slice(0, 6)));
await browser.close();
