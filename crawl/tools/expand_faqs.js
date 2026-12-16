// Official FAQ answers that the site shows only after a click (accordions): /faq, /finance, vehicle pages ... The page crawl
// saw the questions alone. Opens each main page, clicks every question, keeps question + the text that appeared.
//   node crawl/tools/expand_faqs.js <pages.jsonl> <out.json>      (polite: one page at a time, 1.5 s apart)
const fs = require('fs'); const { chromium } = require('C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright');
const [,, IN, OUT] = process.argv; const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const seen = new Set(), urls = [];
for (const l of fs.readFileSync(IN, 'utf8').split('\n')) { if (!l.trim()) continue; const p = JSON.parse(l); const u = p.url.replace(/\/$/, '');
  if (String(p.status) !== '200' || /\/blog|\.php|privacy|terms|disclaimer|sitemap/.test(u) || seen.has(u)) continue;
  if ((p.main_text || '').split('\n').some((x) => /\?$/.test(x.trim()))) { seen.add(u); urls.push(u); } }
(async () => {
  const b = await chromium.launch({ headless: true, args: ['--disable-gpu', '--mute-audio'] });
  const c = await b.newContext({ viewport: { width: 1280, height: 900 }, locale: 'en-IN', userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 SiteKBCrawler/1.0 (dealer knowledge-base indexer)' });
  await c.route('**/*', (r) => (['image', 'media', 'font'].includes(r.request().resourceType()) ? r.abort() : r.continue()));
  const p = await c.newPage(), out = [];
  console.log('pages with questions:', urls.length);
  for (const u of urls) {
    try {
      await p.goto(u, { waitUntil: 'domcontentloaded', timeout: 45000 });
      for (let i = 0; i < 40 && /Checking your browser/i.test(await p.title().catch(() => '')); i++) await sleep(500);
      await p.waitForSelector('main, footer', { timeout: 15000 }).catch(() => {}); await sleep(2000);
      const qs = await p.evaluate(() => { const L = []; let n = 0; for (const e of document.querySelectorAll('button, summary, [role=button], h3, h4, div[class*=cursor-pointer]')) { const t = e.innerText.trim().replace(/\s+/g, ' ');
        if (/\?\W*$/.test(t) && t.length > 12 && t.length < 200 && !e.querySelector('button, summary, [role=button]')) { const h = e.closest('button, summary, [role=button], [class*=cursor-pointer]') || e; if (h.dataset.kq) continue; h.dataset.kq = ++n; L.push([n, t.replace(/[^?]*$/, '')]); } } return L; });
      let got = 0;
      for (const [n, q] of qs) {
        const r = await p.evaluate(async (n) => { const e = document.querySelector(`[data-kq="${n}"]`); const M = document.querySelector('main') || document.body; const lines = () => M.innerText.split('\n').map((x) => x.trim()).filter(Boolean);
          const a = lines(); e.click(); await new Promise((r) => setTimeout(r, 650)); const z = lines(); const had = new Map(); for (const x of a) had.set(x, (had.get(x) || 0) + 1);
          const add = z.filter((x) => { const k = had.get(x) || 0; if (k) { had.set(x, k - 1); return false; } return true; });
          let near = ''; let w = e; for (let i = 0; i < 4 && w && !near; i++, w = w.parentElement) { const s = w.innerText.trim().replace(/\s+/g, ' '); const t = e.innerText.trim().replace(/\s+/g, ' '); if (s.length > t.length + 20 && s.length < 1200) near = s.replace(t, '').trim(); }
          return { add: add.join(' ').trim(), near }; }, n);
        const a = (r.add.length > 15 ? r.add : r.near).replace(/\s+/g, ' ').trim();
        if (a.length > 15) { out.push({ question: q, answer: a, url: u, how: r.add.length > 15 ? 'click' : 'visible' }); got++; } else out.push({ question: q, answer: '', url: u, how: 'none' });
      }
      console.log(u.replace('https://www.galaxytoyota.in', '') || '/', qs.length, 'questions,', got, 'answers');
    } catch (e) { console.log('ERR', u, e.message.slice(0, 100)); }
    await sleep(1500);
  }
  fs.writeFileSync(OUT, JSON.stringify({ fetched_at: new Date().toISOString(), items: out }, null, 1)); await b.close();
})();
