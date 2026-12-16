// Relevance gate for /api/knowledge/search (2026-12-16). Rank fusion always returns its k best passages, and e5-small gives
// 0.77-0.84 to passages about nothing in the question ("pizza recipe batao" -> Innova Crysta brochure), so a score limit alone
// cannot say "we have nothing on this". A passage is returned only when
//   1. the question is about something a Toyota dealership answers: it names a Toyota car or a topic below, or (free text)
//      its own rare words are in the passage's title;
//   2. the passage is about the same topic, or about the car that was named;
//   3. its raw cosine reaches `minCos` (KB_GATE_MIN_COS);
//   4. it is about the car that was named, and a passage about one car never answers a question that names none.
// Anything else -> []. Rules only, no model, ~0.1 ms. Tuned on kb/eval/gate_queries.json (kb/eval/gate_eval.mjs).
import { detectModels } from "./normalize.js";

const W = (s) => new RegExp(`(?<![\\p{L}\\p{N}])(?:${s})(?![\\p{L}\\p{N}\\p{M}])`, "iu");   // whole words, Roman or Devanagari
// [name, question words, passage words, {dept, weak}]. weak = also an everyday word ("price", "timing", "number"): on its own it
// is a dealership question only when every other word of the question is known to the knowledge base ("flight ka price").
const T = [
  ["lineup", W("(?:kaun|kon|kya|which|what|sab|saari|all|list|kitn[aei])\\b.{0,30}\\b(?:gaa?di?ya+n?|gaa?dia+n?|cars?|models?|vehicles?|suvs?)|(?:cars?|models?|gaa?di?ya+n?)\\b.{0,20}\\b(?:available|bechte|sell|list|hain|range)|line-?\\s?up|(?:कौन|क्या|सभी|कितनी).{0,25}(?:गाड़ियां|गाड़ियाँ|गाड़ी|गाडी|कार|मॉडल|मॉडल्स)|(?:सस्ती|महंगी).{0,15}(?:टोयोटा|गाड़ी|कार)|(?:sabse\\s+)?(?:sast[ia]|mehngi|cheapest|affordable|budget)(?:\\s+\\w+){0,2}\\s+(?:toyota|gaa?di|cars?|suv)|(?:suv|mpv|sedan|hatchback)s?"), /line-?up|toyota models at|toyota cars? with|seater toyota cars|which toyota|best toyota (?:suv|car|model|7)|most affordable toyota/i, { dept: "sales" }],
  ["price", W("price?s?|pricing|prise|kimat|keemat|qeemat|daam|cost|costs|rates?|kharcha?|kitne\\s+(?:ka|ki|ke)|how\\s+much|on-?\\s?road|ex-?\\s?showroom|charges?|quotation|quote|mehng[aio]|sast[aio]|प्राइस|प्राइज|कीमत|क़ीमत|दाम|रेट|खर्चा?|ख़र्चा?|कितने\\s+(?:का|की|के)|ऑन\\s*रोड|एक्स\\s*शोरूम|चार्ज"), /price|₹|\bcost|charge|ex-showroom|on-?road|estimate|quotation/i, { weak: true }],
  ["finance", W("emi|emis|e\\.m\\.i|loans?|financ\\w*|kish?ts?|instal+ments?|down\\s*-?\\s*payment|interest|byaa?j|cibil|zero\\s+down|ईएमआई|इएमआई|किस्त|लोन|ब्याज|फाइनेंस|डाउन\\s*पेमेंट"), /\bemi\b|loan|financ|interest rate|down ?payment|cibil/i, { dept: "finance" }],
  ["mileage", W("mileage|milage|average|avg|kmpl|fuel\\s+(?:efficien\\w*|economy)|range|माइलेज|एवरेज|ऐवरेज|रेंज"), /mileage|km\/l|kmpl|km\/kg|fuel[- ]effici|\brange\b/i, { dept: "sales" }],
  ["seats", W("seats?|seaters?|seating|sitting|[5-8]\\s*-?\\s*(?:seater|log|logo|logon)|baith\\w*|boot|dikk?i|space|third\\s+row|legroom|सीट|सीटर|सीटें|डिग्गी|डिक्की"), /seat|boot|luggage|third[- ]row|legroom|cabin/i, { dept: "sales" }],
  ["fuel", W("cng|petrol|diesel|hybrid|electric|ev|evs|battery\\s+car|charging|fuel|सीएनजी|पेट्रोल|डीजल|डीज़ल|हाइब्रिड|इलेक्ट्रिक"), /\bcng\b|petrol|diesel|hybrid|electric|\bev\b|charging/i, { dept: "sales" }],
  ["gearbox", W("automatic|manual|amt|cvt|imt|gear\\s*box|gears?|transmission|clutch|4\\s?x\\s?[24]|4wd|awd|four\\s+(?:by\\s+(?:two|four)|wheel\\s+drive)|ऑटोमैटिक|मैनुअल|मैन्युअल|गियर"), /automatic|manual|\bamt\b|\bcvt\b|transmission|4x[24]|4×[24]|\bawd\b|wheel[- ]drive|clutch/i, {}],
  ["safety", W("air\\s?bags?|safety|safe|ncap|abs|adas|esc|isofix|hill\\s+(?:hold|assist)|एयरबैग|एयरबैग्स|सेफ्टी"), /airbag|safety|ncap|\babs\b|adas|stability control|hill|isofix/i, { dept: "sales" }],
  ["features", W("features?|sun\\s?-?roof|ventilated|cameras?|360|cruise(?!r)|carplay|android\\s+auto|touch\\s?screen|infotainment|music\\s+system|speakers?|jbl|wireless|head-?\\s?up|alloys?|ambient|connect(?:ed|ivity)?|i-?connect|interiors?|exteriors?|dashboard|crawl\\s+control|led|फीचर|फीचर्स|सनरूफ|कैमरा"), /feature|sunroof|ventilated|camera|cruise control|carplay|touchscreen|infotainment|speaker|jbl|wireless|head-?up|alloy|ambient|connect|interior|exterior|dashboard|crawl control|\bled\b/i, { dept: "sales" }],
  ["engine", W("engines?|power|torque|bhp|horsepower|cc|turbo|pickup\\s+kais\\w*|performance|tnga|off-?\\s?road(?:ing)?|इंजन|पावर"), /engine|\bps\b|\bbhp\b|torque|\bcc\b|turbo|performance|tnga|off-?road/i, {}],
  ["size", W("ground\\s+clearance|length|width|height|dimensions?|wheel\\s*base|turning\\s+radius|fuel\\s+tank|tank\\s+capacity|ग्राउंड\\s+क्लीयरेंस"), /clearance|length|width|height|dimension|wheelbase|turning radius|tank/i, { dept: "sales" }],
  ["colour", W("colou?rs?|rang|कलर|रंग|कलर्स"), /colou?r|\bwhite\b|silver/i, { dept: "sales", weak: true }],
  ["variant", W("variants?|varients?|base\\s+model|top\\s+(?:model|variant|end)|trims?|specifications?|specs?|brochures?|details?|वेरिएंट|वैरिएंट|टॉप\\s+मॉडल|बेस\\s+मॉडल|ब्रोशर"), /variant|specification|brochure/i, { weak: true }],
  ["compare", W("compare|comparison|vs|versus|difference|farak|fark|better|behtar|अंतर|फर्क|बेहतर"), /differen|compar|\bvs\b|better|versus/i, { weak: true }],
  ["offer", W("offers?|discounts?|schemes?|cashback|chhoot|benefits?|bonus|corporate|csd|canteen|ऑफर|ऑफ़र|डिस्काउंट|छूट|स्कीम|कैंटीन"), /offer|discount|benefit|bonus|scheme|corporate|\bcsd\b/i, { dept: "sales" }],
  ["delivery", W("waiting|deliver\\w*|ready\\s+stock|kab\\s+tak\\s+mil\\w*|वेटिंग|डिलीवरी|डिलिवरी"), /waiting|deliver/i, { weak: true }],
  ["launch", W("launch\\w*|upcoming|new\\s+(?:model|car|toyota|gaa?di)|nayi\\s+(?:gaa?di|car)|naya\\s+model|लॉन्च|नई\\s+गाड़ी|नया\\s+मॉडल"), /launch|all-new|new model|upcoming|toyota cars|line-?up/i, { dept: "sales" }],
  ["testdrive", W("test\\s*-?\\s*drives?|testdrive|टेस्ट\\s*ड्राइव"), /test[- ]?drive/i, { dept: "sales" }],
  ["booking", W("book|booked|booking|appointment|slot|cancel\\w*|refund|बुक|बुकिंग|कैंसिल|रिफंड"), /\bbook|appointment|schedule|cancel|refund/i, { weak: true }],
  ["place", W("showrooms?|shoroom|dealer\\w*|workshops?|service\\s+cent(?:er|re)s?|branch\\w*|outlets?|शोरूम|वर्कशॉप|ब्रांच|डीलर"), /showroom|service cent|workshop|address|locat|branch|\bnagar\b|timings/i, {}],
  ["where", W("address|addres|kahan|kahaan|kaha|kidhar|where|locations?|near\\w*|paas|nazdeek|timings?|timing|baje|khul\\w*|open|close[ds]?|band|sunday|hours|contact|number|phone|whats\\s?app|email|call|पता|एड्रेस|कहां|कहाँ|लोकेशन|नजदीक|पास|टाइमिंग|बजे|खुल\\S*|संडे|रविवार|नंबर|फोन|व्हाट्सएप"), /address|phone|timings|locat|contact|whatsapp|near|helpline|\+91/i, { weak: true }],
  ["service", W("servic\\w*|sarvis\\w*|maintenance|maintain\\w*|periodic|sarvice|सर्विस|सर्विसिंग|मेंटेनेंस|मेन्टेनेन्स"), /servic|maintenance|periodic|workshop/i, { dept: "service" }],
  ["plan", W("smiles?|amc|service\\s+packages?|maintenance\\s+(?:plan|package)s?|essential\\s+care|premium\\s+shield|elite\\s+protection"), /package|smiles|maintenance plan|essential care|elite protection/i, { dept: "service" }],
  ["problem", W("repair\\w*|kharab\\w*|problems?|dikkat|khat\\w*|awaa?z|aawaz|noise|vibrat\\w*|thand[aio]\\s+nahi\\w*|cooling\\s+nahi\\w*|garam|overheat\\w*|leak\\w*|dhuan|smoke|jhatk\\w*|start\\s+nahi|not\\s+(?:working|starting|cooling)|warning\\s+light|check\\s+engine|steering|suspension|खराब|ख़राब|रिपेयर|आवाज|आवाज़|दिक्कत|प्रॉब्लम|ठंड[ाीे]\\s+नहीं|गर्म|गरम|लीक|धुआं|धुआँ|स्टार्ट\\s+नहीं|सस्पेंशन"), /repair|diagnos|inspect|fault|\bnoise|not working|overheat|leak|suspension|mechanical|electrical/i, { dept: "service" }],
  ["ac", W("a\\.?c|air\\s*-?\\s*condition\\w*|climate\\s+control|एसी|ए\\s*सी"), /\bac\b|air[- ]?condition|climate|cooling/i, {}],
  ["brake", W("brakes?|brake\\s+pads?|ब्रेक"), /\bbrak/i, {}],
  ["battery", W("batter(?:y|ies)|बैटरी"), /batter/i, {}],
  ["tyre", W("tyres?|tires?|puncture|wheel\\s+(?:alignment|balanc\\w*)|alignment|balancing|टायर|अलाइनमेंट|पंचर|पंक्चर"), /tyre|tire|alignment|balancing|puncture|wheel/i, { dept: "service" }],
  ["oil", W("engine\\s+oil|oil(?:\\s+change)?|coolant|filters?|तेल|इंजन\\s+ऑयल|ऑयल"), /\boil\b|coolant|filter|fluid/i, { dept: "service" }],
  ["body", W("dents?|denting|paint\\w*|scratch\\w*|body\\s*shop|bumper|glass|windshield|accident\\s+repair|डेंट\\S*|पेंट\\S*|स्क्रैच|बॉडी\\s*शॉप|शीशा"), /dent|paint|scratch|body ?shop|body repair|collision|windshield|glass/i, { dept: "service" }],
  ["wash", W("wash\\w*|dhulai|clean\\w*|safai|polish\\w*|coating|ceramic|detailing|t-?\\s?gloss|anti-?\\s?rust|ppf|वॉश|वाशिंग|धुलाई|सफाई|कोटिंग|पॉलिश"), /wash|clean|polish|coating|detailing|gloss|hygiene|rust|protection film/i, { dept: "service" }],
  ["breakdown", W("break\\s?down|towing|tow|road\\s*-?\\s*side(?:\\s+assistance)?|rsa|raa?ste\\s+(?:me|mein|main)|टोइंग|ब्रेकडाउन|रोड\\s*साइड(?:\\s+असिस्टेंस)?|रास्ते\\s+में"), /roadside|breakdown|towing|\btow\b|24[/x]7|emergency assist/i, { dept: "service" }],
  ["pickup", W("pick\\s*-?\\s*up|drop|door\\s?step|ghar\\s+(?:se|par|pe)|पिकअप|ड्रॉप|घर\\s+(?:से|पर)"), /pick-?\s?up|drop|doorstep|home/i, { weak: true }],
  ["warranty", W("warrant\\w*|waranty|guarantee|gaurantee|वारंटी|गारंटी|वॉरंटी"), /warrant/i, {}],
  ["parts", W("parts?|spares?|genuine|original|पार्ट|पार्ट्स|पुर्जे"), /\bparts?\b|spare|genuine/i, { dept: "parts", weak: true }],
  ["accessories", W("accessor\\w*|seat\\s+covers?|mats?|एक्सेसरीज|एक्सेसरी"), /accessor/i, { dept: "parts" }],
  ["insurance", W("insur\\w*|inshur\\w*|bee?ma|polic(?:y|ies)|premium|idv|add-?\\s?ons?|third\\s+party|surveyor|इंश्योरेंस|इन्श्योरेंस|इंश्योरन्स|इन्शुरन्स|बीमा|पॉलिसी|प्रीमियम"), /insur|policy|premium|\bidv\b/i, { dept: "insurance" }],
  ["renewal", W("renew\\w*|expire\\w*|रिन्यू\\S*|एक्सपायर"), /renew/i, { dept: "insurance" }],
  ["claim", W("claims?|क्लेम"), /\bclaim/i, { dept: "insurance" }],
  ["cashless", W("cashless|कैशलेस"), /cashless/i, { dept: "insurance" }],
  ["ncb", W("ncb|no\\s+claim(?:\\s+bonus)?|एनसीबी"), /no claim bonus|\bncb\b/i, { dept: "insurance" }],
  ["zerodep", W("zero\\s+dep\\w*|bumper\\s+to\\s+bumper|ज़ीरो\\s+डेप\\S*"), /zero dep|depreciation/i, { dept: "insurance" }],
  ["accident", W("accident\\w*|takkar|thuk\\w*|crash|collision|एक्सीडेंट|एक्सिडेंट|टक्कर"), /accident|collision|claim|body ?shop/i, {}],
  ["documents", W("documents?|papers?|kaagaz|kagaz|pan\\s+card|aadhaa?r|kyc|डॉक्यूमेंट\\S*|कागज\\S*|पेपर"), /document|proof|\bkyc\b|aadhaa?r|papers/i, { weak: true }],
  ["registration", W("rto|registration|number\\s+plate|hsrp|rc|road\\s+tax|आरटीओ|रजिस्ट्रेशन"), /\brto\b|registration|road tax|number plate/i, { dept: "sales" }],
  ["used", W("used|u-?\\s?trust|second\\s*-?\\s*hand|pre-?\\s?owned|certified|puran[iae]|old\\s+car|exchange|bechn\\w*|bech|sell\\s+my|evaluation|resale|यूज्ड|सेकंड\\s*हैंड|पुरानी|एक्सचेंज|बेचन\\S*"), /u-trust|\bused\b|pre-owned|certified|exchange|old car|resale|evaluat/i, { dept: "used" }],
  ["commercial", W("commercial|taxi|fleet|tour|कमर्शियल|टैक्सी"), /commercial|taxi|fleet/i, { dept: "sales" }],
  ["feedback", W("complaints?|complain|shikayat|feedback|customer\\s+(?:care|support)|helpline|शिकायत|कंप्लेंट|फीडबैक"), /complain|feedback|customer support|helpline|grievance|testimonial/i, {}],
  ["company", W("galaxy(?:\\s+toyota)?|toyota|tsg|sachdev|owner|dealer\\s+principal|events?|mission|गैलेक्सी|टोयोटा"), /galaxy toyota/i, { weak: true }],
];
// our own areas (data/structured/dealers.json): "Moti Nagar mein?" is a question about that place, answered by that place's page
const AREAS = [["moti nagar", "मोती\\s*नगर"], ["dwarka", "द्वारका"], ["okhla", "ओखला"], ["lajpat nagar", "लाजपत\\s*नगर"], ["shalimar", "शालीमार"], ["narela", "नरेला"], ["azadpur", "आजादपुर|आज़ादपुर"],
  ["najafgarh", "नजफगढ़|नजफ़गढ़"], ["gokalpuri", "गोकलपुरी|गोकुलपुरी"], ["mundka", "मुंडका"], ["rajapuri", "राजापुरी"], ["cha(?:t|th)arpur|chh?att?arpur", "छतरपुर|छत्तरपुर"], ["gurgaon|gurugram", "गुड़गांव|गुरुग्राम|गुड़गाँव"]]
  .map(([en, hi]) => ({ q: W(`${en.replace(/ /g, "\\s*")}|${hi}`), p: new RegExp(en.replace(/ /g, "\\s*"), "i") }));
export const TOPICS = T.map(([name, q, p, o = {}]) => ({ name, q, p, dept: o.dept ?? "", weak: Boolean(o.weak) }));

// never a dealership question, whatever else it says ("match ka timing", "Domino's ka number")
const OFF = W("petrol\\s+pump|cricket|match|ipl|football|weather|mausam|barish|movies?|films?|songs?|gaa?na|recipes?|pizza|burger|khaana|hotels?|flights?|trains?|jokes?|chutkula|politic\\w*|election|prime\\s+minister|president|bitcoin|crypto|share\\s+(?:market|price)|stock\\s+market|iphone|samsung|laptops?|homework|poem|girlfriend|boyfriend|horoscope|rashifal|lottery|bikes?|scooty|scooters?|मौसम|क्रिकेट|मैच|पिज़्ज़ा|पिज्जा|रेसिपी|गाना|फिल्म|चुटकुला|जोक|फ्लाइट|ट्रेन|होटल|चुनाव|प्रधानमंत्री|बारिश|बाइक|स्कूटी");
// another maker's car: we have nothing on it. Only buying it second hand / giving it in exchange is our business.
const OTHER_MAKE = W("maruti|suzuki|swift|baleno|brezza|ertiga|wagon\\s?r|alto|grand\\s+vitara|fronx|invicto|hyundai|creta|venue|i20|i10|verna|alcazar|tucson|honda|amaze|elevate|tata|nexon|harrier|safari|punch|curvv|tiago|mahindra|scorpio|xuv\\s?\\d*|thar|bolero|kia|seltos|sonet|carens|carnival|mg|hector|gloster|renault|kwid|nissan|magnite|skoda|kushaq|volkswagen|virtus|taigun|jeep|compass|bmw|audi|mercedes|benz|volvo|lexus|ford|endeavour|tesla|byd|मारुति|सुजुकी|स्विफ्ट|बलेनो|ब्रेज़ा|ब्रेजा|अर्टिगा|हुंडई|क्रेटा|होंडा|टाटा|नेक्सन|महिंद्रा|स्कॉर्पियो|सेल्टोस");

// words that say nothing about the topic (question words, polite words, verbs), Roman Hinglish + English
const STOP = new Set(("a an the is are was were be am do does did can could will would should shall may i me my we our us you your it its this that these those of to in on at for from with by as and or if not no yes so too also any some all more most much many than then there here have has had get got give take make want need know tell please sir madam ji haan han nahi nahin nhi na ka ki ke ko se me mein main mai par pe tak aur ya bhi hi to toh hai hain h ho hoga hogi honge hoti hota hote tha thi the kya kyun kyu kaise kaisa kaisi kab kaun kon konsi kaunsi kaunsa konsa kis kisi kitna kitne kitni koi kuch sab sabhi mujhe mujhko hum humein hame humko aap aapka aapki aapke aapko apna apni apne mera meri mere uska uski uske iska iski iske isme ismein usme usmein isko usko ye yeh wo woh jo karo kar karna karni karne karwana karwani karwane karwa karenge karte karta karti kara krna krni do dijiye dena deni de dega dete deta lena leni lene le lo lunga liya chahiye chahie chahta chahte chahti batao bataiye bata batana batayein bolo bol dikhao milta milti milte mil milega milegi aata aati aate aa aana aaye raha rahi rahe gaya gayi gaye jaata jaati jana jaana lagta lagti lagega lagegi lagenge lage wala wali wale abhi aaj kal phir ek do teen hua hui hue ok okay hello hi namaste thanks what which who whom whose when where why how about like just one two three new best good price car cars gaadi gadi gaadiyan gaadiya toyota galaxy per km kilometre lakh rupees rupaye time din saal year years month mahine regarding order stock office available information enquiry inquiry call called want interested required").split(/\s+/));

const VERB = /(?:[aeiy]g[aei]|enge|ung[ai]|iye(?:ga)?|w[ao]na|wani|wao|rah[aie]|jaao?|sakt[aei])$/;   // Hinglish verb endings: "jayegi", "karwana"
const PLACE = new Set(["area", "place", "where", "service", "company", "booking", "testdrive", "body"]);
const DEPT_OK = { service: ["service", "parts", "general"], parts: ["parts", "service", "general"] };

const FREE_MIN_COS = 0.83;   // a question with no known topic needs a closer passage

/** What the question is about. `known(word)` = in how many stored passages a word occurs. */
export function analyseQuery(q, { known = () => Infinity } = {}) {
  const base = " " + String(q ?? "").normalize("NFC").toLowerCase().replace(/[?!,।]+/g, " ").replace(/\s+/g, " ").trim() + " ";
  const models = detectModels(base);
  const topics = TOPICS.filter((t) => t.q.test(base));
  const areas = AREAS.filter((x) => x.q.test(base));
  for (const x of areas) topics.push({ name: "area", q: x.q, p: x.p, dept: "", weak: false });
  const words = [...new Set(base.match(/[a-z][a-z0-9-]{2,}/g) ?? [])].filter((w) => !STOP.has(w) && !VERB.test(w));
  let left = base;
  for (const t of topics) left = left.replace(new RegExp(t.q.source, "giu"), " ");   // "ghar se" is a topic phrase, not two words
  const own = words.filter((w) => new RegExp(`\\b${w}\\b`).test(left) && !topics.some((t) => t.q.test(w)));
  const unknown = own.filter((w) => known(w) < 3);
  const usedTopic = topics.some((t) => t.name === "used");
  let reason = "";
  if (!models.length && OTHER_MAKE.test(base) && !usedTopic) reason = "other make";
  else if (OFF.test(base) && (!models.length || !topics.some((t) => !t.weak))) reason = "off topic";   // also "Fortuner: aaj mausam kaisa hai" (the bot puts the car talked about in front)
  else if (!models.length && !topics.some((t) => !t.weak) && topics.length && unknown.length) reason = "unknown words";
  // departments the topics point to; a topic without one ("warranty", "price") leaves the others to decide
  const depts = [...new Set(topics.map((t) => t.dept).filter(Boolean))];
  return { base, models, topics, areas, own, unknown, reason, departments: depts };
}

/** Departments to search: the caller's, or the ones the topics point to ([] = all). */
export function wantedDepartments(a, department = []) {
  if (department.length) return department;
  const d = new Set(a.departments);
  // "service ka offer", "Fortuner petrol service cost", "AC repair": the after-sales word decides over a sales word
  for (const strong of ["insurance", "used", "finance", "service", "parts"]) if (d.has(strong)) d.delete("sales");
  return [...d];
}

/** A general passage (contact, FAQ, about) fits every department; parts and service share their passages. */
export const deptOk = (tg, want) => !want.length || want.some((d) => (DEPT_OK[d] ?? [d, "general"]).includes(tg.department));

/**
 * Keep and order the fused candidates. `hits` = [{..., cosine|null, rrf, tags}] best first.
 * @returns {{results:object[], info:object}}
 */
export function select(q, hits, { k = 5, minCos = 0.8, department = [], known, analysis } = {}) {
  const a = analysis ?? analyseQuery(q, { known });
  const want = wantedDepartments(a, department);
  const info = { topics: a.topics.map((t) => t.name), models: a.models, department: want, reason: a.reason };
  if (a.reason) return { results: [], info };
  const free = !a.topics.length && !a.models.length;
  if (free && !a.own.length) return { results: [], info: { ...info, reason: "no topic" } };
  const strong = a.topics.filter((t) => !t.weak);
  const offerish = a.topics.some((t) => ["offer", "used"].includes(t.name));
  const priceAsked = a.topics.some((t) => t.name === "price");
  // "which cars do you sell": the full line-up, not the list of one fuel
  const listAll = !a.models.length && a.topics.some((t) => t.name === "lineup") && a.topics.every((t) => ["lineup", "company", "price"].includes(t.name));
  const out = [];
  for (const h of hits) {
    const tg = h.tags;
    if (h.cosine != null && h.cosine < (free ? Math.max(minCos, FREE_MIN_COS) : minCos)) continue;
    if (!modelOk(tg, a.models, offerish)) continue;
    const title = `${h.title ?? ""} ${h.heading ?? ""}`, all = `${title} ${h.text ?? ""}`;
    const inTitle = a.topics.filter((t) => t.p.test(title)).length;
    const inText = a.topics.filter((t) => t.p.test(all)).length;
    const strongHit = strong.filter((t) => t.p.test(all)).length;
    if (a.areas.length && !a.areas.some((x) => x.p.test(all)) && a.topics.every((t) => PLACE.has(t.name))) continue;   // "Dwarka showroom": Dwarka's page
    const evid = priceAsked && /₹\s?\d/.test(h.text ?? "");
    const sameCar = a.models.length > 0 && tg.models.some((m) => a.models.includes(m));
    if (free) {
      const t = title.toLowerCase();
      const shared = a.own.filter((w) => known(w) < 120 && t.includes(w.slice(0, Math.max(4, w.length - 2)))).length;
      if (!shared || a.unknown.length >= a.own.length) continue;
    } else if (!inText && !sameCar) continue;
    else if (strong.length && !strongHit && !sameCar) continue;   // only "price" shared with a service question is not enough
    const dep = deptOk(tg, want);
    const exact = want.includes(tg.department);
    const bonus = 0.012 * Math.min(inTitle, 2) + 0.006 * Math.min(inText, 2) + (exact ? 0.012 : 0) + (sameCar ? 0.015 : 0) + (listAll && /line-?up/i.test(title) ? 0.03 : 0)
      + (evid ? 0.012 : 0) + (/#/.test(h.url) ? 0.006 : 0);   // "#data" passages are built from data/structured: current, complete
    out.push({ h, dep, rank: h.rrf + bonus });
  }
  // an explicit department is a filter. An inferred one is too, unless nothing of that department passed.
  let pool = out.filter((x) => x.dep);
  if (!pool.length && !department.length && a.models.length) pool = out;
  pool.sort((x, y) => y.rank - x.rank);
  const perPage = new Map(), picked = [];
  for (const { h } of pool) {
    const key = h.page_id ?? h.url, n = perPage.get(key) ?? 0;
    if (n >= 2) continue;
    perPage.set(key, n + 1); picked.push(h);
  }
  const results = coverModels(picked, a.models).slice(0, k);
  return { results, info: results.length ? info : { ...info, reason: "nothing relevant" } };
}

/** A passage about named cars answers only a question about one of them; "which car ..." passages also answer a general one. */
export function modelOk(tg, models, offerish = false) {
  if (!tg.models.length) return true;
  if (models.length) return tg.models.some((m) => models.includes(m));
  return tg.scope === "multi" || (offerish && !tg.implied && tg.department !== "general");
}

/** "Innova ka price" / "Fortuner vs Legender": the first hits cover each car once before a car gets its second passage. */
function coverModels(hits, models) {
  if (models.length < 2) return hits;
  const first = [], rest = [], seen = new Set();
  for (const h of hits) {
    const fresh = h.tags.models.filter((m) => models.includes(m) && !seen.has(m));
    if (fresh.length) { first.push(h); h.tags.models.forEach((m) => seen.add(m)); } else rest.push(h);
  }
  return [...first, ...rest];
}
