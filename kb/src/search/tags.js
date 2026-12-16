// Passage tags (2026-12-16): which car(s) and which department a stored passage belongs to. Computed from title, answer and
// source URL, stored in chunk_tags (store/sqlite.js), used by the search filter and the relevance gate (search/gate.js).
//   models : [] = about no particular car
//   scope  : "general" | "model" (one or two named cars) | "multi" (three or more cars / a "which Toyota" answer)
//   implied: true when the title does not say which car ("What is the seating capacity?" -> "The Legender is a 7-seater")
// Bump TAG_VERSION after changing a rule: the store then re-tags every passage the next time it opens the database.
export const TAG_VERSION = 1;
export const DEPARTMENTS = ["sales", "service", "insurance", "parts", "finance", "used", "general"];

// longest name first; a match is taken out of the text, so "Fortuner Legender" is the Legender and not also the Fortuner.
// No closing \b: the blog text is often glued together ("Toyota Hyryderis exclusively ...").
const CARS = [
  ["legender", /\b(?:fortuner\s+)?legender/g], ["fortuner", /\bfortuner/g], ["hycross", /\b(?:innova\s+)?hy\s?cross/g], ["crysta", /\b(?:innova\s+)?crysta(?!l)/g],
  ["taisor", /\b(?:urban\s+cruiser\s+)?tai[sz]or/g], ["hyryder", /\b(?:urban\s+cruiser\s+)?hyr?ryder|\bhyrider/g], ["ebella", /\b(?:urban\s+cruiser\s+)?ebella/g],
  ["glanza", /\bglanza/g], ["rumion", /\brumion/g], ["hilux", /\bhilux/g], ["camry", /\bcamry/g], ["vellfire", /\bvell?fire/g], ["lc300", /\bland\s*cruiser|\blc\s?300/g],
];
/** Cars named in stored text or a URL. A bare "Innova" is both Innovas. */
export function passageModels(text) {
  let t = " " + String(text ?? "").toLowerCase().replace(/[-_/.#]+/g, " ").replace(/\s+/g, " ") + " ";
  const found = [];
  for (const [key, re] of CARS) { const u = t.replace(re, " "); if (u !== t) { found.push(key); t = u; } }
  if (/\binnova/.test(t) && !found.includes("crysta") && !found.includes("hycross")) found.push("crysta", "hycross");
  return found;
}

const WHICH_CAR = /\b(?:which|what|best|all|any|other)\b.{0,40}\b(?:toyota|cars?|suvs?|mpvs?|models?|sedans?|hatchbacks?|7[- ]?seaters?)\b|\btoyota (?:cars|models|suvs|mpvs)\b|\bdoes toyota (?:offer|have|sell)\b/i;

function modelTags({ url = "", canonical = "", title = "", text = "", page_type = "" }) {
  const named = passageModels(title);
  const make = (models, implied) => ({ models, implied, scope: !models.length ? "general" : models.length > 2 ? "multi" : "model" });
  if (page_type !== "website_qa") {
    const own = named.length ? named : passageModels(url);
    return make(own, false);
  }
  if (named.length) return make(named, false);
  const answer = passageModels(String(text).split(/\n\nCategory:/)[0]);
  if (answer.length) return WHICH_CAR.test(title) || answer.length > 2 ? { models: answer, implied: false, scope: "multi" } : make(answer, true);
  // nothing but the blog it came from names a car: "Is the E variant enough?" is about that car, but a dealership topic
  // ("Can I skip a scheduled service?", loan papers) is true for every car
  if (department({ url, title, text, page_type }) !== "sales") return make([], false);
  const src = passageModels(canonical);
  return src.length ? make(src, true) : make([], false);
}

const QA_DEPT = [
  ["insurance", /\binsur|\bidv\b|\bncb\b|no claim bonus|zero dep|\bclaims?\b(?!ed)/i],
  ["parts", /genuine (?:toyota )?parts|spare parts?|\baccessor/i],
  ["finance", /\bemi\b|\bloans?\b|financ|interest rate|down ?payment|\bcibil\b|credit score|pre-?approv/i],
  ["used", /u-?\s?trust|\bused (?:toyota|cars?)|pre-?owned|second[- ]hand|\bexchange\b|trade-?in|sell (?:my|your|old)/i],
  ["service", /\bservic(?:e|es|ing|ed)\b(?! tax)|\bmaintenance\b(?! cost)|\bmaintain\b|\brepairs?\b|workshop|body ?shop|denting|painting|detailing|engine oil|oil change|coolant|brake (?:pad|fluid)|tyre (?:pressure|rotation|replac|chang)|wheel alignment|battery replace|roadside|breakdown|\bexpress\b/i],
];
function department({ url = "", title = "", text = "", page_type = "" }) {
  const u = String(url).toLowerCase();
  if (page_type === "website_qa") {
    if (/\/insurance\//.test(u)) return "insurance";
    for (const [d, re] of QA_DEPT) if (re.test(title)) return d;
    return /__knowledge_faq\/service\//.test(u) ? "service" : "sales";
  }
  if (page_type === "insurance" || /\/(?:[a-z-]*insurance)/.test(u)) return "insurance";
  if (page_type === "finance" || /\/finance/.test(u)) return "finance";
  if (page_type === "used" || /u-trust/.test(u)) return "used";
  if (/accessor|genuine-parts|spare-parts/.test(u)) return "parts";
  if (page_type === "service" || /\/(?:extra-)?service|roadside|smiles/.test(u)) return "service";
  if (page_type === "product" || page_type === "brochure" || page_type === "offers" || /test-drive/.test(u)) return "sales";
  if (page_type === "location") {
    const t = `${title} ${u}`;
    const sv = /service|workshop|body ?shop|sparsh/i.test(t), sh = /showroom/i.test(t);
    return sv === sh ? "general" : sv ? "service" : "sales";
  }
  return "general";
}

/** {models, implied, scope, department} for a stored passage {url, canonical, title, text, page_type}. */
export function tagPassage(p) { return { ...modelTags(p), department: department(p) }; }
