// Passage tags, the relevance gate and the `department` search parameter (2026-12-16). No model is loaded: the API part runs
// on the lexical path (KB_LOCAL_MODEL=none), the gate part gets its cosines by hand.
process.env.KB_LOCAL_MODEL = "none";
process.env.KB_QUERY_PROVIDER = "local";
const { test } = await import("node:test");
const assert = (await import("node:assert/strict")).default;
const { tagPassage, passageModels } = await import("../src/search/tags.js");
const { analyseQuery, select } = await import("../src/search/gate.js");
const { detectModels } = await import("../src/search/normalize.js");
const { KnowledgeStore } = await import("../src/store/sqlite.js");
const { createApp } = await import("../src/server.js");
const { websites } = await import("../src/config.js");
const { stripPrices, variantFuel } = await import("../src/sources/galaxy_toyota.js");

const faq = (title, text, canonical = "", cat = "sales") => ({ url: `https://x/__knowledge_faq/${cat}/${title.length}${text.length}`, canonical, title, text, page_type: "website_qa" });

test("cars: Innova alone is both Innovas, Legender is not the Fortuner", () => {
  assert.deepEqual(detectModels("Innova ka price").sort(), ["crysta", "hycross"]);
  assert.deepEqual(detectModels("इनोवा की कीमत").sort(), ["crysta", "hycross"]);
  assert.deepEqual(detectModels("Innova Crysta ka price"), ["crysta"]);
  assert.deepEqual(detectModels("innova hycross"), ["hycross"]);
  assert.deepEqual(passageModels("Toyota Fortuner Legender"), ["legender"]);
  assert.deepEqual(passageModels("The Toyota Hyryderis exclusively a 5-seater"), ["hyryder"]);
});

test("tags: car from title, answer, then source URL; department from the question", () => {
  const a = tagPassage(faq("What is the seating capacity?", "The Legender is a 7-seater SUV."));
  assert.deepEqual([a.models, a.scope, a.implied], [["legender"], "model", true]);
  assert.deepEqual(tagPassage(faq("Is the E variant enough for city driving?", "Yes, it is.", "https://x/blog/toyota-hyryder-models/")).models, ["hyryder"]);
  assert.deepEqual(tagPassage(faq("Can I skip a scheduled service?", "No.", "https://x/blog/toyota-camry-service/")).models, []);
  assert.equal(tagPassage(faq("Which Toyota SUV is best?", "The Hyryder and the Taisor.")).scope, "multi");
  assert.equal(tagPassage(faq("Is Glanza maintenance affordable?", "Yes.")).department, "service");
  assert.equal(tagPassage(faq("Are genuine Toyota parts used?", "Yes.")).department, "parts");
  assert.equal(tagPassage(faq("What is the minimum down payment?", "10%")).department, "finance");
  assert.equal(tagPassage({ url: "https://x/insurance#a", title: "Claim", text: "", page_type: "insurance" }).department, "insurance");
  assert.equal(tagPassage({ url: "https://x/u-trust/used-crysta-2023", title: "Used Innova Crysta", text: "", page_type: "used" }).department, "used");
});

const hit = (id, p, cosine = 0.85) => ({ chunk_id: id, page_id: id, heading: "", score: cosine, ...p, cosine, rrf: 1 / (60 + id), tags: tagPassage(p) });
const run = (q, hits, o = {}) => select(q, hits, { k: 5, minCos: 0.77, known: (w) => (/^(flight|iphone)$/.test(w) ? 0 : 50), ...o });

test("gate: off-topic, other makes and content-free questions get nothing", () => {
  const hits = [hit(1, faq("Best Toyota price?", "Price and booking at the showroom, best match")), hit(2, faq("What is the Toyota Glanza price?", "Ask us"))];
  for (const q of ["pizza recipe batao", "aaj mausam kaisa hai", "who won the cricket match", "flight ka price", "iPhone ki keemat", "Maruti Swift ki price", "haan ji", "", "Fortuner: aaj mausam kaisa hai", "क्रिकेट मैच कितने बजे है"]) {
    assert.deepEqual(run(q, hits).results, [], q);
  }
  assert.equal(analyseQuery("maine cibil check nahi kiya").reason, "");   // "kiya" (did) is not the make Kia
  assert.equal(analyseQuery("purani Maruti Swift exchange karni hai").reason, "");
});

test("gate: one car's answer serves neither a general question nor another car", () => {
  const legender = hit(1, faq("What is the seating capacity?", "The Legender is a 7-seater SUV.")), fort = hit(2, faq("What is the seating capacity of the Fortuner?", "Seven seats."));
  const multi = hit(3, faq("Which Toyota models are 7 seaters?", "Rumion and Fortuner seat seven."));
  assert.deepEqual(run("seating capacity kitni hai", [legender, fort]).results, []);
  assert.deepEqual(run("7 seater kaun si hai", [legender, fort, multi]).results.map((h) => h.chunk_id), [3]);
  assert.deepEqual(run("Fortuner mein kitni seat hai", [legender, fort]).results.map((h) => h.chunk_id), [2]);
});

test("gate: a service complaint never gets a sales answer; cosine and department limits hold", () => {
  const sales = hit(1, faq("Does the Toyota Hyryder have a good AC?", "Rear AC vents cool the cabin.")), salesGen = hit(2, faq("Do Toyota cars have AC vents?", "Rear AC cooling vents."));
  const svc = hit(3, faq("Is AC repair done?", "AC cooling is inspected and repaired.", "", "service"));
  assert.deepEqual(run("AC cooling nahi kar raha", [sales, salesGen, svc]).results.map((h) => h.chunk_id), [3]);
  assert.deepEqual(run("AC cooling nahi kar raha", [{ ...svc, cosine: 0.7 }]).results, []);
  assert.deepEqual(run("AC repair", [svc], { department: ["insurance"] }).results, []);
});

test("data: prices leave the crawled pages, a variant's name decides its fuel", () => {
  assert.equal(stripPrices("Check the Toyota Innova Crysta on-road price in New Delhi for 2026, starting from ₹18.85 lakh. Explore Crysta variants."), "Explore Crysta variants.");
  assert.equal(stripPrices("₹19.18 Lakh*"), "");
  assert.equal(stripPrices("The Premium MPV. Starting from₹19.18 Lakh*"), "The Premium MPV.");
  assert.equal(variantFuel({ name: "CNG S", fuel_type: "petrol" }), "cng");
  assert.equal(variantFuel({ name: "ZX(O) Hybrid LE", fuel_type: "petrol" }), "hybrid");
  assert.equal(variantFuel({ name: "E", fuel_type: "petrol" }), "petrol");
});

test("API: department filter, tags in the answer, gate=0 keeps the old search, old databases are tagged on open", async () => {
  const s = new KnowledgeStore(":memory:");
  s.upsertWebsite(websites.galaxy_toyota);
  const put = (p) => s.replacePage({ websiteId: "galaxy_toyota", page: { url: p.url, canonical: p.canonical, title: p.title, description: "", pageType: p.page_type, lang: "en", contentHash: p.url }, chunks: [{ index: 0, heading: p.title, text: p.text, hash: p.url, vec: Float32Array.from([1, 0]) }], model: "m", dim: 2, jobId: 1 });
  put(faq("What does brake repair cost?", "The service team gives the brake repair estimate.", "", "service"));
  put(faq("Does the Toyota Hyryder have good brakes?", "The Hyryder has disc brakes."));
  const srv = createApp({ store: s, jobs: {} }).listen(0, "127.0.0.1");
  await new Promise((r) => srv.once("listening", r));
  const get = async (p) => { const r = await fetch(`http://127.0.0.1:${srv.address().port}/api/knowledge/search?` + new URLSearchParams({ website: "galaxy_toyota", k: "5", ...p })); return { status: r.status, ...(await r.json()) }; };
  const a = await get({ q: "brake repair", department: "service" });
  assert.equal(a.results.length, 1);
  assert.equal(a.results[0].department, "service");
  assert.ok(!("tags" in a.results[0]) && !("page_id" in a.results[0]));
  assert.equal((await get({ q: "brake repair", department: "insurance" })).results.length, 0);
  assert.equal((await get({ q: "brake", department: "nonsense" })).status, 400);
  assert.equal((await get({ q: "pizza recipe brake" })).results.length, 0);
  assert.ok((await get({ q: "brake", gate: "0" })).results.length >= 1);
  s.db.exec("DELETE FROM chunk_tags");
  assert.equal(s._backfillTags(), 2);
  srv.close(); s.close();
});
