// Re-crawl the Galaxy Toyota SERVICE pages (2026-12-05). Same browser setup, extraction (extractInPage) and analysis
// (analyse) as crawl.js — those functions are loaded from crawl.js's own source so the records match pages.jsonl.
// Output: crawl/state/services_fresh.jsonl (one pages.jsonl-shaped record per URL, plus rendered_text = full body text).
//   node D:/galaxy_toyota_bot/crawl/tools/crawl_services.js
const fs = require('fs');
const path = require('path');
const { chromium } = require('C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright');

const OUT = path.resolve(__dirname, '..');
const ORIGIN = 'https://www.galaxytoyota.in';
const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 SiteKBCrawler/1.0 (dealer knowledge-base indexer)';
const DELAY_MS = 1500;
// SVC_FRESH_OUT=<file> writes elsewhere (test runs) instead of the live state/services_fresh.jsonl
const FRESH = process.env.SVC_FRESH_OUT ? path.resolve(process.env.SVC_FRESH_OUT) : path.join(OUT, 'state', 'services_fresh.jsonl');

// reuse crawl.js extraction + analysis
const src = fs.readFileSync(path.join(__dirname, 'crawl.js'), 'utf8');
const a = src.indexOf('function extractInPage()');
const b = src.indexOf('// ---------- fetch one ----------');
if (a < 0 || b < 0) throw new Error('crawl.js markers not found');
const { extractInPage, analyse } = new Function(src.slice(a, b) + '\nreturn { extractInPage, analyse };')();

const PATHS = [
  '/service',
  // canonical category pages (route /service/:id; ids from the site's own service list)
  '/service/scheduled', '/service/express', '/service/repair', '/service/body-paint', '/service/t-gloss',
  '/service/interior', '/service/exterior', '/service/hygiene', '/service/durability', '/service/other', '/service/value-added',
  // long-form aliases (checked: do they render or redirect?)
  '/service/scheduled-maintenance', '/service/express-maintenance', '/service/general-repair', '/general-repair',
  '/service/t-gloss-car-detailing-service', '/service/interior-beautification', '/service/exterior-beautification',
  '/service/durability-safety-products', '/service/other-services', '/service/value-added-services',
  '/service-packages', '/serviceoffer',
  // detail pages of the "extra-service" route (Smiles Annual Maintenance; finance is the other value-added entry)
  '/extra-service/smiles', '/extra-service/finance',
];

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const browser = await chromium.launch({ headless: true, args: ['--disable-gpu', '--disable-extensions', '--mute-audio', '--blink-settings=imagesEnabled=false'] });
  const ctx = await browser.newContext({ userAgent: UA, viewport: { width: 1280, height: 900 }, locale: 'en-IN' });
  await ctx.route('**/*', (route) => {
    const r = route.request(); const t = r.resourceType();
    if (['image', 'media', 'font'].includes(t)) return route.abort();
    let h = ''; try { h = new URL(r.url()).hostname; } catch {}
    if (h && !/(^|\.)galaxytoyota\.in$/.test(h)) return route.abort();
    return route.continue();
  });
  const page = await ctx.newPage();
  let lastDoc = null;
  page.on('response', (r) => { const q = r.request(); if (q.isNavigationRequest() && q.frame() === page.mainFrame()) lastDoc = { status: r.status(), url: r.url(), headers: r.headers() }; });
  fs.writeFileSync(FRESH, '');
  for (const p of PATHS) {
    const url = ORIGIN + p;
    let rec = null;
    for (let attempt = 0; attempt < 3 && !rec; attempt++) {
      try {
        await sleep(attempt ? 4000 * attempt : DELAY_MS);
        lastDoc = null;
        await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 45000 });
        for (let i = 0; i < 40; i++) { if (!/Checking your browser/i.test(await page.title().catch(() => ''))) break; await sleep(500); }
        await page.waitForSelector('main, article, #content, footer', { timeout: 15000 }).catch(() => {});
        let prev = -1;
        for (let i = 0; i < 15; i++) { const n = await page.evaluate(() => (document.body ? document.body.innerText.length : 0)).catch(() => 0); if (n > 0 && n === prev) break; prev = n; await sleep(800); }
        await sleep(800);
        const d = await page.evaluate(extractInPage);
        const rendered = await page.evaluate(() => document.body.innerText);
        const finalUrl = page.url().replace(/\/$/, '') || ORIGIN;
        const internal = [...new Set(d.links.map((l) => l.href).filter((h) => /galaxytoyota\.in/.test(h)).map((h) => h.split('#')[0].replace(/\/$/, '')))];
        const an = analyse(d.h1.join('\n') + '\n' + d.main_text);
        const status = d.soft404 ? 404 : (lastDoc ? lastDoc.status : 200);
        rec = {
          url, final_url: finalUrl, status, soft_404: d.soft404, note: finalUrl !== url ? `client-side redirect to ${finalUrl}` : null, source: 'service-recrawl-20261205',
          fetched_at: new Date().toISOString(), render: 'spa (JS-rendered React, needs browser)',
          title: d.title, meta_description: d.meta_description, canonical: d.canonical, robots_meta: d.robots_meta,
          h1: d.h1, h2: d.h2, h3: d.h3, main_text: d.main_text, main_text_chars: d.main_text.length,
          prices: an.prices, offer_lines: an.offers, dates_found: an.dates_found, page_date: d.modified || d.published || (d.time_elements[0] || null),
          published: d.published || null, phones: an.phones, emails: an.emails, timings: an.timings, addresses: an.addresses,
          forms: d.forms, images_count: d.images_count, outgoing_internal_links: internal, external_links: [],
          last_modified: (lastDoc && lastDoc.headers['last-modified']) || null, sitemap_lastmod: null, jsonld: d.jsonld,
          rendered_text: rendered,
        };
      } catch (e) { console.log('retry', attempt + 1, p, e.message.split('\n')[0]); }
    }
    if (!rec) rec = { url, final_url: null, status: 'error', fetched_at: new Date().toISOString(), source: 'service-recrawl-20261205' };
    fs.appendFileSync(FRESH, JSON.stringify(rec) + '\n');
    console.log(rec.status, p, '->', (rec.final_url || '').replace(ORIGIN, ''), 'chars', rec.main_text_chars || 0, '|', (rec.title || '').slice(0, 70));
  }
  await browser.close();
})();
