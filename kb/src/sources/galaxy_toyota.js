// Galaxy Toyota knowledge corpus (used by scripts/ingest_toyota.js and the offline eval in kb/eval): every source the KB should know, as clean per-document markdown.
//   * crawl/pages.jsonl   main site pages (no blog, no legal), cleaned: site-wide boilerplate lines dropped, the page's
//                         own h1/h2/h3 restored as markdown headings, short label/value lines joined into one paragraph
//   * crawl/pdfs/*.txt    model brochures (pdftotext -layout): column runs split, garbled glyph lines dropped
//   * data/structured     models / variants+prices / specifications / offers / dealers / EMI / contact as readable text
//   * human_bot/data/fastpath_rows.json   the vetted call Q&A rows (answer-first index, page_type "qa_call")
// Each doc: {id, url, title, page_type, models[], source, markdown, plain}. `plain` = the text without restored headings
// (what the old ingest_crawl.js path produced), used for the "current fixed-size" baseline.
import { createHash } from "node:crypto";
import { readFileSync, existsSync } from "node:fs";
import { resolve } from "node:path";

// project root (D:galaxy_toyota_bot): kb/ sits inside it
export const PROJECT = process.env.KB_PROJECT_DIR || resolve(import.meta.dirname, "../../..");
const P = (...a) => resolve(PROJECT, ...a);
const readJson = (f) => JSON.parse(readFileSync(f, "utf8"));

// model detection lives in the production module so the eval and the server agree
import { MODEL_NAMES, modelAliases, detectModels } from "../search/normalize.js";
export { MODEL_NAMES, modelAliases, detectModels };

// ---------------------------------------------------------------- crawl pages
const SKIP_URL = /\/(blog|privacy-policy|terms|disclaimer|sitemap)(\/|$)/;
const pageType = (url) => {
  const p = new URL(url).pathname;
  if (p === "/" ) return "home";
  if (/^\/vehicle\//.test(p) || /brochure|price-list|compare-cars|toyota-cars|urban-cruiser-ebella/.test(p)) return "product";
  if (/locations|showroom|contact/.test(p)) return "location";
  if (/^\/(service|book\/service|insurance|service-packages)/.test(p)) return "service";
  if (/offers|events/.test(p)) return "offers";
  if (/u-trust/.test(p)) return "used";
  if (/finance/.test(p)) return "finance";
  if (/faq/.test(p)) return "faq";
  if (/about|mission|dealer-principal|facilities/.test(p)) return "about";
  return "page";
};
const norm = (s) => String(s).toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");
const splitCamel = (s) => s.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/&(\S)/g, "& $1");

// Prices come only from data/structured (pricing.json). The website's own pages carry old ones beside the new ("starting from
// ₹18.85 lakh" in the page intro, ₹19.18 lakh in the table): every price goes out of the car, price-list and showroom pages
// (2026-12-16). Kept: used cars (the price is the listing), offers and finance pages.
const PRICE = /₹\s?[\d.,]+\s*(?:lakhs?|crores?|cr|L)\b\s*\*?/gi;
const KEEPS_PRICE = /\/(u-trust|offers|finance)/;
export function stripPrices(line) {
  if (line.search(PRICE) < 0) return line;
  const out = line.split(/(?<=[a-z*][.!?])\s+(?=[A-Z])/).map((s) => {
    if (s.search(PRICE) < 0) return s;
    return s.replace(PRICE, "").trim().length > 40 && !/^starting from/i.test(s) ? "" : s.replace(/starting from/i, "").replace(PRICE, "").trim();
  }).filter((s) => /[\p{L}\p{N}]/u.test(s)).join(" ").trim();
  return out;
}

function crawlPages() {
  const rows = readFileSync(P("crawl/pages.jsonl"), "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l));
  const byUrl = new Map();
  for (const r of rows) {
    const url = (r.final_url || r.url).replace(/\/$/, "") || r.url;
    if (String(r.status) !== "200" || r.soft_404 === true || String(r.soft_404) === "True") continue;
    if (SKIP_URL.test(new URL(url).pathname) || (r.main_text || "").length < 120) continue;
    if (!byUrl.has(url)) byUrl.set(url, r);
  }
  // site-wide boilerplate: a line on >= 25% of pages (menus, CTAs) is not knowledge
  const freq = new Map();
  for (const r of byUrl.values()) for (const l of new Set(r.main_text.split("\n").map((x) => x.trim()).filter(Boolean))) freq.set(l, (freq.get(l) ?? 0) + 1);
  const boiler = new Set([...freq].filter(([l, n]) => n >= Math.max(4, byUrl.size * 0.25) && l.length < 120).map(([l]) => l));
  const NAV = /^(book test drive|request quote|overview|exterior|interior|performance|safety|tech|specs|variants|colors|colours|explore in detail|(exterior|interior|safety) gallery|compare variants|model highlights|about the vehicle|ride & handling|comfort & convenience|safety & peace of mind|starting|read more|view details|get directions|call now|enquire now|submit|\d{1,2}|variant \d+)$/i;
  const docs = [];
  for (const [url, r] of byUrl) {
    const heads = new Map();
    for (const [lvl, list] of [[2, r.h1], [2, r.h2], [3, r.h3]]) for (const h of list || []) if (!heads.has(norm(h))) heads.set(norm(h), lvl);
    const bare = KEEPS_PRICE.test(url) ? (l) => l : stripPrices;
    const lines = r.main_text.split("\n").map((l) => bare(l.trim())).filter((l) => l && !boiler.has(l) && !NAV.test(l));
    const md = [], plain = [];
    let run = [];   // consecutive short lines -> one "a · b · c" paragraph (spec label/value pairs, feature lists)
    const flush = () => { if (run.length) { const p = run.join(" · "); md.push(p); plain.push(p); run = []; } };
    for (const l of lines) {
      const lvl = heads.get(norm(l));
      if (lvl && l.length < 80 && norm(l) !== norm(r.title || "")) {
        flush();
        md.push(`${"#".repeat(lvl)} ${splitCamel(l)}`);
        plain.push(splitCamel(l));
        continue;
      }
      if (l.length <= 45 && !/[.!?]$/.test(l)) { run.push(l); continue; }
      flush();
      md.push(l); plain.push(l);
    }
    flush();
    // a car page without its price table is not the "On Road Price" page any more
    const title = (r.title || r.h1?.[0] || url).split("|")[0].trim().replace(/^(.*?) On Road Price in .*$/i, /\/vehicle\//.test(url) ? "$1 features, interior, exterior and safety" : "$&");
    const desc = r.meta_description ? bare(r.meta_description.trim()) : "";
    docs.push({
      id: url, url, title, page_type: pageType(url), source: "crawl",
      models: detectModels(url.replace(/[-/]/g, " ") + " " + (r.h1?.[0] || "")),
      markdown: `# ${title}\n\n${desc ? desc + "\n\n" : ""}${md.join("\n\n")}`,
      plain: `${title}\n\n${desc ? desc + "\n\n" : ""}${plain.join("\n\n")}`,
    });
  }
  return docs;
}

// ---------------------------------------------------------------- brochures
function brochures() {
  const meta = readFileSync(P("crawl/pdfs.jsonl"), "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l));
  const docs = [];
  for (const m of meta) {
    if (!m.text_file || !/assets\/brochure\//.test(m.url)) continue;
    const f = P("crawl", m.text_file);
    if (!existsSync(f)) continue;
    const raw = readFileSync(f, "utf8");
    const segs = [];
    for (const line of raw.split(/\r?\n/)) {
      if (!line.trim()) { segs.push(""); continue; }
      for (const s of line.split(/\s{3,}/)) {
        const t = s.trim();
        if (!t) continue;
        const letters = (t.match(/[A-Za-z0-9₹.,:;()/%&'\- ]/g) || []).length;
        if (letters / t.length < 0.85) continue;                 // garbled glyph runs ("$ZHVÖH", "*SVXYRIV...")
        if (/^[A-Z0-9]{6,}$/.test(t) && !/\d/.test(t)) continue;
        segs.push(t);
      }
    }
    const paras = segs.join("\n").split(/\n{2,}/).map((p) => p.replace(/\s*\n\s*/g, " ").trim()).filter((p) => p.length > 2);
    // ALL-CAPS short paragraphs are the brochure's own section titles
    const md = paras.map((p) => (/^[A-Z0-9 .,&'\-]{4,60}$/.test(p) && /[A-Z]{3}/.test(p) ? `## ${p}` : p));
    const name = m.url.split("/").pop().replace(/\.pdf$/, "").replace(/^toyota-/, "").replace(/-/g, " ");
    const title = `Toyota ${name.replace(/\b\w/g, (c) => c.toUpperCase())} Brochure`;
    docs.push({ id: m.url, url: m.url, title, page_type: "brochure", source: "brochure", models: detectModels(name),
      markdown: `# ${title}\n\n${md.join("\n\n")}`, plain: `${title}\n\n${paras.join("\n\n")}` });
  }
  return docs;
}

// ---------------------------------------------------------------- structured data
/** The variant's own name decides ("CNG S" was listed as petrol on the site's API). */
export const variantFuel = (v) => (/\bCNG\b/i.test(v.name) ? "cng" : /\bhybrid\b/i.test(v.name) ? "hybrid" : v.fuel_type);
const lakh = (n) => (n >= 1e7 ? `₹${(n / 1e7).toFixed(2)} crore` : `₹${(n / 1e5).toFixed(2)} lakh`);
function structured() {
  const S = (f) => readJson(P("data/structured", f));
  const models = S("models.json"), variants = S("variants.json"), pricing = S("pricing.json"), specs = S("specifications.json");
  const offers = S("offers.json"), dealers = S("dealers.json"), emi = S("emi_config.json"), bu = S("business_units.json")[0];
  const docs = [];
  const add = (d) => { d.plain = d.markdown.replace(/^#+ /gm, ""); docs.push(d); };
  for (const m of models) {
    const name = m.name;
    const vs = variants.filter((v) => v.model_key === m.model_key);
    const lines = vs.map((v) => {
      const p = pricing.find((x) => x.model_key === m.model_key && x.variant_key === v.variant_key);
      return `- ${name} ${v.name}: ${[variantFuel(v), v.transmission, v.engine].filter(Boolean).join(", ")}${p ? ` — ex-showroom ${p.city} ${lakh(p.price)}` : ""}`;
    });
    const dated = pricing.find((x) => x.model_key === m.model_key)?.effective_from || m.fetched || "";
    const md = [`# ${name}: price, variants, mileage and key facts`,
      `${name} (${m.body_type}) at Galaxy Toyota, Delhi. ${m.tagline || ""}. ${m.short_description || ""}`,
      `## ${name} price`,
      `${name} ex-showroom price in Delhi: ${m.price_range_text}${dated ? ` (website price list of ${dated})` : ""}. On-road price (reference only, includes RTO registration and insurance): ${m.on_road_range_text_reference_only || "quotation from the sales team"}. Exact on-road price depends on variant and city; the sales team shares the quotation.`,
      `## ${name} variants and ex-showroom prices`, lines.join("\n"),
      `## ${name} engine, mileage, seating`,
      `Fuel: ${(m.fuel_types || []).join(", ")}. Engine: ${m.engine_text}. Transmission: ${m.transmission_text}. Mileage (ARAI): ${m.mileage_text}. Seating capacity: ${m.seating_capacity} seater. Airbags: ${m.airbags}.`,
      `## ${name} warranty`, `Warranty: ${m.warranty_text}.`,
      `## ${name} colours`, `Colours: ${(m.colors || []).join(", ")}.`];
    add({ id: `${m.source_url}#data`, url: m.source_url, title: `${name} price & variants (Galaxy Toyota data)`, page_type: "product",
      source: "structured", models: [m.model_key], markdown: md.join("\n\n") });
    const groups = new Map();
    for (const s of specs.filter((x) => x.model_key === m.model_key)) (groups.get(s.group_title) ?? groups.set(s.group_title, []).get(s.group_title)).push(`${s.label}: ${s.value}`);
    if (groups.size) add({ id: `${m.source_url}#specs`, url: m.source_url, title: `${name} specifications`, page_type: "product", source: "structured",
      models: [m.model_key], markdown: [`# ${name} specifications`, ...[...groups].map(([g, l]) => `## ${name} ${g}\n\n${l.join(" · ")}`)].join("\n\n") });
  }
  // one line-up doc: "which cars do you have", "under 12 lakh", "7 seater"
  add({ id: "https://www.galaxytoyota.in/toyota-cars#data", url: "https://www.galaxytoyota.in/toyota-cars", title: "Toyota car line-up and price ranges: all Toyota cars (kaun kaun si gaadiyan, models list)",
    page_type: "product", source: "structured", models: [],
    markdown: `# Toyota models at Galaxy Toyota: line-up, prices, seating, fuel\n\n` + models.map((m) =>
      `- ${m.name} (${m.body_type}, ${m.seating_capacity} seater, ${(m.fuel_types || []).join("/")}): ex-showroom ${m.price_range_text}`).join("\n") });
  const SEATS_UNCONFIRMED = ["lc300"];   // models.json says 5, the website's page says 7: owner to confirm (2026-12-16)
  // "CNG mein kaun si gaadi hai", "7 seater kaun si hai": one short list per fuel and per seat count, from models.json only
  const list = (ms) => ms.map((m) => `- ${m.name} (${m.body_type}, ${m.seating_capacity} seater, ${(m.fuel_types || []).join("/")})`).join("\n");
  const listDoc = (id, title, ms) => ms.length && add({ id: `https://www.galaxytoyota.in/toyota-cars#${id}`, url: "https://www.galaxytoyota.in/toyota-cars", title,
    page_type: "product", source: "structured", models: [], markdown: `# ${title}\n\n${list(ms)}` });
  for (const f of [...new Set(models.flatMap((m) => m.fuel_types || []))]) {
    const F = f === "cng" ? "CNG" : f; listDoc(`fuel-${f}`, `Toyota cars with ${F}: which Toyota models come in ${F} (${F} mein kaun si gaadi)`, models.filter((m) => (m.fuel_types || []).includes(f)));
  }
  for (const n of [...new Set(models.map((m) => m.seating_capacity).filter(Boolean))].sort()) listDoc(`seats-${n}`, `${n} seater Toyota cars: which Toyota models are ${n} seaters (${n} seater kaun si gaadi)`, models.filter((m) => m.seating_capacity === n && !SEATS_UNCONFIRMED.includes(m.model_key)));
  for (const o of offers) {
    const name = MODEL_NAMES[o.model_key] || o.title;
    add({ id: `https://www.galaxytoyota.in/offers#${o.offer_key}`, url: "https://www.galaxytoyota.in/offers", title: `Offer: ${o.title}`, page_type: "offers",
      source: "structured", models: o.model_key ? [o.model_key] : [],
      markdown: `# ${name} offer / discount at Galaxy Toyota\n\n${o.description}\n\n${(o.terms || []).map((t) => "- " + t).join("\n")}\n\nOffer status: ${String(o.status || "").replace(/_/g, " ")}; validity and final benefit are confirmed by the sales team.` });
  }
  const dl = (d) => `${d.name} (${d.category}): ${d.address}, ${d.area}, ${d.city} ${d.pincode || ""}. Phone: ${(d.phones || []).join(", ")}. Timings: ${d.hours || "team confirms"}.${d.map_url ? ` Map: ${d.map_url}` : ""}`;
  for (const d of dealers.filter((x) => x.active !== false)) {
    add({ id: `${d.source_url}#data`, url: d.source_url, title: d.name, page_type: "location", source: "structured", models: [],
      markdown: `# ${d.name} — ${d.area} address, phone and timings\n\n${dl(d)}` });
  }
  const cats = [...new Set(dealers.map((d) => d.category))];
  add({ id: "https://www.galaxytoyota.in/locations#data", url: "https://www.galaxytoyota.in/locations", title: "All Galaxy Toyota showrooms, service centres, body shop and U-Trust",
    page_type: "location", source: "structured", models: [],
    markdown: `# Galaxy Toyota locations in Delhi NCR: showrooms, workshops (service centres), body shop, U-Trust used cars\n\n` +
      cats.map((c) => `## ${c}\n\n` + dealers.filter((d) => d.category === c && d.active !== false).map((d) => `- ${d.area}: ${d.address} — ${d.hours || ""} — ${(d.phones || []).join(", ")}`).join("\n")).join("\n\n") });
  const e = emi[0];
  add({ id: "https://www.galaxytoyota.in/finance#data", url: "https://www.galaxytoyota.in/finance", title: "Car loan, EMI and finance at Galaxy Toyota", page_type: "finance",
    source: "structured", models: [],
    markdown: `# Car loan / EMI / finance at Galaxy Toyota\n\nLender: ${e.lender}. Interest rate from ${e.min_rate}% to ${e.max_rate}% (indicative). Typical tenure ${e.default_tenure_years} years. Minimum down payment about ${e.min_down_payment_pct}% of the on-road price. EMI depends on loan amount, down payment, interest rate, tenure and the bank's approval (CIBIL); the finance team gives the exact EMI.` });
  add({ id: "https://www.galaxytoyota.in/contact#data", url: "https://www.galaxytoyota.in/contact", title: "Galaxy Toyota contact numbers", page_type: "location", source: "structured", models: [],
    markdown: `# Galaxy Toyota contact: phone, WhatsApp, email\n\nMain phone: ${bu.main_phone}. WhatsApp: ${bu.whatsapp}. Email: ${bu.email}. Website: ${bu.website}.` });
  servicesDocs(add);
  curatedDocs(add);
  return docs;
}

// ---------------------------------------------------------------- service categories (data/structured/services.json,
// built from the 2026-12-05 service-page re-crawl by crawl/tools/build_services.py): one doc per category with its
// procedures, a line-up doc, and the service packages / Smiles docs from services_offers.json
function servicesDocs(add) {
  const f = P("data/structured", "services.json");
  if (!existsSync(f)) return;
  const ORIGIN = "https://www.galaxytoyota.in";
  const svcs = readJson(f);
  for (const s of svcs) {
    const procs = s.procedures.map((p) => `### ${p.name}\n\n${p.details}`).join("\n\n");
    add({ id: `${ORIGIN}${s.path}#data`, url: `${ORIGIN}${s.path}`, title: `${s.name} (Galaxy Toyota service)`, page_type: "service",
      source: "structured", models: [],
      markdown: [`# ${s.name} — Toyota service at Galaxy Toyota`,
        `${s.summary}${s.tagline ? " " + s.tagline : ""}`,
        `Included procedures: ${s.procedures.map((p) => p.name).join(", ")}.`,
        s.about || "",
        s.includes?.length ? `What the service covers: ${s.includes.join(", ")}.` : "",
        `## ${s.name} procedures`, procs,
        s.prices?.length ? `## Prices\n\n${s.prices.join("\n")}` : `Price: not published on the website; the service advisor gives the estimate.`,
        `Book: ${ORIGIN}${s.path} (BOOK THIS SERVICE) or the Galaxy Toyota service team.`].filter(Boolean).join("\n\n") });
  }
  add({ id: `${ORIGIN}/service#data`, url: `${ORIGIN}/service`, title: "Toyota car services at Galaxy Toyota (all categories)", page_type: "service",
    source: "structured", models: [],
    markdown: `# Toyota car services at Galaxy Toyota: all service categories and procedures\n\n` +
      svcs.map((s) => `- ${s.name}: ${s.summary} Procedures: ${s.procedures.map((p) => p.name).join(", ")}.`).join("\n") });
  const of = P("data/structured", "services_offers.json");
  if (!existsSync(of)) return;
  const o = readJson(of);
  const sp = o.service_packages;
  if (sp?.packages?.length) {
    add({ id: `${ORIGIN}${sp.path}#data`, url: `${ORIGIN}${sp.path}`, title: "Toyota service packages: Essential Care, Premium Shield, Elite Protection", page_type: "service",
      source: "structured", models: [],
      markdown: [`# Galaxy Toyota service packages (pre-paid maintenance plans)`, sp.summary,
        ...sp.packages.map((k) => `## ${k.name}\n\n${k.description}. Includes: ${k.features.join(", ")}. Recommended for: ${k.recommended_for}.`),
        `## Why choose a service package\n\n${(sp.why_choose || []).map((w) => `${w.title}: ${w.text}.`).join(" ")}`,
        `## Service package FAQ\n\n${(sp.faq || []).map((q) => `${q.q} ${q.a}`).join("\n\n")}`,
        `Package prices are not published on the website; the service advisor shares them.`].join("\n\n") });
  }
  const sm = o.smiles;
  if (sm?.text) {
    add({ id: `${ORIGIN}${sm.path}#data`, url: `${ORIGIN}${sm.path}`, title: "Toyota SMILES Annual Maintenance (prepaid maintenance)", page_type: "service",
      source: "structured", models: [],
      markdown: `# ${sm.title} — ${sm.tagline}\n\n${sm.text}\n\nBenefits: ${sm.benefits.join(", ")}.\n\nSMILES is part of Galaxy Toyota's Value Added Services (maintenance plans and financing) and the service packages page. Price: not published on the website; the service advisor confirms.` });
  }
}

// ---------------------------------------------------------------- curated website facts (2026-12-15): insurance_kb.json and
// service_kb.json hold what the site says about insurance and service (pages, FAQ answers, insurance blogs), fact by fact with
// its source; until now only the fixed answers used them, the searchable index did not have them
const INS = { overview: "Toyota insurance at Galaxy Toyota (Toyota Protect)", new_insurance: "New car insurance / buy insurance (nayi insurance policy)", renewal: "Insurance renewal and No Claim Bonus (policy renew karna)",
  claim_process: "Insurance claim process after an accident (claim kaise kare)", cashless: "Cashless insurance claim and repair", documents: "Documents for insurance and claim (kaunse documents chahiye)",
  add_ons: "Insurance add-ons: zero depreciation, return to invoice, engine protector, key, consumables", contact: "Insurance contact at Galaxy Toyota" };
function curatedDocs(add) {
  const ORIGIN = "https://www.galaxytoyota.in", doc = (id, path, title, page_type, body) => add({ id: `${ORIGIN}${path}#${id}`, url: `${ORIGIN}${path}`, title, page_type, source: "structured", models: [], markdown: `# ${title}\n\n${body}` });
  const fi = P("data/structured", "insurance_kb.json");
  if (existsSync(fi)) {
    const k = readJson(fi);
    for (const [t, facts] of Object.entries(k.topics)) if (facts.length) doc(`insurance-${t}`, "/insurance", INS[t] || `Insurance: ${t}`, "insurance", facts.map((f) => `- ${f.fact}`).join("\n"));
    doc("insurance-not-published", "/insurance", "Insurance premium, discount and insurer names", "insurance",
      "The website does not publish premium amounts, discount or NCB percentages, insurer names or claim settlement time. The insurance desk gives the exact premium for the car's registration number (Request a Quote on the insurance page, or call +91 9643101006).");
  }
  const fs = P("data/structured", "service_kb.json");
  if (!existsSync(fs)) return;
  const g = readJson(fs).general;
  doc("service-booking", "/service", "How to book a Toyota service at Galaxy Toyota (service booking kaise kare)", "service", g.how_to_book.filter((f) => !/legacy|thank-you text/i.test(f.fact + (f.source_note || ""))).map((f) => `- ${f.fact}`).join("\n"));
  doc("service-interval", "/service/scheduled", "Periodic service interval: when to service a Toyota (service kab karani hai)", "service",
    `Galaxy Toyota's service booking page lists periodic services at ${g.periodic_intervals.value}, whichever comes first. The owner's manual of the car gives its exact schedule. Service prices are not published on the website; the service advisor gives the estimate.`);
  doc("roadside", "/service", "Roadside assistance: breakdown, car not starting, puncture, towing", "service", `${g.roadside_assistance.value}. Call this number if the car has broken down, will not start, has a flat tyre or needs help on the road.`);
  doc("workshop-facilities", "/facilities", "Galaxy Toyota workshop facilities and service promise", "service", `Facilities across the group: ${g.facilities.value.join(", ")}. Promise: ${g.promise.value.join(", ")}.`);
}

// ---------------------------------------------------------------- website FAQs (official FAQ page + cleaned blog FAQs,
// kb/tools/clean_website_faqs.py): one question = one document
function websiteFaqs() {
  const f = P("data/structured", "website_faqs.json");
  if (!existsSync(f)) return [];
  return readJson(f).items.map((it) => {
    const src = it.source_urls?.[0] || it.source_url, key = createHash("sha256").update(`${it.category}\n${it.question}\n${it.answer}`).digest("hex").slice(0, 24);
    const text = `${it.question}\n\n${it.answer}`;
    return { id: `https://www.galaxytoyota.in/__knowledge_faq/${it.category}/${key}`, url: src, title: it.question, page_type: "website_qa", source: "faq", models: detectModels(it.question), markdown: text, plain: text, single: it.answer };
  });
}

// ---------------------------------------------------------------- call Q&A (vetted rows only)
export function qaRows() {
  const f = P("human_bot/data/fastpath_rows.json");
  if (!existsSync(f)) return [];
  const d = readJson(f);
  return (d.rows || d).filter((r) => r.answer && r.questions?.length);
}

export function buildCorpus({ include = ["crawl", "brochure", "structured", "faq"] } = {}) {
  const out = [];
  if (include.includes("crawl")) out.push(...crawlPages());
  if (include.includes("brochure")) out.push(...brochures());
  if (include.includes("structured")) out.push(...structured());
  if (include.includes("faq")) out.push(...websiteFaqs());
  return out;
}

