// Builds the derived outputs from pages.jsonl + state + api + pdfs.jsonl:
//   urls.txt, urls_detailed.tsv, sitemap_tree.md, page_topics.json, locations.json, time_sensitive.json, CRAWL_README.md
// Run: node D:/galaxy_toyota_bot/crawl/tools/build.js
const fs = require('fs');
const path = require('path');
const OUT = process.env.CRAWL_OUT ? path.resolve(process.env.CRAWL_OUT) : path.resolve(__dirname, '..'); // CRAWL_OUT=<dir>: scratch output (tests)
const ORIGIN = 'https://www.galaxytoyota.in';
const rd = (f) => fs.readFileSync(path.join(OUT, f), 'utf8');
const jl = (f) => fs.existsSync(path.join(OUT, f)) ? rd(f).split('\n').filter((l) => l.trim()).map((l) => JSON.parse(l)) : [];

const pagesAll = jl('pages.jsonl');
const byUrl = new Map(); for (const p of pagesAll) byUrl.set(p.url, p); // last record wins
const pages = [...byUrl.values()];
const st = JSON.parse(rd('state/frontier.json'));
const pdfs = jl('pdfs.jsonl');
{ const crypto = require('crypto'); const firstByHash = {};
  for (const r of pdfs) { if (!r.downloaded) continue; const f = path.join(OUT, r.file); if (!fs.existsSync(f)) continue;
    r.sha256 = crypto.createHash('sha256').update(fs.readFileSync(f)).digest('hex');
    if (firstByHash[r.sha256]) r.duplicate_of = firstByHash[r.sha256]; else firstByHash[r.sha256] = r.url; }
  fs.writeFileSync(path.join(OUT, 'pdfs.jsonl'), pdfs.map((r) => JSON.stringify(r)).join('\n') + '\n'); }
const assetsMf = jl('site_assets.jsonl');
const archives = Object.keys(st.archives || {}).sort();

// ---------- sections ----------
function section(u) {
  const p = new URL(u).pathname;
  if (p.startsWith('/blog')) {
    if (/^\/blog\/(category|tag|author)\//.test(p) || p === '/blog/' || /\/page\/\d+\/$/.test(p) || /^\/blog\/\d{4}\//.test(p)) return ['blog', 'blog index & category archives'];
    return ['blog', 'blog posts'];
  }
  if (/^\/vehicle\//.test(p)) return ['models', 'model pages'];
  if (/^\/(price-list|compare-cars|toyota-cars|cars|models|brochure)/.test(p)) return ['models', 'prices, compare & brochures'];
  if (/^\/u-trust|used|exchange/.test(p)) return ['models', 'used cars (Toyota U-Trust) & exchange'];
  if (/^\/(service|book-service|service-packages)/.test(p)) return ['service', p.startsWith('/service/') ? 'service sub-pages' : 'service'];
  if (/insurance/.test(p)) return ['insurance', 'insurance'];
  if (/finance|emi|loan/.test(p)) return ['finance', 'finance & EMI'];
  if (/offer|events/.test(p)) return ['offers', 'offers & events'];
  if (/^\/(locations|contact|customer-support|request-callback|feedback)/.test(p)) return ['locations', p.startsWith('/locations/') ? 'individual showrooms & workshops' : 'contact & support'];
  if (/^\/(about|mission|dealer-principal|special-features|facilities|toyota-safety|ownership-benefits|careers)/.test(p)) return ['about', 'about Galaxy Toyota'];
  if (/^\/(privacy-policy|terms|disclaimer|cookie)/.test(p)) return ['other', 'policies'];
  if (/test-drive/.test(p)) return ['other', 'test drive & lead forms'];
  if (p === '/') return ['other', 'home'];
  return ['other', 'misc'];
}

// ---------- topic keywords (English / Hinglish / Hindi) ----------
const MODELS = {
  glanza: ['glanza', 'toyota glanza', 'glanza price', 'glanza ki price kya hai', 'ग्लैंज़ा', 'hatchback', 'chhoti car', 'glanza cng'],
  taisor: ['taisor', 'urban cruiser taisor', 'taisor price', 'taisor ka on road price', 'टैसर', 'compact suv', 'chhoti suv'],
  rumion: ['rumion', 'toyota rumion', 'rumion price', '7 seater', 'rumion cng', 'रूमियन', 'family car', 'mpv'],
  hyryder: ['hyryder', 'urban cruiser hyryder', 'hyryder hybrid', 'hyryder price', 'हाइराइडर', 'hybrid suv', 'mileage wali suv', 'hyryder cng'],
  ebella: ['ebella', 'urban cruiser ebella', 'electric car', 'ev', 'बिजली वाली गाड़ी', 'electric suv', 'ebella price', 'charging'],
  crysta: ['innova crysta', 'crysta', 'crysta price', 'इनोवा क्रिस्टा', 'diesel mpv', '7 seater', '8 seater', 'innova'],
  hycross: ['innova hycross', 'hycross', 'hycross hybrid', 'hycross price', 'इनोवा हाईक्रॉस', 'hybrid mpv', '7 seater', 'innova'],
  hilux: ['hilux', 'toyota hilux', 'pickup truck', 'hilux price', 'हाइलक्स', '4x4 pickup', 'off road'],
  fortuner: ['fortuner', 'toyota fortuner', 'fortuner price', 'fortuner ka on road price', 'फॉर्च्यूनर', 'big suv', '4x4', 'diesel suv'],
  legender: ['fortuner legender', 'legender', 'legender price', 'लेजेंडर', 'premium suv', 'fortuner top model'],
  camry: ['camry', 'camry hybrid', 'camry price', 'कैमरी', 'luxury sedan', 'hybrid sedan'],
  vellfire: ['vellfire', 'toyota vellfire', 'vellfire price', 'वेलफायर', 'luxury mpv', 'luxury van'],
  lc300: ['land cruiser', 'land cruiser 300', 'lc300', 'lc 300 price', 'लैंड क्रूज़र', 'flagship suv'],
};
const MODEL_ALIASES = [['land-cruiser', 'lc300'], ['lc300', 'lc300'], ['legender', 'legender'], ['hycross', 'hycross'], ['crysta', 'crysta'], ['hyryder', 'hyryder'], ['hyrryder', 'hyryder'], ['glanza', 'glanza'], ['taisor', 'taisor'], ['rumion', 'rumion'], ['ebella', 'ebella'], ['hilux', 'hilux'], ['fortuner', 'fortuner'], ['camry', 'camry'], ['vellfire', 'vellfire']];
const SERVICE_SUB = {
  interior: ['interior cleaning', 'car interior', 'andar ki safai', 'seat cleaning', 'interior detailing'],
  exterior: ['exterior care', 'car wash', 'gaadi dhulai', 'polish', 'exterior detailing'],
  repair: ['car repair', 'mechanical repair', 'gaadi theek karni hai', 'breakdown repair', 'मरम्मत'],
  'value-added': ['value added services', 'anti rust', 'underbody coating', 'extra services'],
  hygiene: ['ac disinfection', 'car sanitization', 'hygiene service', 'ac ki safai', 'smell removal'],
  durability: ['durability', 'engine treatment', 'rust protection', 'long life care'],
  scheduled: ['periodic service', 'scheduled maintenance', 'free service', '10000 km service', 'servicing kab karani hai', 'सर्विस'],
  express: ['express service', 'quick service', '1 hour service', 'jaldi service', 'same day service'],
  other: ['other services', 'wheel alignment', 'battery', 'tyre change', 'pickup drop'],
  'body-paint': ['body and paint', 'dent repair', 'scratch repair', 'denting painting', 'accident repair', 'bodyshop', 'insurance claim repair'],
  't-gloss': ['t-gloss', 'paint protection', 'ceramic coating', 'shine', 'paint polish', 'teflon coating'],
};
const PAGE_KW = {
  '/': ['galaxy toyota', 'toyota dealer delhi', 'toyota showroom', 'new toyota car', 'nayi gaadi', 'toyota cars price', 'home'],
  '/about': ['about galaxy toyota', 'company ke baare mein', 'kitne saal se', 'dealer principal', 'history', 'who are you'],
  '/contact': ['contact', 'phone number', 'number do', 'call karna hai', 'email', 'customer care', 'helpline', 'संपर्क'],
  '/locations': ['showroom location', 'nearest showroom', 'paas ka showroom', 'workshop address', 'service center near me', 'kahan hai', 'address', 'timings', 'शोरूम'],
  '/service': ['car service', 'book service', 'servicing', 'service center', 'gaadi service karwani hai', 'सर्विस', 'workshop'],
  '/u-trust': ['used car', 'second hand car', 'purani gaadi', 'certified used toyota', 'u-trust', 'exchange', 'old car sell'],
  '/faq': ['faq', 'common questions', 'sawal jawab', 'help'],
  '/customer-support': ['customer support', 'complaint', 'shikayat', 'help', 'issue'],
  '/feedback': ['feedback', 'review', 'rating', 'suggestion', 'shikayat'],
  '/events': ['events', 'launch event', 'exchange mela', 'camp'],
  '/offers': ['offers', 'discount', 'current offers', 'koi offer hai', 'cashback', 'exchange bonus', 'ऑफर', 'chhoot', 'deal'],
  '/request-callback': ['call back', 'callback', 'mujhe call karo', 'call me', 'contact me'],
  '/book-test-drive': ['test drive', 'book test drive', 'gaadi chala ke dekhni hai', 'test drive at home', 'टेस्ट ड्राइव'],
  '/finance': ['car loan', 'finance', 'emi', 'emi kitni banegi', 'loan', 'down payment', 'interest rate', 'किस्त', 'bank'],
  '/insurance': ['car insurance', 'insurance renewal', 'bima', 'claim', 'policy renew', 'बीमा', 'zero dep'],
  '/service-packages': ['service package', 'amc', 'maintenance plan', 'smile plan', 'prepaid service', 'extended warranty'],
  '/toyota-safety': ['safety', 'airbags', 'tss', 'toyota safety sense', 'safety rating', 'सुरक्षा'],
  '/ownership-benefits': ['ownership benefits', 'warranty', 'roadside assistance', 'rsa', 'benefits', 'extended warranty'],
  '/compare-cars': ['compare cars', 'kaunsi gaadi better hai', 'comparison', 'vs', 'difference', 'tulna'],
  '/mission': ['mission', 'vision', 'values', 'company goal'],
  '/dealer-principal': ['dealer principal', 'owner', 'malik kaun hai', 'harpreet sachdev', 'leadership'],
  '/special-features': ['special features', 'why galaxy toyota', 'kyun chunein', 'usp'],
  '/facilities': ['facilities', 'lounge', 'waiting area', 'workshop facilities', 'suvidhayein'],
  '/price-list': ['price list', 'all car prices', 'sabhi gaadi ki keemat', 'ex showroom price', 'on road price', 'कीमत', 'rate list'],
  '/privacy-policy': ['privacy policy', 'data privacy', 'personal data'],
  '/terms': ['terms and conditions', 'terms of use', 'sharten'],
  '/disclaimer': ['disclaimer', 'price disclaimer', 'legal'],
};
const STOP = new Set('the a an and or of for to in on at with your you our is are be by from this that how what why which best new vs toyota galaxy guide complete everything need know 2024 2025 2026 tips top all about its it as into can will more'.split(' '));

function modelOf(u, title) {
  const s = (u + ' ' + (title || '')).toLowerCase().replace(/\s+/g, '-');
  for (const [k, m] of MODEL_ALIASES) if (s.includes(k)) return m;
  if (/innova/.test(s)) return 'crysta';
  return null;
}
function topics(p, sec) {
  const u = new URL(p.url).pathname; const kw = [];
  const add = (arr) => arr.forEach((k) => { if (k && !kw.includes(k)) kw.push(k); });
  if (PAGE_KW[u]) add(PAGE_KW[u]);
  const vm = u.match(/^\/vehicle\/([^/]+)/);
  if (vm && MODELS[vm[1]]) add([...MODELS[vm[1]], 'on road price', 'variants', 'mileage', 'features', 'brochure', 'test drive']);
  const sm = u.match(/^\/service\/([^/]+)/);
  if (sm && SERVICE_SUB[sm[1]]) add([...SERVICE_SUB[sm[1]], 'book service', 'service cost']);
  if (u.startsWith('/locations/')) {
    const area = u.replace('/locations/', '').replace(/galaxy-toyota-|toyota-|service-|utrust-/g, '').replace(/-/g, ' ');
    const kind = /service|bodyshop/.test(u) ? 'workshop' : /utrust/.test(u) ? 'used car showroom' : 'showroom';
    add([area, area + ' ' + kind, kind + ' in ' + area, area + ' address', area + ' timings', area + ' phone number', area + ' wala ' + kind, 'directions']);
    if (/bodyshop/.test(u)) add(['bodyshop', 'denting painting', 'accident repair']);
  }
  if (u.startsWith('/u-trust/')) { const m = modelOf(u); if (m) add(MODELS[m].slice(0, 3)); add(['used car', 'second hand', 'purani gaadi', 'certified used', 'u-trust']); }
  if (sec[0] === 'blog') {
    const m = modelOf(p.url, p.title); if (m) add(MODELS[m].slice(0, 4));
    const words = ((p.h1 && p.h1[0]) || p.title || '').toLowerCase().replace(/[|–—-].*galaxy toyota.*$/i, '').replace(/[^a-z0-9\s]/g, ' ').split(/\s+/).filter((w) => w.length > 2 && !STOP.has(w));
    add(words.slice(0, 8));
    const t = (p.title || '').toLowerCase();
    if (/price|cost|on.road/.test(t)) add(['price', 'keemat kya hai']);
    if (/mileage|fuel|efficien/.test(t)) add(['mileage', 'average kitna deti hai']);
    if (/service|maintenance|tyre|battery|engine|oil/.test(t)) add(['maintenance', 'service tips', 'gaadi ki dekhbhal']);
    if (/vs|compar/.test(t)) add(['comparison', 'kaunsi better hai']);
    if (/hybrid/.test(t)) add(['hybrid', 'hybrid kaise kaam karta hai']);
    if (/ev|electric/.test(t)) add(['electric', 'ev']);
    if (/category\//.test(u)) add(['blog category', 'articles']);
  }
  if (kw.length < 5) { add((p.h1 || []).concat(p.h2 || []).slice(0, 4).map((h) => h.toLowerCase().slice(0, 50))); add([sec[0], sec[1]]); }
  return kw.slice(0, 15);
}

// ---------- outputs ----------
const pageUrls = new Set([...Object.keys(st.seen || {}), ...pages.map((p) => p.url)]);
const allUrls = [...pageUrls].sort();
const pdfUrls = Object.keys(st.pdfs || {}).sort();
fs.writeFileSync(path.join(OUT, 'urls.txt'), [...allUrls, ...pdfUrls, ...archives].join('\n') + '\n');
const tsv = ['url\tkind\tsection\tsubsection\tstatus\ttitle'];
for (const u of allUrls) { const p = byUrl.get(u); const s = section(u); tsv.push([u, 'page', s[0], s[1], p ? p.status : 'not_fetched', p ? (p.title || '').replace(/\t/g, ' ') : ''].join('\t')); }
for (const u of pdfUrls) { const r = pdfs.find((x) => x.url === u); tsv.push([u, 'pdf', 'models', 'brochures (PDF)', r ? (r.downloaded ? 'downloaded' : r.note) : 'listed', ''].join('\t')); }
for (const u of archives) tsv.push([u, 'archive', 'blog', 'WP pagination/author/date archive', 'not_fetched (duplicate listing)', ''].join('\t'));
fs.writeFileSync(path.join(OUT, 'urls_detailed.tsv'), tsv.join('\n') + '\n');

// sitemap tree
const ORDER = ['models', 'service', 'insurance', 'finance', 'offers', 'locations', 'about', 'blog', 'other'];
const groups = {}; for (const u of allUrls) { const s = section(u); ((groups[s[0]] = groups[s[0]] || {})[s[1]] = groups[s[0]][s[1]] || []).push(u); }
let tree = `# galaxytoyota.in — site structure\n\nGenerated ${new Date().toISOString().slice(0, 10)} from pages.jsonl. Status in brackets; titles from <title>.\n\n`;
const counts = {};
for (const g of ORDER) {
  const subs = groups[g] || {}; const n = Object.values(subs).reduce((a, b) => a + b.length, 0) + (g === 'models' ? pdfUrls.length : 0);
  counts[g] = n; tree += `## ${g} (${n})\n\n`;
  for (const [sub, us] of Object.entries(subs)) {
    tree += `### ${sub} (${us.length})\n\n`;
    for (const u of us) { const p = byUrl.get(u); tree += `- ${u.replace(ORIGIN, '') || '/'} [${p ? p.status : 'not fetched'}] ${p ? '— ' + (p.title || '').slice(0, 110) : ''}\n`; }
    tree += '\n';
  }
  if (g === 'models' && pdfUrls.length) { tree += `### brochures (PDF) (${pdfUrls.length})\n\n`; for (const u of pdfUrls) tree += `- ${u.replace(ORIGIN, '')}\n`; tree += '\n'; }
}
tree += `## blog archives not fetched (${archives.length})\n\nWordPress pagination / author / date archive URLs — they only re-list posts already crawled.\n\n` + archives.map((u) => '- ' + u.replace(ORIGIN, '')).join('\n') + '\n';
fs.writeFileSync(path.join(OUT, 'sitemap_tree.md'), tree);

// page topics
const topicsOut = {};
for (const p of pages) { if (p.status !== 200) continue; const s = section(p.url); topicsOut[p.url] = { title: (p.title || '').trim(), section: s[0], subsection: s[1], keywords: topics(p, s) }; }
for (const r of pdfs) { const m = modelOf(r.url); topicsOut[r.url] = { title: 'Brochure PDF: ' + decodeURIComponent(r.url.split('/').pop()), section: 'models', subsection: 'brochures (PDF)', keywords: [...(m ? MODELS[m].slice(0, 3) : []), 'brochure', 'brochure bhejo', 'pdf', 'specifications', 'catalogue', 'ब्रोशर'] }; }
fs.writeFileSync(path.join(OUT, 'page_topics.json'), JSON.stringify(topicsOut, null, 1));

// locations (from the site's own API, falls back to page text)
let locations = [];
const locFile = path.join(OUT, 'api', 'locations.php.json');
if (fs.existsSync(locFile)) { try { const j = JSON.parse(fs.readFileSync(locFile, 'utf8')); locations = Array.isArray(j) ? j : (j.data || j.locations || j); } catch {} }
fs.writeFileSync(path.join(OUT, 'locations.json'), JSON.stringify(locations, null, 1));

// time-sensitive facts
const ts = [];
for (const p of pages) {
  if (p.status !== 200) continue;
  const s = section(p.url);
  const date = p.page_date || p.published || p.sitemap_lastmod || null;
  const keyPage = ['models', 'offers', 'finance', 'insurance', 'service'].includes(s[0]) || /price|offer/.test(p.url);
  const prices = (p.prices || []).filter((x) => keyPage || x.looks_like_offer);
  const offers = (p.offer_lines || []).filter((o) => /₹|rs\.?\s?\d|%|free|emi|cashback|discount|bonus|benefit|valid|t&c|scheme/i.test(o) && (s[0] !== 'blog' || /₹|discount|cashback|bonus|valid/i.test(o)));
  if (!prices.length && !offers.length) continue;
  ts.push({ url: p.url, section: s[0], title: p.title, page_date: date, dates_in_text: (p.dates_found || []).slice(0, 8), offer_lines: offers.slice(0, 15), prices: prices.slice(0, 25).map((x) => ({ value: x.value, context: x.context })) });
}
fs.writeFileSync(path.join(OUT, 'time_sensitive.json'), JSON.stringify(ts, null, 1));

// README
const status = {}; for (const p of pages) status[p.status] = (status[p.status] || 0) + 1;
const errs = pages.filter((p) => p.status !== 200);
const spa = pages.filter((p) => /spa/.test(p.render || '')).length; const wp = pages.filter((p) => /wordpress/.test(p.render || '')).length;
const thin = pages.filter((p) => p.status === 200 && (p.main_text_chars || 0) < 300);
const formsPages = pages.filter((p) => (p.forms || []).some((f) => !f.in_footer && f.fields.length >= 2));
const apiFiles = fs.existsSync(path.join(OUT, 'api')) ? fs.readdirSync(path.join(OUT, 'api')) : [];
const pdfOk = pdfs.filter((r) => r.downloaded); const pdfUnique = pdfOk.filter((r) => !r.duplicate_of); const pdfMB = pdfOk.reduce((a, r) => a + (r.bytes || 0), 0) / 1048576;
let md = `# Galaxy Toyota (www.galaxytoyota.in) — crawl output\n\nCrawled ${pages.length ? pages[0].fetched_at.slice(0, 10) : ''} → ${pages.length ? pages[pages.length - 1].fetched_at.slice(0, 10) : ''}. Owner's own dealership site, crawled for the Galaxy Toyota chatbot knowledge base.\n\n`;
md += `## Counts\n\n| item | count |\n|---|---|\n| page URLs discovered (deduped, normalised) | ${allUrls.length} |\n| pages fetched | ${pages.length} |\n| status breakdown | ${Object.entries(status).map(([k, v]) => k + ': ' + v).join(', ')} |\n| JS-rendered SPA pages (needed headless browser) | ${spa} |\n| WordPress blog pages (server HTML) | ${wp} |\n| PDFs found / downloaded / unique | ${pdfUrls.length} / ${pdfOk.length} (${pdfMB.toFixed(1)} MB) / ${pdfUnique.length} |
| static assets mirrored (site_assets/) | ${assetsMf.filter((a) => a.file).length} files, ${(assetsMf.reduce((a, x) => a + (x.file ? x.bytes || 0 : 0), 0) / 1048576).toFixed(1)} MB |\n| blog archive URLs listed but not fetched | ${archives.length} |\n| site API JSON files captured | ${apiFiles.length} |\n\nSection counts (urls): ${ORDER.map((g) => g + ' ' + (counts[g] || 0)).join(' · ')}\n\n`;
md += `## Files\n\n| file | what |\n|---|---|\n| pages.jsonl | one JSON per fetched page (schema below) — **main ingest file** |\n| urls.txt | every URL (pages, PDFs, archive URLs), one per line |\n| urls_detailed.tsv | url, kind, section, subsection, status, title |\n| sitemap_tree.md | site structure grouped by section |\n| page_topics.json | url → {title, section, subsection, keywords[5-15] (English / Hinglish / Hindi)} for chat navigation |\n| locations.json | showrooms / workshops / U-Trust / bodyshop exactly as served by the site's /api/locations.php |\n| api/*.json | raw JSON the SPA loads (vehicles + variants/prices, locations, nav menu, banners, settings, CMS pages via page.php?slug=…) — cleanest structured source |\n| time_sensitive.json | prices/offers per page with page date — treat as perishable |\n| pdfs/ + pdfs.jsonl | brochures (PDF) + extracted text (.txt via pdftotext -layout) |\n| site_assets/ + site_assets.jsonl | mirror of the site's static files with the SAME paths as on the site (site_assets/assets/index-*.css, the single JS bundle, logo, favicon, model/banner images, /uploads/media/*). Needed because the live CDN blocks cross-site loads (ERR_BLOCKED_BY_ORB). Fonts are not hosted on the site (Inter + Oswald come from fonts.googleapis.com). Videos skipped; 15 MB/file and 300 MB caps. Manifest lists url, file, bytes, which page/API/CSS referenced it, status |
| robots.txt, state/sitemaps/ | raw robots + sitemap XML as fetched |\n| state/ | crawler state (frontier.json, crawl.log) for resume |\n| tools/ | crawl.js (crawler), pdfs.js (brochures), assets.js (static asset mirror), build.js (this summary) |\n\n`;
md += `### pages.jsonl fields\n\nurl, final_url, status (soft 404s of the SPA are reported as 404 with soft_404=true), source (sitemap/link/seed), fetched_at, render, title, meta_description, canonical, robots_meta, h1, h2, h3, main_text (header/nav/footer removed; hidden tab/accordion text included; repeated lines deduped), main_text_chars, prices[{value, context, looks_like_offer}], offer_lines, dates_found, page_date (article modified/published, if any), published, phones, emails, timings, addresses, forms[{title, action, method, submit, in_footer, fields[{tag,type,name,placeholder,label,required,options}]}], images_count, outgoing_internal_links, external_links, last_modified (HTTP header), sitemap_lastmod, jsonld (raw JSON-LD strings).\n\n`;
md += `## Method\n\n- robots.txt: \`User-agent: * / Allow: / / Disallow: /index.css\` — nothing content-related is blocked; the crawler obeys it.\n- Discovery: robots.txt → /sitemap.xml (main site, ${(st.sitemaps || []).find((s) => s.url.endsWith('/sitemap.xml')) ? (st.sitemaps.find((s) => s.url === ORIGIN + '/sitemap.xml') || {}).locs : '?'} locs) + the WordPress blog's Rank Math sitemaps (/blog/sitemap_index.xml → post/page/category sitemaps) → then every internal link on every page (http/https, with/without www, fragments + tracking params stripped, query strings dropped, trailing slash normalised: none on SPA paths, always on /blog/ paths).\n- Fetching: the whole host is behind a hosting-CDN JavaScript browser check (\"Checking your browser before accessing\") that answers **403 to every plain HTTP client**, including robots.txt and sitemap.xml. So plain HTTP was impossible; a single headless Chromium tab (Playwright, read-only from the ACR project) was used: it passes the check once, then\n  - main site = React SPA (Vite) whose content comes from /api/*.php → each page rendered in the browser (images/fonts/media and all third-party requests blocked, waited until text stable);\n  - /blog/ = WordPress (server HTML) → fetched with fetch() from inside the already-validated tab and parsed with DOMParser (no rendering).\n- Politeness: one tab, ≥1.5 s between page fetches, 3 attempts with 5 s / 15 s backoff, 45 s timeouts, tab recycled every 15 pages and browser every 60 (RAM). User-Agent: generic Chrome UA + \`SiteKBCrawler/1.0 (dealer knowledge-base indexer)\`.\n- Soft 404s: unknown SPA paths return HTTP 200 with an \"ERROR 404 Page Not Found\" view → recorded as status 404, soft_404=true.\n\n`;
md += `## PDFs

` + pdfs.map((r) => `- ${r.url.replace(ORIGIN, '')} — ${r.downloaded ? ((r.bytes / 1048576).toFixed(1) + ' MB, text ' + r.text_chars + ' chars' + (r.duplicate_of ? ', identical to ' + r.duplicate_of.replace(ORIGIN, '') : '')) : r.note}`).join('\n') + `

The sitemap lists /assets/brochure/*.pdf; old blog posts link /public/image/*.pdf — byte-identical copies. /assets/brochure/toyota-urban-cruiser-ebella.pdf is referenced but 404. The /uploads/media/*.pdf is image-only (no extractable text).

`;
md += `## Server quirks worth fixing on the live site

` + pages.filter((p) => p.note).map((p) => `- ${p.url}: ${p.note}`).join('\n') + `
- Many old-site URLs linked from blog posts now render the SPA 404 view (listed under Errors below, soft 404).

`;
md += `## Errors / non-200 (${errs.length})\n\n` + (errs.length ? errs.map((p) => `- ${p.url} — ${p.status}${p.error ? ' ' + p.error : ''}${p.soft_404 ? ' (soft 404: linked but page does not exist)' : ''}`).join('\n') : '- none') + '\n\n';
md += `## Pages that need JS\n\nAll ${spa} non-blog pages (the React SPA): their HTML is an empty #root shell — text only appears after JS runs. The blog (${wp} pages) is server-rendered but still sits behind the CDN browser check.\n\n`;
md += `## Thin pages (< 300 chars of main text) (${thin.length})\n\n` + thin.map((p) => `- ${p.url} (${p.main_text_chars} chars) — ${p.title}`).join('\n') + '\n\n';
md += `## Pages with lead forms (${formsPages.length})\n\n` + formsPages.slice(0, 60).map((p) => `- ${p.url}: ` + p.forms.filter((f) => !f.in_footer && f.fields.length >= 2).map((f) => `${f.title || 'form'} [${f.fields.map((x) => x.name || x.label || x.placeholder).filter(Boolean).join(', ')}] → "${f.submit}"`).join(' ; ')).join('\n') + '\n\n';
md += `## Blocked by robots.txt\n\n` + (Object.entries(st.errors || {}).filter(([, v]) => /robots/.test(v)).map(([k]) => '- ' + k).join('\n') || '- none (only /index.css is disallowed)') + '\n\n';
md += `## Time-sensitive facts (verify before quoting)\n\nFull list in time_sensitive.json (${ts.length} pages). Highlights:\n\n`;
for (const t of ts.filter((x) => ['offers', 'finance', 'insurance'].includes(x.section) || /price-list|\/vehicle\//.test(x.url)).slice(0, 40)) {
  md += `- **${t.url.replace(ORIGIN, '')}** (page date: ${t.page_date || 'none shown'})` + (t.offer_lines.length ? `\n  - offers: ${t.offer_lines.slice(0, 3).map((o) => o.slice(0, 200)).join(' | ')}` : '') + (t.prices.length ? `\n  - prices: ${t.prices.slice(0, 4).map((x) => x.value).join(', ')}` : '') + '\n';
}
md += `\nBlog posts quoting prices (prices are as of the post date):\n\n` + ts.filter((x) => x.section === 'blog').slice(0, 40).map((t) => `- ${t.url.replace(ORIGIN, '')} (${(t.page_date || '').slice(0, 10) || 'no date'}): ${t.prices.slice(0, 3).map((x) => x.value).join(', ')}`).join('\n') + '\n';
// ---- key facts appendix (from api JSON) ----
{
  const ap = (f) => { try { return JSON.parse(fs.readFileSync(path.join(OUT, 'api', f), 'utf8')); } catch { return null; } };
  const offers = ap('offers.php.json') || []; const veh = ap('vehicles.php.json') || []; const locs = ap('locations.php.json') || [];
  let k = `\n## Key facts for the bot (from the site's own API, ${new Date().toISOString().slice(0, 10)})\n\n### Current offers (api/offers.php.json, /offers page) — no end dates published; treat as perishable\n\n`;
  for (const o of offers) k += `- **${o.title}** (${o.type})${o.expiry ? ' — "' + o.expiry + '"' : ' — no expiry shown'}: ${String(o.description || '').replace(/\s+/g, ' ').slice(0, 220)}${Array.isArray(o.terms) && o.terms.length ? ' Points: ' + o.terms.join('; ') : ''}\n`;
  k += `\nNo "Service Offers" are published (tab is empty).\n\n### Model price ranges (api/vehicles.php.json; ex-showroom "priceRange" vs "onRoadRange")\n\n| model | ex-showroom range | on-road range | variants |\n|---|---|---|---|\n`;
  for (const v of veh) k += `| ${v.name} | ${v.priceRange || ''} | ${v.onRoadRange || ''} | ${(v.variants || []).length} |\n`;
  k += `\n### Showrooms / workshops (api/locations.php.json → locations.json)\n\n| name | category | address | phone | hours |\n|---|---|---|---|---|\n`;
  for (const l of locs) k += `| ${l.name} | ${l.category} | ${l.address}, ${l.area}, ${l.city} ${l.pincode} | ${(l.phones || []).join(', ')} | ${l.hours} |\n`;
  k += `\n### Warnings\n\n- /events lists events dated **2024** (Monsoon camp July 15-30 2024, etc.) — stale; do not present as upcoming.\n- /contact says "Mon-Sun: 9:00 AM - 7:30 PM" while location cards say showrooms 09:30 AM – 07:30 PM (some 07:00 PM) and workshops 08:30 AM – 07:30 PM.\n- Blog posts (957) quote prices as of their publish date — older than the vehicles API; prefer api/vehicles.php.json for prices.\n- /insurance is only reachable via in-app navigation (direct URL → 403, see Server quirks).\n`;
  md += k;
}
fs.writeFileSync(path.join(OUT, 'CRAWL_README.md'), md);
console.log('built:', { urls: allUrls.length, pages: pages.length, status, pdfs: pdfUrls.length, archives: archives.length, topics: Object.keys(topicsOut).length, ts: ts.length, counts });
