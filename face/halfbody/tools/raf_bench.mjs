// rAF / video-frame cadence of the card at rest (clips playing, no session), several configurations interleaved.
// node raf_bench.mjs <out.json> <secs> <query1> <query2> ... (each query run twice, interleaved)
import { chromium } from "file:///C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright/index.mjs";
import { writeFileSync } from "node:fs";
const [out, secsS, ...qs] = process.argv.slice(2); const secs = +secsS || 15;
const browser = await chromium.launch({ args: ["--autoplay-policy=no-user-gesture-required"] });
const res = {};
for (const rep of [0, 1]) for (const qq of qs) {
  const page = await browser.newPage({ viewport: { width: 420, height: 620 } });
  await page.goto(`http://127.0.0.1:4001/embed?persona=galaxy-toyota&${qq}`, { waitUntil: "load" });
  await page.waitForTimeout(5000);
  const r = await page.evaluate((ms) => new Promise((done) => {
    const dts = []; let last = 0; const M3 = window.__hhM3; const n0 = M3?.frameN || 0; const t0 = performance.now();
    const f = (now) => { if (last) dts.push(now - last); last = now; if (now - t0 < ms) requestAnimationFrame(f); else done({ dts, vframes: (M3?.frameN || 0) - n0, ms: now - t0 }); };
    requestAnimationFrame(f);
  }), secs * 1000);
  const d = r.dts.sort((a, b) => a - b), p = (x) => Math.round(d[Math.floor(x * (d.length - 1))] * 10) / 10;
  const o = { raf_fps: Math.round(d.length / (r.ms / 1000) * 10) / 10, p50: p(0.5), p95: p(0.95), long50: d.filter((x) => x > 50).length,
              video_fps: Math.round(r.vframes / (r.ms / 1000) * 10) / 10 };
  (res[qq || "default"] ||= []).push(o);
  console.log(rep, qq, JSON.stringify(o));
  await page.close();
}
writeFileSync(out, JSON.stringify(res, null, 1));
await browser.close();
