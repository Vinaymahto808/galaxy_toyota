// Half-body framing screenshots: idle (before start) + after start, with geometry numbers.
// node half_shot.mjs <outdir> <query> [W H] ...
import { chromium } from "file:///C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright/index.mjs";
import { mkdirSync, writeFileSync } from "node:fs";
const OUT = process.argv[2].split(String.fromCharCode(92)).join("/") + "/"; mkdirSync(OUT, { recursive: true });
const QS = process.argv[3] || "body=half";
const sizes = [];
for (let i = 4; i + 1 < process.argv.length; i += 2) sizes.push([+process.argv[i], +process.argv[i + 1]]);
if (!sizes.length) sizes.push([420, 620], [390, 844]);
const browser = await chromium.launch({ args: ["--autoplay-policy=no-user-gesture-required", "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
  "--use-file-for-fake-audio-capture=D:/galaxy_toyota_bot/face/halfbody/tools/silence.wav"] });
const report = {};
for (const [W, H] of sizes) {
  const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: W < 500 && H > 700 ? 2 : 1 });
  await ctx.grantPermissions(["microphone"], { origin: "http://127.0.0.1:4001" });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.type() + ": " + m.text().slice(0, 200)); });
  page.on("response", (r) => { if (r.status() >= 400) errors.push("http " + r.status() + " " + r.url()); });
  const tag = `${W}x${H}`;
  await page.goto(`http://127.0.0.1:4001/embed?persona=galaxy-toyota&${QS}`, { waitUntil: "load" });
  await page.waitForTimeout(3500);
  await page.screenshot({ path: OUT + `${tag}_idle.png` });
  const start = page.locator("#go").first();
  if (await start.count()) await start.click().catch(() => {});
  await page.waitForTimeout(7000);
  await page.screenshot({ path: OUT + `${tag}_greet.png` });
  const geo = await page.evaluate(() => {
    const r = (e) => { if (!e) return null; const b = e.getBoundingClientRect(); return [Math.round(b.left), Math.round(b.top), Math.round(b.width), Math.round(b.height)]; };
    return { stage: r(document.getElementById("stage")), gest: r(document.getElementById("gest")), plate: r(document.getElementById("bodyplate")),
      clip: r(document.querySelector("video.m3v.on")), log: r(document.getElementById("log")), logMax: document.getElementById("log").style.maxHeight,
      bhalf: document.documentElement.classList.contains("bhalf"), cls: document.getElementById("stage").className,
      bgShown: getComputedStyle(document.getElementById("bodybg") || document.body).display,
      body: window.__hhBody ? { tr: !!window.__hhBody.tr, u: window.__hhBody.u, translate: document.getElementById("bodyplate").style.translate } : null };
  });
  report[tag] = { geo, errors };
  await ctx.close();
}
writeFileSync(OUT + "geo.json", JSON.stringify(report, null, 1));
console.log(JSON.stringify(report));
await browser.close();
