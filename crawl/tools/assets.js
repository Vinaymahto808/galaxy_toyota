// Mirror the site's static assets (CSS, JS chunks, fonts, logos, favicon, model/banner images) into
// D:/galaxy_toyota_bot/crawl/site_assets/ keeping the same URL paths (site_assets/assets/index-XXXX.css ...).
// Why: the live CDN blocks cross-site loads (ERR_BLOCKED_BY_ORB), so the bot's mirror needs local copies.
// Uses one Playwright tab (passes the CDN browser check) and fetch() from inside it. Skips videos. Caps: 15 MB each, 300 MB total.
// Resumable: files already on disk are skipped. Run: node D:/galaxy_toyota_bot/crawl/tools/assets.js
const fs = require('fs');
const path = require('path');
const { chromium } = require('C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright');
const OUT = process.env.CRAWL_OUT ? path.resolve(process.env.CRAWL_OUT) : path.resolve(__dirname, '..'); // CRAWL_OUT=<dir>: scratch output (tests)
const DEST = path.join(OUT, 'site_assets');
const ORIGIN = 'https://www.galaxytoyota.in';
const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 SiteKBCrawler/1.0 (dealer knowledge-base indexer)';
const MAX_EACH = 15 * 1048576, MAX_TOTAL = 300 * 1048576;
const VIDEO = /\.(mp4|webm|mov|m4v|avi|mkv|m3u8|ts)$/i;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const queue = []; const seen = new Set();
function add(p, from) {
  if (!p || typeof p !== 'string') return;
  let u; try { u = new URL(p.trim(), ORIGIN + '/'); } catch { return; }
  if (!/galaxytoyota\.in$/.test(u.hostname)) return;
  const pathname = decodeURIComponent(u.pathname);
  if (VIDEO.test(pathname) || /\.pdf$/i.test(pathname)) return; // PDFs are in crawl/pdfs
  if (!/^\/(assets|uploads)\//.test(pathname) && !/^\/[^/]+\.(ico|png|svg|webmanifest|jpg|webp)$/i.test(pathname)) return;
  const key = u.pathname; if (seen.has(key)) return; seen.add(key);
  queue.push({ url: ORIGIN + u.pathname, path: pathname, from });
}
const ASSET_STR = /["'`(]\s*(\/?(?:assets|uploads)\/[^"'`)\s?#]+\.(?:css|js|mjs|woff2?|ttf|otf|eot|png|jpe?g|webp|avif|gif|svg|ico|json|webmanifest))/gi;

(async () => {
  fs.mkdirSync(DEST, { recursive: true });
  // seeds from the API JSON already captured by crawl.js
  const api = path.join(OUT, 'api');
  const walk = (o, f) => { if (typeof o === 'string') { if (/^\/?(assets|uploads)\//.test(o)) add(o, f); } else if (o && typeof o === 'object') for (const v of Object.values(o)) walk(v, f); };
  for (const f of fs.readdirSync(api)) { try { walk(JSON.parse(fs.readFileSync(path.join(api, f), 'utf8')), 'api/' + f); } catch {} }

  const b = await chromium.launch({ headless: true, args: ['--disable-gpu', '--disable-dev-shm-usage', '--blink-settings=imagesEnabled=false'] });
  const ctx = await b.newContext({ userAgent: UA });
  const page = await ctx.newPage();
  await page.goto(ORIGIN + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
  for (let i = 0; i < 40 && /Checking your browser/i.test(await page.title()); i++) await sleep(500);
  await sleep(4000);
  // seeds from the live home + main-page DOM (stylesheets, scripts, icons, imgs, inline background urls)
  const mainPages = ['/', '/locations', '/offers', '/price-list', '/service', '/u-trust', '/about', '/vehicle/fortuner'].slice(0, +(process.env.MAX_ASSET_PAGES || 8));
  const MAX_ASSETS = +(process.env.MAX_ASSETS || 1e9); let fetched = 0; // MAX_ASSETS=N: download at most N new files (tests)
  for (const mp of mainPages) {
    if (mp !== '/') { await sleep(1500); await page.goto(ORIGIN + mp, { waitUntil: 'domcontentloaded', timeout: 60000 }).catch(() => {}); await sleep(4000); }
    const refs = await page.evaluate(() => {
      const r = [];
      document.querySelectorAll('link[href]').forEach((l) => r.push(l.getAttribute('href')));
      document.querySelectorAll('script[src]').forEach((s) => r.push(s.getAttribute('src')));
      document.querySelectorAll('img').forEach((i) => { r.push(i.getAttribute('src')); (i.getAttribute('srcset') || '').split(',').forEach((x) => r.push(x.trim().split(' ')[0])); });
      document.querySelectorAll('source[srcset]').forEach((s) => s.getAttribute('srcset').split(',').forEach((x) => r.push(x.trim().split(' ')[0])));
      document.querySelectorAll('[style*="url("]').forEach((e) => { const m = e.getAttribute('style').match(/url\(["']?([^"')]+)/g) || []; m.forEach((x) => r.push(x.replace(/url\(["']?/, ''))); });
      return r.filter(Boolean);
    }).catch(() => []);
    refs.forEach((x) => add(x, mp));
  }
  add('/favicon.ico', 'default'); add('/favicon.png', 'default'); add('/favicon.svg', 'default');

  const manifest = []; let total = 0;
  const mfFile = path.join(OUT, 'site_assets.jsonl');
  for (let i = 0; i < queue.length; i++) {
    const it = queue[i];
    const file = path.join(DEST, ...it.path.split('/').filter(Boolean));
    if (fs.existsSync(file)) {
      const sz = fs.statSync(file).size; total += sz;
      if (/\.(css|js|mjs)$/i.test(file)) { const t = fs.readFileSync(file, 'utf8'); for (const m of t.matchAll(ASSET_STR)) add(m[1], it.path); for (const m of t.matchAll(/url\(\s*["']?([^"')]+)["']?\s*\)/g)) add(new URL(m[1], it.url).pathname, it.path); }
      manifest.push({ url: it.url, file: path.relative(OUT, file).replace(/\\/g, '/'), bytes: sz, from: it.from, status: 'cached' }); continue;
    }
    if (fetched >= MAX_ASSETS) { manifest.push({ url: it.url, from: it.from, status: 'not fetched (MAX_ASSETS)' }); continue; }
    fetched++; await sleep(350);
    const r = await page.evaluate(async (u) => {
      try { const res = await fetch(u, { credentials: 'include' }); const ct = res.headers.get('content-type') || ''; if (!res.ok) return { s: res.status, ct };
        const buf = new Uint8Array(await res.arrayBuffer()); window.__a = buf; return { s: res.status, ct, n: buf.length }; } catch (e) { return { s: 0, err: String(e) }; }
    }, it.url);
    if (r.s !== 200 || /text\/html/i.test(r.ct || '')) { manifest.push({ url: it.url, from: it.from, status: r.s === 200 ? 'html (SPA fallback - asset missing)' : 'HTTP ' + r.s + (r.err || '') }); continue; }
    if (r.n > MAX_EACH || total + r.n > MAX_TOTAL || /^video\//i.test(r.ct)) { manifest.push({ url: it.url, from: it.from, bytes: r.n, status: 'skipped (size cap or video)' }); continue; }
    fs.mkdirSync(path.dirname(file), { recursive: true });
    const fd = fs.openSync(file, 'w');
    for (let off = 0; off < r.n; off += 1 << 20) {
      const b64 = await page.evaluate(([o, n]) => { const a = window.__a.subarray(o, o + n); let s = ''; for (let i = 0; i < a.length; i += 0x8000) s += String.fromCharCode.apply(null, a.subarray(i, i + 0x8000)); return btoa(s); }, [off, 1 << 20]);
      fs.writeSync(fd, Buffer.from(b64, 'base64'));
    }
    fs.closeSync(fd); await page.evaluate(() => { window.__a = null; });
    total += r.n;
    manifest.push({ url: it.url, file: path.relative(OUT, file).replace(/\\/g, '/'), bytes: r.n, content_type: r.ct, from: it.from, status: 'ok' });
    // follow references inside CSS/JS (chunks, fonts, images)
    if (/\.(css|js|mjs)$/i.test(file)) {
      const t = fs.readFileSync(file, 'utf8');
      for (const m of t.matchAll(ASSET_STR)) add(m[1], it.path);
      for (const m of t.matchAll(/url\(\s*["']?([^"')]+)["']?\s*\)/g)) if (!/^data:/.test(m[1])) add(new URL(m[1], it.url).pathname, it.path);
      if (/\.m?js$/i.test(file)) for (const m of t.matchAll(/["'`]\.?\/?([A-Za-z0-9_-]+-[A-Za-z0-9_-]{6,}\.(?:js|css))["'`]/g)) add('/assets/' + m[1], it.path);
    }
    if (i % 25 === 0) console.log(i, '/', queue.length, (total / 1048576).toFixed(1) + ' MB', it.path);
  }
  fs.writeFileSync(mfFile, manifest.map((m) => JSON.stringify(m)).join('\n') + '\n');
  const ok = manifest.filter((m) => m.file);
  console.log('done', ok.length, 'files,', (total / 1048576).toFixed(1), 'MB; failed/skipped', manifest.length - ok.length);
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
