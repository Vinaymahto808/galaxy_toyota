// Probe: render a few service URLs, dump final URL, body text, links, buttons, and any /api/ JSON responses.
// node D:/galaxy_toyota_bot/crawl/tools/probe_services.js <path> [<path> ...]
const fs = require('fs');
const path = require('path');
const { chromium } = require('C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright');
const ORIGIN = 'https://www.galaxytoyota.in';
const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 SiteKBCrawler/1.0 (dealer knowledge-base indexer)';
const OUT = process.env.SVC_PROBE_OUT ? path.resolve(process.env.SVC_PROBE_OUT) : path.resolve(__dirname, '..', 'state', 'svc_probe'); // env override for test runs
fs.mkdirSync(OUT, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ userAgent: UA, viewport: { width: 1280, height: 900 }, locale: 'en-IN' });
  await ctx.route('**/*', (route) => {
    const r = route.request(); const t = r.resourceType();
    if (['image', 'media', 'font'].includes(t)) return route.abort();
    let h = ''; try { h = new URL(r.url()).hostname; } catch {}
    if (h && !/galaxytoyota\.in$/.test(h)) return route.abort();
    return route.continue();
  });
  const page = await ctx.newPage();
  const api = [];
  page.on('response', async (r) => {
    const u = r.url();
    if (/\/api\//.test(u)) { try { api.push({ u, s: r.status(), body: (await r.text()).slice(0, 200000) }); } catch {} }
  });
  for (const p of process.argv.slice(2)) {
    // Git Bash rewrites "/service" to "C:/Program Files/Git/service" -> would fetch a bogus host; run with MSYS_NO_PATHCONV=1
    if (!p.startsWith('/')) { console.log('skip', p, '(path must start with "/"; in Git Bash set MSYS_NO_PATHCONV=1)'); continue; }
    api.length = 0;
    let st = 0;
    try { const resp = await page.goto(ORIGIN + p, { waitUntil: 'domcontentloaded', timeout: 45000 }); st = resp ? resp.status() : 0; } catch (e) { console.log('nav err', e.message.split('\n')[0]); }
    for (let i = 0; i < 40; i++) { if (!/Checking your browser/i.test(await page.title().catch(() => ''))) break; await sleep(500); }
    let prev = -1;
    for (let i = 0; i < 15; i++) { const n = await page.evaluate(() => document.body ? document.body.innerText.length : 0).catch(() => 0); if (n > 0 && n === prev) break; prev = n; await sleep(800); }
    const d = await page.evaluate(() => ({
      title: document.title, url: location.href,
      text: document.body.innerText,
      links: [...document.querySelectorAll('a[href]')].map((a) => [a.innerText.trim().slice(0, 60), a.getAttribute('href')]).filter((x) => /service|detail|package|offer/i.test(x[1] + x[0])),
      buttons: [...document.querySelectorAll('button')].map((b) => b.innerText.trim().slice(0, 60)).filter(Boolean),
    }));
    const name = p.replace(/[^a-z0-9]+/gi, '_');
    fs.writeFileSync(path.join(OUT, name + '.json'), JSON.stringify({ status: st, ...d, api: api.map((a) => ({ u: a.u, s: a.s, len: a.body.length })) }, null, 1));
    for (const a of api) fs.writeFileSync(path.join(OUT, 'api_' + a.u.replace(/^.*\/api\//, '').replace(/[^a-z0-9._-]+/gi, '_').slice(0, 100) + '.txt'), a.body);
    console.log(p, '->', d.url, st, 'text', d.text.length, 'links', d.links.length, 'api', api.map((a) => a.u.replace(ORIGIN, '')).join(','));
    await sleep(1500);
  }
  await browser.close();
})();
