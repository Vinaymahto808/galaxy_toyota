// Download brochures/PDFs found by crawl.js (state/frontier.json -> st.pdfs).
// Limits: <= 15 MB each, <= 300 MB total. Extracts text with pdftotext (Git-for-Windows mingw) if present.
// Run after crawl.js:  node D:/galaxy_toyota_bot/crawl/tools/pdfs.js
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');
const { chromium } = require('C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright');

const OUT = process.env.CRAWL_OUT ? path.resolve(process.env.CRAWL_OUT) : path.resolve(__dirname, '..'); // CRAWL_OUT=<dir>: scratch output (tests)
const PDF_DIR = path.join(OUT, 'pdfs');
const ORIGIN = 'https://www.galaxytoyota.in';
const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 SiteKBCrawler/1.0 (dealer knowledge-base indexer)';
const MAX_EACH = 15 * 1024 * 1024, MAX_TOTAL = 300 * 1024 * 1024;
fs.mkdirSync(PDF_DIR, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const st = JSON.parse(fs.readFileSync(path.join(OUT, 'state', 'frontier.json'), 'utf8'));
const PDFTOTEXT = ['C:/Program Files/Git/mingw64/bin/pdftotext.exe', 'pdftotext'];

(async () => {
  const outFile = path.join(OUT, 'pdfs.jsonl');
  const prev = {}; if (fs.existsSync(outFile)) for (const l of fs.readFileSync(outFile, 'utf8').split('\n')) if (l.trim()) { const j = JSON.parse(l); prev[j.url] = j; }
  const b = await chromium.launch({ headless: true, args: ['--disable-gpu', '--disable-dev-shm-usage', '--blink-settings=imagesEnabled=false'] });
  const ctx = await b.newContext({ userAgent: UA });
  const page = await ctx.newPage();
  await page.goto(ORIGIN + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
  for (let i = 0; i < 30 && /Checking your browser/i.test(await page.title()); i++) await sleep(500);
  await sleep(6000);
  let total = 0; const recs = [];
  const MAX_PDFS = +(process.env.MAX_PDFS || 1e9); let fetched = 0; // MAX_PDFS=N: download at most N new PDFs (tests)
  for (const p of Object.values(st.pdfs)) {
    const name = decodeURIComponent(new URL(p.url).pathname.slice(1)).replace(/\//g, '__').replace(/[^a-z0-9._-]+/gi, '_');
    const file = path.join(PDF_DIR, name);
    const rec = { url: p.url, file: 'pdfs/' + name, linked_from: (p.linked_from || []).filter(Boolean), status: null, bytes: null, downloaded: false, text_file: null, text_chars: 0, note: '' };
    if (prev[p.url] && prev[p.url].downloaded && fs.existsSync(file)) { recs.push(prev[p.url]); total += prev[p.url].bytes || 0; continue; }
    if (fetched >= MAX_PDFS) { if (prev[p.url]) recs.push(prev[p.url]); continue; }
    fetched++; await sleep(1500);
    const head = await page.evaluate(async (u) => { try { const r = await fetch(u, { method: 'HEAD', credentials: 'include' }); return { s: r.status, len: +(r.headers.get('content-length') || 0), ct: r.headers.get('content-type'), lm: r.headers.get('last-modified') }; } catch (e) { return { s: 0, err: String(e) }; } }, p.url);
    rec.status = head.s; rec.bytes = head.len || null; rec.content_type = head.ct || null; rec.last_modified = head.lm || null;
    if (head.s !== 200) { rec.note = 'HEAD failed ' + (head.err || head.s); recs.push(rec); console.log('skip', p.url, rec.note); continue; }
    if (head.len > MAX_EACH) { rec.note = 'skipped: > 15 MB'; recs.push(rec); console.log('skip big', p.url, head.len); continue; }
    if (total + head.len > MAX_TOTAL) { rec.note = 'skipped: total cap 300 MB reached'; recs.push(rec); continue; }
    // download in-page, then pull 1 MB base64 chunks out
    const size = await page.evaluate(async (u) => { const r = await fetch(u, { credentials: 'include' }); if (!r.ok) return -r.status; const buf = await r.arrayBuffer(); window.__pdf = new Uint8Array(buf); return window.__pdf.length; }, p.url);
    if (size <= 0 || size > MAX_EACH) { rec.note = 'download failed ' + size; recs.push(rec); continue; }
    const fd = fs.openSync(file, 'w');
    for (let off = 0; off < size; off += 1 << 20) {
      const b64 = await page.evaluate(([o, n]) => { const a = window.__pdf.subarray(o, o + n); let s = ''; for (let i = 0; i < a.length; i += 0x8000) s += String.fromCharCode.apply(null, a.subarray(i, i + 0x8000)); return btoa(s); }, [off, 1 << 20]);
      fs.writeSync(fd, Buffer.from(b64, 'base64'));
    }
    fs.closeSync(fd);
    await page.evaluate(() => { window.__pdf = null; });
    const head4 = fs.readFileSync(file).subarray(0, 4).toString();
    rec.bytes = size; rec.downloaded = head4 === '%PDF'; if (!rec.downloaded) rec.note = 'not a PDF body (' + head4 + ')';
    total += size;
    if (rec.downloaded) {
      for (const exe of PDFTOTEXT) {
        try { execFileSync(exe, ['-layout', '-enc', 'UTF-8', file, file.replace(/\.pdf$/i, '.txt')], { stdio: 'ignore', timeout: 120000 }); rec.text_file = rec.file.replace(/\.pdf$/i, '.txt'); rec.text_chars = fs.readFileSync(file.replace(/\.pdf$/i, '.txt'), 'utf8').replace(/\s+/g, ' ').trim().length; break; } catch {}
      }
      if (rec.text_file && rec.text_chars < 200) rec.note = 'little/no extractable text (image-only brochure)';
    }
    recs.push(rec); console.log('pdf', p.url, size, rec.text_chars);
  }
  fs.writeFileSync(outFile, recs.map((r) => JSON.stringify(r)).join('\n') + '\n');
  console.log('done', recs.length, 'pdfs,', (total / 1048576).toFixed(1), 'MB');
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
