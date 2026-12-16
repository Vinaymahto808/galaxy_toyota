// node smooth.mjs : are the picture holes real? Chrome's own drawing (trace: viz Display::DrawAndSwap) + every video frame handed to the compositor (requestVideoFrameCallback), with and without the screencast
import pw from "file:///C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright/index.mjs"; import fs from "fs";
const V = process.argv[2] || "live", X = process.argv[3] || "", FILE = { fast: "../split_real_fast.js", dev: "../split_real.js" }[V];   // node smooth.mjs live|fast|dev ["&half=1"]
const b = await pw.chromium.launch({ channel: "chrome", headless: true, args: ["--autoplay-policy=no-user-gesture-required", "--mute-audio", "--ignore-gpu-blocklist", "--enable-gpu", "--use-angle=d3d11"] });
for (const cast of [false, true]) {
  const x = await b.newContext({ viewport: { width: 760, height: 700 } }), p = await x.newPage(), c = await x.newCDPSession(p), ix = [];
  if (FILE) await p.route("**/split_real.js*", (r) => r.fulfill({ contentType: "text/javascript", body: fs.readFileSync(FILE) }));
  await p.goto("http://127.0.0.1:4060/embed?persona=galaxy-toyota&popup=0&s2s=0" + X); await p.waitForTimeout(14000);
  c.on("Page.screencastFrame", (e) => { c.send("Page.screencastFrameAck", { sessionId: e.sessionId }).catch(() => {}); ix.push(e.metadata.timestamp * 1000); });
  for (const q of ["Fortuner ke baare me batao", "Glanza ke baare me batao", "Showroom ki timing kya hai", "Fortuner ka waiting period kitna hai"]) {
    if (cast) await c.send("Page.startScreencast", { format: "jpeg", quality: 85, everyNthFrame: 1 });
    ix.length = 0; await b.startTracing(p, { categories: ["viz", "benchmark", "cc", "gpu", "toplevel"] });
    const r = await p.evaluate(async (q) => { const t = performance.now(), V = [...document.querySelectorAll("video")], F = [], A = [], on = new Map(); let stop = false;
      for (const v of V) { const f = (n, m) => { F.push([v.dataset.n || "", n, m.presentedFrames, m.mediaTime]); if (!stop) v.requestVideoFrameCallback(f); }; v.requestVideoFrameCallback(f); }
      const d0 = V.map((v) => v.getVideoPlaybackQuality().droppedVideoFrames); __hhAsk(q); let clip = "", l = t;
      while (performance.now() - t < 12000) { await new Promise(requestAnimationFrame); const n = performance.now(); A.push(n - l); l = n; if (/^(a\d|x_)/.test(__hhHG.cur || "")) clip = __hhHG.cur; } stop = true;
      const G = F.filter((f) => f[0] === clip), g = G.slice(1).map((f, i) => [f[1] - G[i][1], f[2] - G[i][2], +(f[3] - G[i][3]).toFixed(2)]);
      const R = __hhHG.R || {}; return { clip, half: R.half, ms: Math.round(R.ms), canvas: (document.querySelector("canvas.hgr.on") || {}).width, marks: (R.log || []).filter((l) => l[1] === "half" || l[1] === "slow").length, over25: A.filter((z) => z > 25).length, frames: G.length, worstVideoGap: Math.round(Math.max(0, ...g.map((z) => z[0]))), videoGapsOver90: g.filter((z) => z[0] > 90).length, skipped: g.filter((z) => z[2] > 0.06).length, dropped: V.map((v, i) => v.getVideoPlaybackQuality().droppedVideoFrames - d0[i]).join("/"), worstTick: Math.round(Math.max(...A.slice(1))) }; }, q);
    const tr = JSON.parse((await b.stopTracing()).toString()).traceEvents, gp = (n) => { const t = tr.filter((e) => e.name === n && (e.ph === "X" || e.ph === "B" || e.ph === "I" || e.ph === "b")).map((e) => e.ts / 1000).sort((a, z) => a - z), g = t.slice(1).map((v, i) => v - t[i]); return t.length > 20 ? `${t.length} in ${((t.at(-1) - t[0]) / 1000).toFixed(1)} s, worst gap ${Math.round(Math.max(...g))} ms, over 90 ms: ${g.filter((z) => z > 90).length}` : `(${t.length})`; };
    const cg = ix.slice(1).map((v, i) => v - ix[i]); console.log(cast ? "WITH screencast" : "no screencast  ", JSON.stringify(r)); for (const n of ["Display::DrawAndSwap", "DirectRenderer::DrawFrame", "SkiaRenderer::SwapBuffers", "Graphics.Pipeline.DrawAndSwap"]) console.log("     ", n, gp(n)); if (cast) console.log("      screencast", ix.length, "pictures, worst gap", Math.round(Math.max(...cg)), "over 90 ms:", cg.filter((z) => z > 90).length);
    if (cast) await c.send("Page.stopScreencast"); await p.waitForFunction(() => !document.body.classList.contains("speaking"), null, { timeout: 25000 }).catch(() => {}); await p.waitForTimeout(1200);
  }
  await x.close();
}
await b.close();
