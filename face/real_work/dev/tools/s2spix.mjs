// node s2spix.mjs <name> [--dev] : the customer's path (OpenAI S2S); keeps the pictures round the start of each answer and the moment the sound really starts
import pw from "file:///C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright/index.mjs"; import fs from "fs";
const name = process.argv[2], dev = process.argv.includes("--dev"), O = "pix_" + name; fs.mkdirSync(O, { recursive: true });
const b = await pw.chromium.launch({ channel: "chrome", headless: true, args: ["--autoplay-policy=no-user-gesture-required", "--mute-audio", "--use-fake-ui-for-media-stream", "--ignore-gpu-blocklist", "--enable-gpu", "--use-angle=d3d11"] });
const x = await b.newContext({ viewport: { width: 760, height: 700 } }), p = await x.newPage(), c = await x.newCDPSession(p), errs = [], idx = [], fd = fs.openSync(O + "/frames.bin", "w"); let pos = 0, on = false;
p.on("pageerror", (e) => errs.push(e.message.slice(0, 140)));
await p.addInitScript(() => { navigator.mediaDevices.getUserMedia = async () => new AudioContext().createMediaStreamDestination().stream; });
if (dev) await p.route("**/split_real.js*", (r) => r.fulfill({ contentType: "text/javascript", body: fs.readFileSync("D:/galaxy_toyota_bot/face/real_work/dev/split_real.js") }));
await p.goto("http://127.0.0.1:4060/embed?persona=galaxy-toyota&popup=0&s2s=1"); await p.waitForTimeout(6000);
await p.evaluate(() => __hhAsk("Namaste Neha")); await p.waitForTimeout(15000);
const st = await p.evaluate(() => ({ on: __hhS2SX.on, failed: __hhS2SX.failed, real: !!(__hhHG && __hhHG.R) })); console.log(name, dev ? "DEV split_real" : "live", "S2S", JSON.stringify(st));
c.on("Page.screencastFrame", (e) => { c.send("Page.screencastFrameAck", { sessionId: e.sessionId }).catch(() => {}); if (!on) return; const d = Buffer.from(e.data, "base64"); fs.writeSync(fd, d); idx.push([e.metadata.timestamp * 1000, pos, d.length]); pos += d.length; });
await c.send("Page.startScreencast", { format: "jpeg", quality: 85, everyNthFrame: 1 }); const A = [];
for (const q of ["On-road price mein kya kya judta hai", "insurance claim mein madad karte ho kya", "Innova Hycross mein kya features hain", "Showroom ki timing kya hai"]) {
  on = true; await p.waitForTimeout(250);
  const r = await p.evaluate(async (q) => { const N = () => performance.timeOrigin + performance.now(), t = N(), L = []; let v = 0, z = new Float32Array(1024), flag = 0; __hhAsk(q);
    while (N() - t < 13000 && !(v && N() - v > 2800)) { await new Promise(requestAnimationFrame); const a = window.__hhVoice; let e = 0; if (a) { a.getFloatTimeDomainData(z); for (const k of z) e += k * k; e = Math.sqrt(e / 1024); } const s = document.body.classList.contains("speaking"); if (s && !flag) flag = N(); if (s && !v && e > 0.01) v = N(); L.push([N(), __hhHG.cur || "", +e.toFixed(4)]); }
    return { t, v, flag, clips: [...new Set(L.map((l) => l[1]))].join(","), gap: Math.round(Math.max(...L.slice(1).map((l, i) => l[0] - L[i][0]))) }; }, q);
  on = false; A.push({ q, ...r }); console.log(q, "| voice", r.v ? Math.round(r.v - r.t) : null, "ms, flag", Math.round(r.flag - r.t), "clips", r.clips, "worst page gap", r.gap);
  await p.waitForFunction(() => !document.body.classList.contains("speaking"), null, { timeout: 25000 }).catch(() => {}); await p.waitForTimeout(900);
}
fs.writeFileSync(O + "/log.json", JSON.stringify({ idx, A, st })); console.log("ERR", errs); await b.close();
