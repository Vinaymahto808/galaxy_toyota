// Query normalisation for Delhi-NCR callers (Galaxy Toyota KB). Chosen by the offline retrieval eval (kb/eval, docs/KB_EVAL.md):
//   * Devanagari -> English: STT writes Hindi and English loan words in Devanagari ("ऑन रोड", "माइलेज", "सर्विस")
//   * model names: data/structured/model_aliases.json + STT spellings from the calls ("high rider", "hybrider", "icross",
//     "high cross", "crystal") -> "Toyota <Model>", and the detected model keys (metadata filter)
//   * Roman Hinglish words (kitne, kahan, baje, average ...) and the ACR repair list (search/hinglish.js)
//   * call-taxonomy synonyms (calls_work/TOP_INTENTS.md): the customer's word -> the words the website uses
// Applied to queries only (lexical and vector side), never to stored text. Deterministic, ~0.1 ms.
import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { ROOT_DIR } from "../config.js";
import { expandQuery as repairExpand } from "./hinglish.js";

export const MODEL_NAMES = {
  glanza: "Glanza", taisor: "Urban Cruiser Taisor", rumion: "Rumion", hyryder: "Urban Cruiser Hyryder",
  ebella: "Urban Cruiser Ebella", crysta: "Innova Crysta", hycross: "Innova Hycross", fortuner: "Fortuner",
  legender: "Fortuner Legender", hilux: "Hilux", camry: "Camry", vellfire: "Vellfire", lc300: "Land Cruiser 300",
};
const EXTRA_ALIASES = {
  hyryder: ["high rider", "hi rider", "highrider", "hybrider", "hyrider", "hairider", "हाई राइडर", "हाइ राइडर", "हाई रायडर", "urban cruiser"],
  hycross: ["high cross", "hi cross", "hi-cross", "icross", "i cross", "highcross", "हाई क्रॉस", "हाइ क्रॉस", "हाईक्रास", "innova high cost"],
  crysta: ["crystal", "kristal", "innova crystal", "क्रिस्टल"],
  fortuner: ["fortunner", "फॉर्चुनर", "फार्चूनर"],
  ebella: ["ibella", "e vella", "ev"],
  lc300: ["lc 300", "lc"],
  legender: ["legend", "लिजेंडर"],
  glanza: ["glance", "ग्लांज़ा"],
  vellfire: ["velfaire", "वेलफ़ायर"],
  camry: ["kemri", "केमरी"],
};

const INNOVA = ["innova", "इनोवा", "इन्नोवा"];
let ALIASES = null;
/** [alias, model_key][] longest first ("fortuner legender" before "fortuner"). */
export function modelAliases() {
  if (ALIASES) return ALIASES;
  const map = {};
  const file = process.env.KB_MODEL_ALIASES || resolve(ROOT_DIR, "../data/structured/model_aliases.json");
  if (existsSync(file)) {
    try { for (const a of JSON.parse(readFileSync(file, "utf8"))) (map[a.model_key] ??= []).push(String(a.alias).toLowerCase()); } catch { /* fall back to built-ins */ }
  }
  for (const [k, v] of Object.entries(EXTRA_ALIASES)) (map[k] ??= []).push(...v);
  // "Innova" alone is both Innovas (2026-12-16; model_aliases.json, shared with the bot, says Crysta): see detectModels
  for (const k of Object.keys(map)) map[k] = map[k].filter((a) => !INNOVA.includes(a));
  for (const [k, n] of Object.entries(MODEL_NAMES)) (map[k] ??= []).push(n.toLowerCase(), k);
  ALIASES = Object.entries(map).flatMap(([k, as]) => [...new Set(as)].map((a) => [a, k])).sort((a, b) => b[0].length - a[0].length);
  return ALIASES;
}

const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
/** Model keys named in a text (word-bounded; Devanagari aliases by substring). */
export function detectModels(text) {
  let t = " " + String(text).toLowerCase().replace(/[^\p{L}\p{N}\p{M}]+/gu, " ") + " ";
  const found = [];
  for (const [alias, key] of modelAliases()) {
    if (alias.length < 2 || alias === "ev" || alias === "lc") {
      if (!new RegExp(`(^|\\s)${esc(alias)}(\\s|$)`).test(t)) continue;
    } else if (!t.includes(" " + alias.replace(/[^\p{L}\p{N}\p{M}]+/gu, " ").trim() + " ") && !(/[ऀ-ॿ]/.test(alias) && t.includes(alias))) continue;
    if (!found.includes(key)) found.push(key);
    t = t.split(alias).join(" ");
  }
  if (INNOVA.some((a) => t.includes(` ${a} `)) && !found.includes("crysta") && !found.includes("hycross")) found.push("crysta", "hycross");
  return found;
}

export const DEVANAGARI = {
  "कीमत": "price", "कितने": "price", "कितना": "price how much", "कितनी": "price how much", "दाम": "price", "प्राइस": "price", "रेट": "price rate",
  "ऑन रोड": "on road", "ऑनरोड": "on road", "ओन रोड": "on road", "एक्स शोरूम": "ex-showroom", "शोरूम": "showroom",
  "सर्विस": "service", "सर्विसिंग": "service", "वर्कशॉप": "workshop service", "बीमा": "insurance", "इंश्योरेंस": "insurance", "इन्शुरन्स": "insurance",
  "क्लेम": "claim", "एक्सीडेंट": "accident", "रिन्यू": "renew renewal", "पॉलिसी": "policy", "पता": "address", "एड्रेस": "address",
  "कहां": "where address location", "कहाँ": "where address location", "कहा": "where location", "नजदीक": "nearest", "पास": "near",
  "टेस्ट ड्राइव": "test drive", "ड्राइव": "drive", "माइलेज": "mileage", "एवरेज": "mileage average", "वारंटी": "warranty", "गारंटी": "warranty",
  "ऑफर": "offer", "डिस्काउंट": "discount", "छूट": "discount", "ईएमआई": "emi", "किस्त": "emi", "लोन": "loan", "फाइनेंस": "finance",
  "डाउन पेमेंट": "down payment", "कलर": "colour", "रंग": "colour", "ऑटोमैटिक": "automatic", "मैनुअल": "manual", "डीजल": "diesel",
  "पेट्रोल": "petrol", "हाइब्रिड": "hybrid", "सीएनजी": "cng", "इलेक्ट्रिक": "electric", "वेरिएंट": "variant", "मॉडल": "model", "सीटर": "seater seating",
  "सीट": "seat", "बुकिंग": "booking", "बुक": "book", "एक्सचेंज": "exchange", "पुरानी": "old used", "गाड़ी": "car", "गाडी": "car",
  "बजे": "timings", "खुलता": "open timings", "खुला": "open", "बंद": "closed", "संडे": "sunday", "रविवार": "sunday", "टाइमिंग": "timings",
  "पिकअप": "pickup", "ड्रॉप": "drop", "डेंट": "dent", "पेंट": "paint", "बॉडी शॉप": "body shop", "बैटरी": "battery", "टायर": "tyre",
  "ब्रेक": "brake", "वॉश": "wash", "धुलाई": "wash", "कोटिंग": "coating", "पार्ट्स": "parts", "एक्सेसरीज": "accessories", "फीचर": "features",
  "सनरूफ": "sunroof", "एयरबैग": "airbags", "वेटिंग": "waiting delivery", "डिलीवरी": "delivery", "कमर्शियल": "commercial", "टैक्सी": "taxi",
  "नंबर": "number phone", "व्हाट्सएप": "whatsapp", "कंपनी": "company", "लॉन्च": "launch", "रजिस्ट्रेशन": "registration", "आरटीओ": "rto",
  "एसी": "ac air conditioner", "ठंडा": "cooling", "आवाज": "noise", "खराब": "faulty repair", "रोड साइड": "roadside assistance", "डेप": "depreciation",
  "सस्पेंशन": "suspension repair", "कैशलेस": "cashless insurance claim", "स्टार्ट नहीं": "not starting battery roadside", "प्रीमियम": "premium", "एयरबैग": "airbags",
  "मोती नगर": "moti nagar", "द्वारका": "dwarka", "ओखला": "okhla", "लाजपत नगर": "lajpat nagar", "शालीमार": "shalimar", "नरेला": "narela", "आजादपुर": "azadpur",
  "नजफगढ़": "najafgarh", "गोकलपुरी": "gokalpuri", "मुंडका": "mundka", "राजापुरी": "rajapuri", "छतरपुर": "chattarpur", "गुड़गांव": "gurgaon",
  "फ्री": "free", "खर्चा": "cost", "चार्ज": "charges", "यूज्ड": "used", "सेकंड हैंड": "used second hand", "कैंटीन": "canteen csd",
};
export const HINGLISH = {
  kitne: "price", kitna: "price", kitni: "price", "kitne ki": "price", daam: "price", keemat: "price", rate: "price",
  "on road": "on-road price rto registration insurance", onroad: "on-road price", "ex showroom": "ex-showroom price",
  average: "mileage", chalti: "mileage", khulta: "open timings", baje: "timings", band: "closed", kahan: "where address location",
  kidhar: "where address location", paas: "near nearest", milegi: "delivery available", waiting: "waiting delivery",
  emi: "emi loan finance", kist: "emi", loan: "loan finance", "down payment": "down payment loan", seater: "seating capacity seater",
  rang: "colour", color: "colour", automatic: "automatic transmission", manual: "manual transmission", gaadi: "car", gadi: "car",
  purani: "old used exchange", exchange: "exchange old car", bima: "insurance", insurance: "insurance policy", renew: "renewal insurance",
  claim: "insurance claim", "test drive": "test drive", "body shop": "body shop dent paint", dent: "dent paint body shop",
  service: "service maintenance", servicing: "service maintenance", pickup: "pickup drop doorstep", wash: "wash cleaning",
  sunroof: "sunroof", features: "features", launch: "launch new model", taxi: "commercial taxi", commercial: "commercial taxi",
  canteen: "csd canteen", corporate: "corporate offer", discount: "discount offer", offer: "offer discount",
};
export const SYNONYMS = [
  [/on ?road|ऑन ?रोड/i, "on-road price ex-showroom RTO registration insurance"],
  [/price|kitn|कितन|कीमत|daam|cost/i, "ex-showroom price lakh variants"],
  [/waiting|वेटिंग|kab tak|कब तक|deliver/i, "waiting period delivery"],
  [/emi|ईएमआई|loan|लोन|finance|फाइनेंस/i, "EMI car loan finance interest rate down payment"],
  [/address|kahan|कहां|कहाँ|location|showroom kaha|branch/i, "address location showroom phone timings"],
  [/timing|baje|बजे|khul|खुल|sunday|संडे|open/i, "timings hours open AM PM"],
  [/warranty|वारंटी|guarantee/i, "warranty years km extended warranty"],
  [/insurance|बीमा|इंश्योरेंस|bima|claim|क्लेम/i, "insurance claim renewal premium policy"],
  [/mileage|average|माइलेज|एवरेज/i, "mileage km/l ARAI fuel efficiency"],
  [/service|सर्विस/i, "service maintenance workshop book service"],
  [/test drive|टेस्ट ड्राइव/i, "test drive book showroom home"],
  [/exchange|एक्सचेंज|purani|पुरानी/i, "exchange old car evaluation U-Trust"],
  [/colou?r|कलर|रंग/i, "colours colour options"],
  [/seat|सीट/i, "seating capacity seater"],
];

/**
 * @param {string} q
 * @param {{translit?:boolean, models?:boolean, hinglish?:boolean, synonyms?:boolean}} [o] all on by default
 * @returns {{text:string, models:string[]}} text = the query + appended English terms; models = model keys named
 */
export function normalizeQuery(q, o = { translit: true, models: true, hinglish: true, synonyms: true }) {
  const base = String(q || "").normalize("NFKC").toLowerCase().replace(/[?!.,।]+/g, " ").replace(/\s+/g, " ").trim();
  const extra = [];
  if (o.translit) for (const [k, v] of Object.entries(DEVANAGARI)) if (base.includes(k)) extra.push(v);
  const models = o.models ? detectModels(base) : [];
  for (const m of models) extra.push(`Toyota ${MODEL_NAMES[m]}`);
  if (o.hinglish) {
    const padded = ` ${base.replace(/[^\p{L}\p{N}\p{M}\s]/gu, " ")} `;
    for (const [k, v] of Object.entries(HINGLISH)) if (padded.includes(` ${k} `)) extra.push(v);
    const rep = repairExpand(base);
    if (rep.length > base.length) extra.push(rep.slice(base.length));
  }
  if (o.synonyms) for (const [re, v] of SYNONYMS) if (re.test(base)) extra.push(v);
  const words = [...new Set(extra.join(" ").split(/\s+/).filter(Boolean))];
  return { text: words.length ? `${base} ${words.join(" ")}` : base, models };
}
