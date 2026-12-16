// Probe: load /service, fetch the SPA's JS bundles in-page and save them; print service-related route strings.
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
  const ctx = await browser.newContext({ userAgent: UA, locale: 'en-IN' });
  const page = await ctx.newPage();
  const scripts = new Set();
  page.on('response', (r) => { const u = r.url(); if (/\.m?js(\?|$)/.test(u) && /galaxytoyota\.in/.test(u)) scripts.add(u); });
  await page.goto(ORIGIN + '/service', { waitUntil: 'domcontentloaded', timeout: 45000 });
  for (let i = 0; i < 40; i++) { if (!/Checking your browser/i.test(await page.title().catch(() => ''))) break; await sleep(500); }
  await sleep(5000);
  for (const u of scripts) {
    const body = await page.evaluate(async (x) => (await fetch(x)).text(), u);
    const name = 'bundle_' + u.split('/').pop().replace(/[^a-z0-9._-]+/gi, '_');
    fs.writeFileSync(path.join(OUT, name), body);
    console.log(u, body.length);
  }
  await browser.close();
})();
