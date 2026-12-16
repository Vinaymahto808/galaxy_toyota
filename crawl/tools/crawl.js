// Galaxy Toyota site crawler (resumable, one browser page, polite).
// Run:  node D:/galaxy_toyota_bot/crawl/tools/crawl.js
// Why a browser: www.galaxytoyota.in sits behind a hosting-CDN JS check ("Checking your browser")
// that returns 403 to plain HTTP clients, and the main site is a React SPA (content comes from /api/*.php).
// Playwright is loaded read-only from the ACR project's node_modules.
const fs = require('fs');
const path = require('path');
const NM = 'C:/Users/Galaxy/Desktop/acr/kb/node_modules/';
const { chromium } = require(NM + 'playwright');

const OUT = process.env.CRAWL_OUT ? path.resolve(process.env.CRAWL_OUT) : path.resolve(__dirname, '..'); // CRAWL_OUT=<dir>: scratch output (tests)
const HOST = 'www.galaxytoyota.in';
const ORIGIN = 'https://' + HOST;
const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 SiteKBCrawler/1.0 (dealer knowledge-base indexer)';
const DELAY_MS = Math.max(1500, +(process.env.DELAY_MS || 1500)); // between page fetches (never below 1.5 s)
const PAGE_RECYCLE = 15;         // new tab every N pages
const BROWSER_RECYCLE = 60;      // new browser every N pages
const MAX_PAGES = +(process.env.MAX_PAGES || 1500);
const PAGES_FILE = path.join(OUT, 'pages.jsonl');
const STATE_DIR = path.join(OUT, 'state');
const API_DIR = path.join(OUT, 'api');
fs.mkdirSync(STATE_DIR, { recursive: true });
fs.mkdirSync(API_DIR, { recursive: true });

const TRACKING = /^(utm_|gclid|fbclid|gbraid|wbraid|msclkid|mc_|_ga|_gl|ref$|srsltid|igshid)/i;
const SKIP_PATH = /^\/(blog\/)?(wp-admin|wp-json|wp-login|xmlrpc|wp-includes|wp-content|feed|comments\/feed|hcdn-cgi|cdn-cgi|api\/)|\/feed\/?$|\/embed\/?$|\/amp\/?$/i;
const ASSET_EXT = /\.(css|js|mjs|png|jpe?g|gif|webp|svg|ico|woff2?|ttf|eot|mp4|webm|mp3|json|xml|txt|zip)$/i;

function normalize(raw, base) {
  let u;
  try { u = new URL(raw, base || ORIGIN); } catch { return null; }
  if (!/^https?:$/.test(u.protocol)) return null;
  const h = u.hostname.toLowerCase();
  if (h !== HOST && h !== 'galaxytoyota.in') return null;
  u.protocol = 'https:'; u.hostname = HOST; u.port = ''; u.hash = '';
  // drop tracking params; drop all query on SPA/blog content (no query-driven pages found)
  const keep = [];
  for (const [k, v] of u.searchParams) if (!TRACKING.test(k)) keep.push([k, v]);
  u.search = '';
  let p = u.pathname.replace(/\/{2,}/g, '/');
  if (/\.pdf$/i.test(p)) return { url: ORIGIN + p, kind: 'pdf', droppedQuery: keep.length > 0 };
  if (SKIP_PATH.test(p)) return null;
  if (ASSET_EXT.test(p)) return null;
  if (p.startsWith('/blog')) { if (!p.endsWith('/')) p += '/'; }
  else if (p.length > 1) p = p.replace(/\/+$/, '');
  // WordPress pagination of archives: keep (lists posts) but mark
  return { url: ORIGIN + p, kind: 'page', droppedQuery: keep.length > 0 };
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (...a) => { const s = new Date().toISOString().slice(11, 19) + ' ' + a.join(' '); console.log(s); fs.appendFileSync(path.join(STATE_DIR, 'crawl.log'), s + '\n'); };

// ---------- state ----------
const done = new Map();        // url -> status
if (fs.existsSync(PAGES_FILE)) {
  for (const line of fs.readFileSync(PAGES_FILE, 'utf8').split('\n')) {
    if (!line.trim()) continue;
    try { const j = JSON.parse(line); if (j.status === 'error' && process.env.RETRY_ERRORS) done.delete(j.url); else done.set(j.url, j.status); } catch {}
  }
}
const statePath = path.join(STATE_DIR, 'frontier.json');
let st = { queue: [], seen: {}, pdfs: {}, sources: {}, errors: {}, robots: null, sitemaps: [], apiSeen: {} };
if (fs.existsSync(statePath)) st = Object.assign(st, JSON.parse(fs.readFileSync(statePath, 'utf8')));
const saveState = () => fs.writeFileSync(statePath, JSON.stringify(st));

function enqueue(raw, from, source) {
  const n = normalize(raw, from);
  if (!n) return;
  if (n.kind === 'pdf') {
    if (!st.pdfs[n.url]) st.pdfs[n.url] = { url: n.url, linked_from: [] };
    if (from && !st.pdfs[n.url].linked_from.includes(from) && st.pdfs[n.url].linked_from.length < 20) st.pdfs[n.url].linked_from.push(from);
    return;
  }
  if (robotsBlocked(new URL(n.url).pathname)) { st.errors[n.url] = 'blocked by robots.txt'; return; }
  if (/^\/blog\/(.+\/)?page\/\d+\/$|^\/blog\/author\/|^\/blog\/\d{4}\/(\d{2}\/)?$|^\/blog\/tag\/.+\/page\//.test(new URL(n.url).pathname)) {
    st.archives = st.archives || {}; st.archives[n.url] = true; return; // WP pagination/author/date archives: listed, not fetched
  }
  if (!st.seen[n.url]) {
    st.seen[n.url] = true; st.sources[n.url] = source || 'link';
    if (!done.has(n.url)) st.queue.push(n.url);
  }
}

let disallow = [];
function robotsBlocked(p) { return disallow.some((d) => d && p.startsWith(d)); }
function parseRobots(txt) {
  const rules = []; let applies = false;
  for (const raw of txt.split(/\r?\n/)) {
    const line = raw.replace(/#.*/, '').trim(); if (!line) continue;
    const [k, ...rest] = line.split(':'); const v = rest.join(':').trim();
    if (/^user-agent$/i.test(k)) applies = v === '*';
    else if (applies && /^disallow$/i.test(k) && v) rules.push(v);
  }
  return rules;
}

function progress(note) {
  const statuses = {}; for (const s of done.values()) statuses[s] = (statuses[s] || 0) + 1;
  const md = `# Crawl progress — galaxytoyota.in\n\nUpdated: ${new Date().toISOString()}\n\nLast milestone: ${note}\n\n` +
    `- URLs discovered (pages): ${Object.keys(st.seen).length}\n- Pages fetched (in pages.jsonl): ${done.size}\n- Queue remaining: ${st.queue.length}\n` +
    `- Status counts: ${JSON.stringify(statuses)}\n- PDFs discovered: ${Object.keys(st.pdfs).length}\n- API JSON captured: ${Object.keys(st.apiSeen).length}\n` +
    `- Errors: ${Object.keys(st.errors).length}\n\n## Resume\n\nRe-run \`node D:/galaxy_toyota_bot/crawl/tools/crawl.js\` — it reads pages.jsonl + state/frontier.json and skips fetched URLs.\n` +
    `Then \`node D:/galaxy_toyota_bot/crawl/tools/pdfs.js\` (brochures) and \`node D:/galaxy_toyota_bot/crawl/tools/build.js\` (urls.txt, sitemap_tree.md, page_topics.json, CRAWL_README.md).\n`;
  fs.writeFileSync(path.join(OUT, 'PROGRESS.md'), md);
}

// ---------- browser ----------
let browser, ctx, page, pagesOnTab = 0, pagesOnBrowser = 0;
let lastDoc = null;
async function openBrowser() {
  browser = await chromium.launch({ headless: true, args: ['--disable-gpu', '--disable-dev-shm-usage', '--disable-extensions', '--mute-audio', '--renderer-process-limit=1', '--js-flags=--max-old-space-size=192', '--blink-settings=imagesEnabled=false'] });
  ctx = await browser.newContext({ userAgent: UA, viewport: { width: 1280, height: 900 }, acceptDownloads: true, locale: 'en-IN' });
  await ctx.route('**/*', (route) => {
    const r = route.request(); const t = r.resourceType(); const u = r.url();
    if (['image', 'media', 'font'].includes(t)) return route.abort();
    let h = ''; try { h = new URL(u).hostname; } catch {}
    if (h && h !== HOST && h !== 'galaxytoyota.in') return route.abort(); // analytics, maps, fonts, chat widgets
    return route.continue();
  });
  pagesOnBrowser = 0;
  await newTab();
}
async function newTab() {
  if (page) await page.close().catch(() => {});
  page = await ctx.newPage();
  pagesOnTab = 0;
  page.on('response', async (r) => {
    try {
      const req = r.request();
      if (req.isNavigationRequest() && req.frame() === page.mainFrame()) lastDoc = { status: r.status(), url: r.url(), headers: r.headers() };
      const u = r.url();
      if (u.startsWith(ORIGIN + '/api/') && r.status() === 200 && !st.apiSeen[u]) {
        const body = await r.text();
        st.apiSeen[u] = true;
        const name = u.slice((ORIGIN + '/api/').length).replace(/[^a-z0-9._-]+/gi, '_').slice(0, 120);
        fs.writeFileSync(path.join(API_DIR, name + (name.endsWith('.json') ? '' : '.json')), body);
      }
    } catch {}
  });
}
async function closeBrowser() { try { await browser.close(); } catch {} browser = ctx = page = null; }

async function waitPastChallenge() {
  for (let i = 0; i < 40; i++) {
    const t = await page.title().catch(() => '');
    if (!/Checking your browser/i.test(t)) return true;
    await sleep(500);
  }
  return false;
}

// ---------- extraction (runs in page) ----------
function extractInPage() {
  const abs = (h) => { try { return new URL(h, location.href).href; } catch { return null; } };
  const meta = (sel) => { const m = document.querySelector(sel); return m ? (m.getAttribute('content') || '').trim() : ''; };
  const txt = (el) => (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
  const isWP = !!document.querySelector('meta[name="generator"][content*="WordPress"], link[href*="wp-content"], body.wp-theme, body[class*="wp-"]') || location.pathname.startsWith('/blog');

  // root for main content
  let root = null;
  if (isWP) root = document.querySelector('article .entry-content, .entry-content, article') || document.querySelector('main, #primary, #content');
  if (!root) root = document.querySelector('main') || document.body;
  const clone = root.cloneNode(true);
  clone.querySelectorAll('script,style,noscript,svg,iframe,template,header,footer,nav,[role=navigation],.sidebar,#secondary,aside.widget-area,.widget-area,.sharedaddy,.comments-area,#comments,.post-navigation,.nav-links,.breadcrumbs').forEach((e) => e.remove());

  // text serializer that keeps hidden tab/accordion content and block line breaks
  const BLOCK = /^(ADDRESS|ARTICLE|ASIDE|BLOCKQUOTE|DD|DIV|DL|DT|FIELDSET|FIGCAPTION|FIGURE|FORM|H1|H2|H3|H4|H5|H6|HR|LI|MAIN|OL|P|PRE|SECTION|TABLE|TR|UL|BR|TD|TH|BUTTON|LABEL|OPTION|SUMMARY|DETAILS)$/;
  const parts = [];
  (function walk(n) {
    if (n.nodeType === 3) { const v = n.nodeValue.replace(/\s+/g, ' '); if (v.trim()) parts.push(v); return; }
    if (n.nodeType !== 1) return;
    const tag = n.tagName;
    if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return;
    const b = BLOCK.test(tag);
    if (b) parts.push('\n');
    if (tag === 'TD' || tag === 'TH') parts.push(' | ');
    for (const c of n.childNodes) walk(c);
    if (b) parts.push('\n');
  })(clone);
  const lines = parts.join('').split('\n').map((l) => l.replace(/\s+/g, ' ').replace(/^\s*\|\s*/, '').trim()).filter(Boolean);
  const seenL = new Set(); const out = [];
  for (const l of lines) { const k = l.toLowerCase(); if (l.length > 3 && seenL.has(k)) continue; seenL.add(k); out.push(l); }
  const mainText = out.join('\n');

  // skip only the SITE header/footer/nav: WordPress puts the post title <h1> in <header class="entry-header"> inside <article>
  // (948 of 955 blog posts had h1=[] on 2026-12-03)
  const siteChrome = (h) => { if (h.closest('footer,nav,[role=navigation]')) return true; const hd = h.closest('header'); return !!hd && !hd.closest('article,main') && !/entry|page-header|post-header|archive-header/i.test(hd.className || ''); };
  const headings = (tag) => [...document.querySelectorAll(tag)].filter((h) => !siteChrome(h)).map(txt).filter(Boolean).slice(0, 80);

  // forms (real <form> and form-like groups of inputs)
  const fieldInfo = (f) => ({ tag: f.tagName.toLowerCase(), type: f.getAttribute('type') || (f.tagName === 'SELECT' ? 'select' : f.tagName === 'TEXTAREA' ? 'textarea' : 'text'), name: f.getAttribute('name') || f.id || '', placeholder: f.getAttribute('placeholder') || '', label: (f.labels && f.labels[0] ? txt(f.labels[0]) : (f.getAttribute('aria-label') || '')).slice(0, 80), required: f.required || false, options: f.tagName === 'SELECT' ? [...f.options].map((o) => o.text.trim()).filter(Boolean).slice(0, 40) : undefined });
  const forms = []; const used = new Set();
  const formTitle = (el) => {
    let e = el; for (let i = 0; i < 6 && e; i++, e = e.parentElement) { const h = e.querySelector('h1,h2,h3,h4'); if (h && txt(h)) return txt(h).slice(0, 100); }
    return '';
  };
  document.querySelectorAll('form').forEach((f) => {
    const fields = [...f.querySelectorAll('input,select,textarea')].filter((x) => !['hidden', 'submit', 'button'].includes((x.getAttribute('type') || '').toLowerCase()));
    fields.forEach((x) => used.add(x));
    const btn = f.querySelector('button[type=submit],input[type=submit],button');
    forms.push({ title: formTitle(f), action: f.getAttribute('action') ? abs(f.getAttribute('action')) : '', method: (f.getAttribute('method') || 'get').toLowerCase(), submit: btn ? (txt(btn) || btn.value || '') : '', in_footer: !!f.closest('footer'), fields: fields.map(fieldInfo) });
  });
  const loose = [...document.querySelectorAll('input,select,textarea')].filter((x) => !used.has(x) && !x.closest('form') && !['hidden', 'submit', 'button', 'search'].includes((x.getAttribute('type') || '').toLowerCase()));
  if (loose.length) {
    // group by nearest common container
    const groups = new Map();
    loose.forEach((x) => { let c = x.parentElement; for (let i = 0; i < 4 && c && c.parentElement; i++) c = c.parentElement; const arr = groups.get(c) || []; arr.push(x); groups.set(c, arr); });
    for (const [c, arr] of groups) { const btn = c.querySelector('button'); forms.push({ title: formTitle(c), action: '', method: 'js', submit: btn ? txt(btn) : '', in_footer: !!c.closest('footer'), fields: arr.map(fieldInfo) }); }
  }

  const links = []; const linkSet = new Set();
  document.querySelectorAll('a[href]').forEach((a) => { const h = abs(a.getAttribute('href')); if (h && !linkSet.has(h)) { linkSet.add(h); links.push({ href: h, text: txt(a).slice(0, 100) }); } });

  const timeEls = [...document.querySelectorAll('time[datetime]')].map((t) => t.getAttribute('datetime')).slice(0, 5);
  const ld = [...document.querySelectorAll('script[type="application/ld+json"]')].map((s) => s.textContent).slice(0, 10);
  const bodyText = document.body ? (document.body.innerText || document.body.textContent || '') : '';
  return {
    title: document.title, meta_description: meta('meta[name="description"]'), canonical: (document.querySelector('link[rel=canonical]') || {}).href || '',
    robots_meta: meta('meta[name="robots"]'), og_title: meta('meta[property="og:title"]'),
    published: meta('meta[property="article:published_time"]'), modified: meta('meta[property="article:modified_time"]') || meta('meta[property="og:updated_time"]'),
    time_elements: timeEls, h1: headings('h1'), h2: headings('h2'), h3: headings('h3').slice(0, 40),
    main_text: mainText, body_text_len: bodyText.length, is_wordpress: isWP,
    soft404: /ERROR 404\s*\n?\s*Page Not Found/i.test(bodyText) || /Page not found/i.test(document.title),
    images_count: document.querySelectorAll('img').length, forms, links, jsonld: ld,
  };
}

// ---------- post-extraction helpers (node) ----------
const PRICE_RE = /(?:₹\s?|\bRs\.?\s?|\bINR\s?)\d[\d,]*(?:\.\d+)?(?:\s?(?:lakh|lakhs|lac|crore|cr|L)\b)?\*?|\b\d+(?:\.\d+)?\s?(?:lakh|lakhs|lac|crore)\b\*?/gi;
const OFFER_RE = /(offer|discount|cashback|benefit|exchange bonus|loyalty|corporate|free|save|off\b|emi|interest rate|roi|down ?payment|valid till|valid upto|valid until|scheme)/i;
const DATE_RE = /\b(\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?,?\s+\d{4}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s+\d{4}|\d{1,2}[\/.-]\d{1,2}[\/.-]\d{2,4}|\d{4}-\d{2}-\d{2})\b/gi;
const PHONE_RE = /(?:\+91[\s-]?|0)?[6-9]\d{9}\b|(?:\+91[\s-]?|0)11[\s-]?\d{4}[\s-]?\d{4}|1800[\s-]?\d{3}[\s-]?\d{4}/g;
const TIME_RE = /\b\d{1,2}[:.]\d{2}\s?(?:AM|PM|am|pm)\s?(?:–|-|to)\s?\d{1,2}[:.]\d{2}\s?(?:AM|PM|am|pm)(?:\s?\([^)]{0,40}\))?/g;
const PIN_RE = /\b(?:delhi|new delhi|noida|gurugram|gurgaon|haryana|uttar pradesh)?[^\n]{0,80}\b1[1-2]\d{4}\b/gi;
const EMAIL_RE = /[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}/gi;

function ctxSnip(text, idx, len, w = 140) { return text.slice(Math.max(0, idx - w), Math.min(text.length, idx + len + w)).replace(/\s+/g, ' ').trim(); }
function analyse(text) {
  const prices = []; const seenP = new Set();
  for (const m of text.matchAll(PRICE_RE)) {
    const raw = m[0].trim();
    const c = ctxSnip(text, m.index, raw.length); const key = raw + '|' + c.slice(0, 60); if (seenP.has(key)) continue; seenP.add(key);
    prices.push({ value: raw, context: c, looks_like_offer: OFFER_RE.test(c) });
    if (prices.length >= 120) break;
  }
  const offers = [];
  text.split('\n').forEach((l, i, arr) => { if (/(offer|discount|cashback|benefit|bonus|scheme|valid till|valid upto|save up to)/i.test(l) && l.length < 400) { const c = [arr[i - 1], l, arr[i + 1]].filter(Boolean).join(' / '); if (!offers.includes(c)) offers.push(c); } });
  const dates = [...new Set([...text.matchAll(DATE_RE)].map((m) => m[0]))].slice(0, 30);
  const phones = [...new Set([...text.matchAll(PHONE_RE)].map((m) => m[0].replace(/[\s-]/g, '')))].slice(0, 60);
  const timings = [...new Set([...text.matchAll(TIME_RE)].map((m) => m[0]))].slice(0, 40);
  const addresses = [...new Set([...text.matchAll(PIN_RE)].map((m) => m[0].trim()))].filter((a) => a.length > 8).slice(0, 40);
  const emails = [...new Set([...text.matchAll(EMAIL_RE)].map((m) => m[0]))].slice(0, 20);
  return { prices, offers: offers.slice(0, 60), dates_found: dates, phones, timings, addresses, emails };
}

// ---------- fetch one ----------
async function fetchPage(url) {
  if (new URL(url).pathname.startsWith('/blog/')) {
    // WordPress blog is server-rendered: fetch HTML from inside the page (same origin, CDN cookie) and parse with DOMParser
    if (!page.url().startsWith(ORIGIN)) { await page.goto(ORIGIN + '/robots.txt', { waitUntil: 'domcontentloaded', timeout: 45000 }); await waitPastChallenge(); }
    const r = await page.evaluate(async ({ u, fnSrc }) => {
      const res = await fetch(u, { credentials: 'include', redirect: 'follow', headers: { Accept: 'text/html' } });
      const html = await res.text();
      if (/Checking your browser/i.test(html)) return { challenge: true, status: res.status };
      const ct = res.headers.get('content-type') || '';
      if (!/html/i.test(ct)) return { status: res.status, url: res.url, nonhtml: ct };
      const doc = new DOMParser().parseFromString(html, 'text/html');
      const f = new Function('document', 'location', 'return (' + fnSrc + ')()');
      return { status: res.status, url: res.url, lm: res.headers.get('last-modified'), data: f(doc, new URL(res.url)) };
    }, { u: url, fnSrc: extractInPage.toString() });
    if (r.challenge) { await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 45000 }).catch(() => {}); await waitPastChallenge(); throw new Error('CDN check on in-page fetch; re-validated'); }
    if (r.nonhtml) throw new Error('non-html ' + r.nonhtml);
    r.data.is_wordpress = true;
    return { data: r.data, status: r.status, finalUrl: r.url, headers: { 'last-modified': r.lm } };
  }
  lastDoc = null;
  let navErr = null; let resp = null;
  try { resp = await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 45000 }); } catch (e) { navErr = e.message.split('\n')[0]; }
  if (navErr && !/Timeout/i.test(navErr)) throw new Error(navErr);
  let ok = await waitPastChallenge();
  let note = null;
  const forbidden = lastDoc && lastDoc.status === 403 && /Access to this resource on the server is denied/i.test(await page.evaluate(() => document.body ? document.body.innerText : '').catch(() => ''));
  if (forbidden) {
    // server bug: e.g. /insurance 301 -> /insurance/ -> 403 (a real server directory shadows the SPA route). Load the SPA and route client-side.
    note = 'direct URL returns 301 -> ' + lastDoc.url + ' -> 403 Forbidden on the server; content captured via in-app (client-side) navigation';
    await page.goto(ORIGIN + '/', { waitUntil: 'domcontentloaded', timeout: 45000 }); await waitPastChallenge(); await sleep(3000);
    const p = new URL(url).pathname;
    await page.evaluate((pp) => { history.pushState({}, '', pp); dispatchEvent(new PopStateEvent('popstate')); }, p);
    await sleep(4000); ok = true; lastDoc = { status: 200, url, headers: {} };
  }
  if (!ok) throw new Error('stuck on CDN browser check');
  // wait for SPA render: main/article present and text stable
  await page.waitForSelector('main, article, #content, footer', { timeout: 15000 }).catch(() => {});
  let prev = -1;
  for (let i = 0; i < 12; i++) { const n = await page.evaluate(() => (document.body ? document.body.innerText.length : 0)).catch(() => 0); if (n > 0 && n === prev) break; prev = n; await sleep(700); }
  const data = await page.evaluate(extractInPage);
  const status = lastDoc ? lastDoc.status : (resp ? resp.status() : 0);
  return { data, status, finalUrl: page.url(), headers: lastDoc ? lastDoc.headers : {}, note };
}

async function fetchText(url) { // robots / sitemaps via navigation (CDN check blocks plain HTTP)
  let last = { status: 0, text: '' };
  for (let i = 0; i < 4; i++) {
    if (i) await sleep(3000 * i);
    let r = null; try { r = await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 45000 }); } catch (e) { last = { status: 0, text: '', err: e.message }; continue; }
    await waitPastChallenge();
    const t = r ? await r.text().catch(() => '') : '';
    last = { status: r ? r.status() : 0, text: t };
    if (/Checking your browser/i.test(t)) continue;
    if (!t.trim() && i < 2) continue; // empty body (read while the CDN check reloads the page): robots.txt was saved empty on 2026-12-03
    if (/\.xml$/i.test(url) && last.status === 200 && !/<(urlset|sitemapindex)/i.test(t)) { fs.writeFileSync(path.join(STATE_DIR, 'debug_nonxml_' + i + '.txt'), t.slice(0, 3000)); continue; }
    break;
  }
  return last;
}

async function discoverSitemaps() {
  if (st.robots === null) {
    const r = await fetchText(ORIGIN + '/robots.txt');
    st.robots = r.text; fs.writeFileSync(path.join(OUT, 'robots.txt'), r.text);
  }
  disallow = parseRobots(st.robots);
  if (st.sitemaps.length) return;
  const smQueue = [];
  for (const m of st.robots.matchAll(/^\s*sitemap:\s*(\S+)/gim)) smQueue.push(m[1]);
  smQueue.push(ORIGIN + '/sitemap.xml', ORIGIN + '/blog/sitemap_index.xml', ORIGIN + '/blog/sitemap.xml', ORIGIN + '/blog/wp-sitemap.xml');
  const seenSm = new Set();
  fs.mkdirSync(path.join(STATE_DIR, 'sitemaps'), { recursive: true });
  while (smQueue.length) {
    const sm = smQueue.shift(); if (seenSm.has(sm)) continue; seenSm.add(sm);
    await sleep(DELAY_MS);
    let r; try { r = await fetchText(sm); } catch (e) { st.sitemaps.push({ url: sm, error: e.message.slice(0, 100) }); continue; }
    const isXml = /<(urlset|sitemapindex)/i.test(r.text);
    const locs = isXml ? [...r.text.matchAll(/<loc>\s*([^<\s]+)\s*<\/loc>/gi)].map((m) => m[1].replace(/&amp;/g, '&')) : [];
    // per <url> block: the old one-regex version never captured a <lastmod> on its own line (all Rank Math blog sitemaps)
    const lastmods = {}; for (const m of r.text.matchAll(/<url>([\s\S]*?)<\/url>/gi)) { const lo = m[1].match(/<loc>\s*([^<\s]+)\s*<\/loc>/i); const lm = m[1].match(/<lastmod>\s*([^<]+?)\s*<\/lastmod>/i); if (lo && lm) lastmods[lo[1].replace(/&amp;/g, '&')] = lm[1]; }
    st.sitemaps.push({ url: sm, status: r.status, is_xml: isXml, locs: locs.length, lastmods });
    if (isXml) fs.writeFileSync(path.join(STATE_DIR, 'sitemaps', sm.replace(/^https?:\/\//, '').replace(/[^a-z0-9.]+/gi, '_')), r.text);
    log('sitemap', sm, r.status, isXml ? locs.length + ' locs' : 'not xml');
    if (/<sitemapindex/i.test(r.text)) locs.forEach((l) => smQueue.push(l));
    else locs.forEach((l) => enqueue(l, null, 'sitemap'));
  }
  saveState();
}

async function main() {
  await openBrowser();
  // warm up (passes the CDN check once, sets cookie)
  await page.goto(ORIGIN + '/', { waitUntil: 'domcontentloaded', timeout: 60000 }).catch(() => {});
  await waitPastChallenge(); await sleep(3000);
  await discoverSitemaps();
  enqueue(ORIGIN + '/', null, 'seed'); enqueue(ORIGIN + '/blog/', null, 'seed');
  // SEED_FIRST=/offers,/price-list : fetch these paths first (targeted refresh / small tests)
  for (const p of (process.env.SEED_FIRST || '').split(',').map((x) => x.trim()).filter(Boolean).reverse()) { const n = normalize(p); if (n && n.kind === 'page' && !done.has(n.url)) { enqueue(n.url, null, 'seed'); st.queue = [n.url, ...st.queue.filter((x) => x !== n.url)]; } }
  // re-seed links of already fetched pages (resume)
  if (done.size && st.queue.length === 0) {
    for (const line of fs.readFileSync(PAGES_FILE, 'utf8').split('\n')) { if (!line.trim()) continue; try { const j = JSON.parse(line); (j.outgoing_internal_links || []).forEach((l) => enqueue(l, j.url, 'link')); } catch {} }
  }
  if (process.env.RETRY_ERRORS) for (const u of Object.keys(st.errors)) if (!done.has(u) && !/robots/.test(st.errors[u])) { st.queue.unshift(u); delete st.errors[u]; }
  progress('sitemaps + robots processed');
  log('start: queue', st.queue.length, 'done', done.size);
  let n = 0;
  while (st.queue.length && done.size < MAX_PAGES) {
    const url = st.queue.shift();
    if (done.has(url)) continue;
    if (pagesOnTab >= PAGE_RECYCLE) await newTab();
    if (pagesOnBrowser >= BROWSER_RECYCLE) { await closeBrowser(); await sleep(2000); await openBrowser(); }
    let res = null; let lastErr = '';
    for (let attempt = 0; attempt < 3 && !res; attempt++) {
      try {
        await sleep(attempt === 0 ? DELAY_MS : [0, 5000, 15000][attempt]);
        res = await Promise.race([fetchPage(url), new Promise((_, rej) => setTimeout(() => rej(new Error('watchdog timeout 90s')), 90000))]);
        if ([403, 429, 500, 502, 503, 504].includes(res.status) && attempt < 2) { lastErr = 'HTTP ' + res.status; res = null; if (attempt === 1) { await closeBrowser(); await openBrowser(); } }
      } catch (e) { lastErr = e.message.slice(0, 200); log('retry', attempt + 1, url, lastErr); if (/watchdog/.test(lastErr)) { await closeBrowser(); await openBrowser(); } else { try { await Promise.race([newTab(), sleep(20000).then(() => { throw new Error('newTab hang'); })]); } catch { await closeBrowser(); await openBrowser(); } } }
    }
    pagesOnTab++; pagesOnBrowser++; n++;
    let rec;
    if (!res) {
      st.errors[url] = lastErr;
      rec = { url, final_url: null, status: 'error', error: lastErr, fetched_at: new Date().toISOString(), source: st.sources[url] };
    } else {
      const d = res.data; const fu = normalize(res.finalUrl) || { url: res.finalUrl };
      const internal = []; const external = new Set();
      for (const l of d.links) {
        const nn = normalize(l.href, url);
        if (nn) { if (!internal.includes(nn.url)) internal.push(nn.url); enqueue(l.href, url, 'link'); }
        else if (/^https?:/.test(l.href) && !/galaxytoyota\.in/.test(l.href)) external.add(l.href.split('#')[0]);
      }
      const an = analyse((d.h1.join('\n') + '\n' + d.main_text));
      const smLast = st.sitemaps.map((s) => s.lastmods && s.lastmods[url]).find(Boolean) || null;
      const status = d.soft404 ? 404 : res.status;
      rec = {
        url, final_url: fu.url, status, soft_404: d.soft404, note: res.note || null, source: st.sources[url], fetched_at: new Date().toISOString(),
        render: d.is_wordpress ? 'wordpress (server HTML, fetched in browser because of CDN check)' : 'spa (JS-rendered React, needs browser)',
        title: d.title, meta_description: d.meta_description, canonical: d.canonical, robots_meta: d.robots_meta,
        h1: d.h1, h2: d.h2, h3: d.h3, main_text: d.main_text, main_text_chars: d.main_text.length,
        prices: an.prices, offer_lines: an.offers, dates_found: an.dates_found, page_date: d.modified || d.published || (d.time_elements[0] || null),
        published: d.published || null, phones: an.phones, emails: an.emails, timings: an.timings, addresses: an.addresses,
        forms: d.forms, images_count: d.images_count, outgoing_internal_links: internal, external_links: [...external].slice(0, 60),
        last_modified: res.headers['last-modified'] || null, sitemap_lastmod: smLast, jsonld: d.jsonld,
      };
    }
    fs.appendFileSync(PAGES_FILE, JSON.stringify(rec) + '\n');
    done.set(url, rec.status);
    log(`[${done.size}] ${rec.status} ${url} chars=${rec.main_text_chars || 0} q=${st.queue.length}`);
    if (n % 10 === 0) { saveState(); progress(`${done.size} pages fetched`); }
  }
  saveState(); progress('crawl loop finished');
  await closeBrowser();
  log('finished. pages', done.size, 'pdfs', Object.keys(st.pdfs).length);
}
main().catch(async (e) => { log('FATAL', e.stack); saveState(); progress('crashed: ' + e.message.slice(0, 100)); await closeBrowser(); process.exit(1); });
