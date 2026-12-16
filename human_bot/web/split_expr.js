/* 2026-12-15 owner "har question and answer ka expression, like human": expressions on Neha's live face.
   A small WebGL patch lies on the steady HeyGen body (split_hg.js) and moves brows, lids, irises and mouth corners of the
   picture that is playing (video + live lips), so the lip-sync goes on underneath and nothing is loaded or cut.
   What she shows comes from the customer's words and from each sentence she says; it works the same for the typed card and
   for speech-to-speech (both call embed.html react()). Filmed answers keep their own acting. ?fx=0 off.
   2026-12-15 (2) "real time face reaction": while she speaks the face follows the PHRASES, not only the sentences (plan() below).
   window.__hhFX: say(text, asked) -> expression name; hold(name) pins one (hold("") frees it), for checks. */
(() => {
  const S = window.__hhHG, q = new URLSearchParams(location.search); if (!S || !S.x || q.get("fx") === "0") return;
  const { V, T, box, rest, mouth } = S.x, B = document.body, C = { x: 196, y: 190, w: 248, h: 240 }, Z = 1.5;   // the patch, in the clips' 640x892 space
  // ------------------------------------------------------------------ expressions: 0..1 per muscle, tilt deg, drop px
  const K = ["inner", "brow", "furrow", "brow1", "wide", "squint", "up", "down", "smirk", "press", "lx", "ly"];
  const E = {
    neutral: {}, talk: { up: 0.18, brow: 0.08 },
    warm: { up: 0.6, squint: 0.5, brow: 0.12, tilt: 0.6 }, happy: { up: 0.85, squint: 0.65, brow: 0.35, tilt: 0.4 },
    excited: { up: 0.9, squint: 0.4, brow: 0.7, wide: 0.3, drop: -1.5 }, proud: { up: 0.45, squint: 0.3, brow: 0.2, drop: -1.5 },
    empathy: { inner: 0.75, down: 0.18, squint: 0.15, tilt: 1.0, drop: 2 }, concern: { inner: 0.7, furrow: 0.6, down: 0.4, squint: 0.2, drop: 3 },
    sorry: { inner: 0.95, down: 0.4, press: 0.25, ly: 0.35, tilt: 0.7, drop: 5 }, calm: { inner: 0.4, up: 0.3, squint: 0.25, tilt: 0.6, drop: 1 },
    care: { inner: 0.45, squint: 0.2, tilt: 0.7, drop: 1.5 }, explain: { brow: 0.16, squint: 0.2, up: 0.1, tilt: -0.4 },
    curious: { brow: 0.35, brow1: 0.65, wide: 0.25, up: 0.2, tilt: -1.1 }, surprise: { brow: 0.95, wide: 0.75, drop: -2.5 },
    no: { inner: 0.45, furrow: 0.2, press: 0.4, down: 0.15, tilt: -0.5 }, serious: { furrow: 0.35, squint: 0.25 },
    listen: { inner: 0.2, brow: 0.2, squint: 0.15, up: 0.12, tilt: 0.9, drop: 1 }, think: { furrow: 0.25, smirk: 0.25, press: 0.2, lx: 0.8, ly: -0.45, tilt: -0.8 },
  };
  /* 2026-12-15 owner "10 continuous speaking expressions": while she SPEAKS the face is always one of these ten (the names above stay for
     listening, thinking, hold()). Resting level 20-35 % of a muscle's range; stress, breaths, gaze and nods move on top, each in its own
     manner: beat = strength, gap = ms between light beats, mix = share of brow / nod / both (rest: eyes), gaze = how often she looks away, head = sway. */
  const TEN = {
    neutral: { up: 0.2, brow: 0.1, squint: 0.1, beat: 0.75, gap: 2900, mix: [0.4, 0.32, 0.1], gaze: 1, head: 0.8 },
    friendly: { up: 0.33, squint: 0.28, brow: 0.12, tilt: 0.5, beat: 0.9, gap: 2300, mix: [0.3, 0.42, 0.14], gaze: 0.7, head: 1 },
    explaining: { brow: 0.33, squint: 0.22, up: 0.1, tilt: -0.4, beat: 1.1, gap: 1900, mix: [0.46, 0.26, 0.2], gaze: 1.1, head: 1 },
    happy: { up: 0.35, squint: 0.35, brow: 0.32, tilt: 0.4, beat: 1, gap: 2000, mix: [0.28, 0.42, 0.22], gaze: 0.5, head: 1.1 },
    curious: { brow: 0.3, brow1: 0.35, wide: 0.3, up: 0.14, tilt: -1.1, beat: 0.8, gap: 2600, mix: [0.6, 0.2, 0.06], gaze: 0.4, head: 0.6 },
    concerned: { inner: 0.35, furrow: 0.3, squint: 0.12, down: 0.3, tilt: 0.8, drop: 1.5, beat: 0.65, gap: 2900, mix: [0.3, 0.6, 0], gaze: 0.6, head: 0.5 },
    apologetic: { inner: 0.35, brow: -0.25, down: 0.35, ly: 0.3, tilt: 0.7, drop: 3.5, beat: 0.55, gap: 3200, mix: [0.2, 0.7, 0], gaze: 0.8, head: 0.4 },
    serious: { furrow: 0.35, squint: 0.35, brow: -0.35, inner: -0.2, beat: 0.6, gap: 2900, mix: [0.2, 0.6, 0], gaze: 0.35, head: 0.4 },
    reassuring: { up: 0.33, squint: 0.2, inner: 0.35, tilt: 0.6, drop: 0.8, beat: 0.7, gap: 2500, mix: [0.12, 0.76, 0], gaze: 0.2, head: 0.6 },
    enthusiastic: { up: 0.35, brow: 0.35, wide: 0.35, brow1: 0.1, squint: 0.12, drop: -1.5, beat: 1.2, gap: 1700, mix: [0.34, 0.26, 0.34], gaze: 0.5, head: 1.2 },
    proud: { up: 0.35, brow: 0.22, squint: 0.25, drop: -1.2, beat: 1, gap: 2100, mix: [0.4, 0.36, 0.14], gaze: 0.5, head: 0.9 },          // what is good about a car / our work
    check: { inner: 0.32, up: 0.2, press: 0.1, tilt: 0.6, drop: 0.8, beat: 0.65, gap: 2700, mix: [0.2, 0.6, 0], gaze: 0.9, head: 0.6 },   // "I will find out for you"
  };
  for (const n in TEN) { TEN[n].ten = true; E[n] = TEN[n]; }   // (neutral at rest has weight 0: the plain calm face)
  const AS = { talk: "neutral", warm: "friendly", explain: "explaining", excited: "enthusiastic", empathy: "concerned", concern: "concerned", sorry: "apologetic",
    calm: "reassuring", care: "reassuring", surprise: "enthusiastic", no: "reassuring", listen: "neutral", think: "neutral" }, spoken = (n) => (TEN[n] ? n : AS[n] || "neutral");
  // ------------------------------------------------------------------ words -> expression (Hinglish, Hindi script, English)
  const R = {
    hurt: /accident|takkar|thuk ?ga|thok di|injur|chot (lag|aa)|hospital|airbag\w* (khul|phat|nikal|deploy|open)|chori|stolen|दुर्घटना|एक्सीडेंट|ऐक्सिडेंट|टक्कर|चोट|चोरी/i,
    stuck: /breakdown|br(ea|o)ke? down|won.?t start|not starting|stranded|start nahi|start nhi|chal nahi rahi|band ho ga|band pad|raa?ste (me|par)|phas ga|puncture|overheat|smoke|dhua?n|brake fail|स्टार्ट नहीं|बंद हो ग|रास्ते में|पंचर|ब्रेक/i,
    angry: /complain|kharab service|service\b.{0,25}(kharab|bekar|ghatiya)|(bad|poor|pathetic) service|paisa? wapas|refund|shikayat|worst|bekaa?r|naraa?z|gussa|fraud|cheat|dhokha|ghatiya|third class|koi (call|reply|jawab) nahi|din se|kitni baar|bakwas|शिकायत|बेकार|नाराज|गुस्सा|धोखा|घटिया/i,
    worry: /problem|toot (ga|ch)|tut ga|scratch|thanda nahi|cooling nahi|(battery|ac)\b.*(down|kharab|nahi)|kaam nahi kar|not working|टूट ग|स्क्रैच|ठंडा नहीं|काम नहीं कर|pareshan|dikkat|kharab|nuksa+n|damage|tension|darr?\b|worried|issue|awaa?z aa rahi|mehn?ga|expensive|costly|परेशान|दिक्कत|खराब|नुकसान|महंगा|समस्या/i,
    thanks: /thank|shukriya|dhanya?va+d|dhanyawa+d|धन्यवाद|शुक्रिया|थैंक/i,
    good: /badhiya|bahut ach|bahot ach|\bgreat\b|perfect|awesome|congrat|badhai|mubarak|le li|kharid li|nayi ga+di|बधाई|मुबारक|बढ़िया|बहुत अच्छ/i,
    hello: /^\W*(hi+|hey+|hello+|namaste|namaskar|good (morning|evening|afternoon)|नमस्ते|नमस्कार|हेलो|हाय)(?![a-z\u0900-\u097f])/i,
    sorry: /\bsorry\b|maafi|\bmaa?f ki|khed|afsos|apolog|माफ|सॉरी|अफ़?सोस|खेद|क्षमा/i,
    soothe: /tension (mat|na)|chinta (mat|na)|pareshan (mat|na)|fikar|fikr|don'?t worry|ghabra|hum (dekh|sambhal)|main samajh|samajh sakti|safe (hain|jagah)|चिंता|टेंशन|घबरा|फ़?िक्र|समझ सकती|सुरक्षित/i,
    done: /book ho ga|booking (ho|confirm)|confirm ho ga|note kar li|ho gaya hai|badhai|congrat|mubarak|बुक हो ग|कन्फर्म हो|नोट कर लि|बधाई/i,
    no: /nahi (hai|hain|hoga|milega|kar sakt|bata sakt|pata)|possible nahi|available nahi|band (hai|rehta)|mera area nahi|unfortunately|can'?t\b|cannot|नहीं (है|हैं|होगा|मिलेगा|कर सकत|बता सकत)|उपलब्ध नहीं/i,
    wow: /offer|discount|exchange bonus|naya launch|new launch|free (service|check|test)|best ?seller|sabse (accha|popular|zyada)|mileage|hybrid|ऑफर|डिस्काउंट|सबसे (अच्छ|ज़?्यादा)|माइलेज|हाइब्रिड/i,
    trust: /warranty|guarantee|genuine|certified|trained|authori[sz]ed|bharosa|trust|वारंटी|गारंटी|जेनुइन|भरोसा/i,
    number: /₹|\brs\.?\b|rupa?y|lakh|hazaa?r|price|kimat|keemat|on[- ]road|लाख|हज़?ार|रुपय|कीमत/i,
    warn: /turant|abhi call|helpline|policy|claim|insurance|documents?|kagaz|zaroori|important|तुरंत|हेल्पलाइन|क्लेम|बीमा|ज़?रूरी/i,
    bye: /\bbye\b|(phir|fir|jald|jaldi) mil|^\W*milte hain|aapka din|swagat|welcome|खुशी|khushi|स्वागत|(फिर|जल्द) मिल/i,
    // for the ten, narrower: only words that really change her tone
    feel: /umeed hai aap|theek hain\b(?!.*\?)|sunkar (bura|dukh)|bura laga|dukh hua|उम्मीद है आप|सुनकर (बुरा|दुख)|बुरा लगा/i,
    win: /offers?\b|discount|benefits?\b|bonus|naya launch|new launch|\bfree\b|best ?seller|sabse (accha|achha|popular|zyada|pasand)|shaa?nda+r|badhiya|ऑफ़?र|डिस्काउंट|सबसे (अच्छ|लोकप्रिय|ज़?्यादा)|शानदार|बढ़िया/i,
    terms: /valid|confirm|t&c|terms|exact|listed|वैलिड|कन्फर्म|शर्त/i,
    grave: /turant|stay safe|unsafe|hazard|away from traffic|right away|safe jagah|abhi call|helpline|zaroori|zaruri|important|\bmust\b|expire|mat (chala|kar)|तुरंत|हेल्पलाइन|ज़?रूरी|मत (चला|कर)/i,
    team: /(team|advisor|desk)\b.*(confirm|bata|coordinate|call|sambhal|madad)|टीम.*(बता|कन्फर्म|कॉल)/i,
    find: /listed nahi|yahan se\b.*(nahi|check)|alag se nahi|(sales team|team|advisor)\b.{0,30}(hi bata|gaadi number se)|gaadi dekh ?kar|gaadi number se check|(policy|amount|quote|benefit) (sales )?team confirm|model[^.]*depend kart|verified (figure|number|mileage)|(mere|hamare) data (me|mein)|pata kar|confirm kar ?ke|(team|main)\b.*exact.*(bata|confirm)|don'?t have (the|that|an)|not (listed|available)|लिस्टेड नहीं|पता कर|कन्फर्म कर ?के|डेटा में/i,
    pride: /warranty|genuine|certified|trained|authori[sz]ed|bharosa|award|safety rating|airbags?|hybrid (system|technology|engine)|powerful|comfort|premium|sunroof|वारंटी|जेनुइन|भरोसा|एयरबैग|सनरूफ/i,
    want: /kaun ?si|konsi|kaunsa|kitn[aei]\b|\bkab\b|kahan|kahaa?n|budget|kya (dikkat|problem)|kaise|which|what|when|where|how (many|much)|कौन|कितन|कब|कहा[ँं]|बजट|क्या (दिक्कत|परेशानी)/i,
    ask: /\?\s*["'”)]*$|(^|\s)(kya aap|kaun ?si|kab |kitne|kahan|batayiye|bataiye|bata dijiye)\b.*$|क्या आप|कौन ?सी|बताइए|बताइये/i,
  };
  /* 2026-12-16 owner: more curious / proud / happy / enthusiastic, every answer on a filmed look. On 12,955 past sentences friendly and explaining
     had 68 % and 8.5 % had no filmed look at all. The words still decide; only where they leave a choice do the looks take turns. */
  Object.assign(R, {
    spec: /seater|\b(suv|mpv|sedan|hatchback|pickup)\b|variants?\b|camera|display|carplay|android auto|automatic|engine|torque|turbo|4x4|ventilated|mileage|km per|km\/|jbl|cruise|adas|colou?rs?\b|features?\b|सीटर|माइलेज|इंजन|फ़?ीचर/i,
    start: /se shuru|shuru ho|starts? (at|from)|starting|से शुरू/i,
    opened: /khul gaya|khol (diya|di)|open on your screen|screen par .*(hai|hain)|खुल गया|स्क्रीन पर/i,
    offer: /\b(karun|karoon|karu|kar ?doon|kar ?du|daal ?doon|daal ?du|bata ?doon|bataun|bhej ?doon|chahenge|chahengi|karna chahte|shall i|would you like)\b|करूँ|करूं|कर दूँ|कर दूं|चाहेंगे/i,
    cant: /(can.?t|cannot) be confirmed|(verify|confirm) nahi (kar|ho)|nahi bata sakti|abhi pakka nahi/i,
    now: /turant|stay safe|unsafe|hazard|away from traffic|right away|safe jagah|expire|mat (chala|kar)|तुरंत|मत (चला|कर)/i,
    yes: /\b(bilkul|haan ji|ji haan|zaroor|mil ja\w*|milti hai|milta hai|available (hai|hain)|samajh gayi|note kar|sahi (hai|rahega)|yes|sure|of course)\b|बिल्कुल|बिलकुल|ज़?रूर|जी हाँ|समझ गई|नोट कर|मिल जा/i,
    // 2026-12-16 owner: insurance too, with the looks she has (no new clip). Help with a claim = reassuring, what we do = proud, a benefit / a quote on its way = happy
    insHelp: /\b(claims?)\b.*\b(madad|help|handle|assist\w*|sambhal)|cashless|surveyor|tie-?up insur|(क्लेम|claim).*(मदद|हैंडल|असिस्ट)|कैशलेस|सर्वेयर/i,
    insDo: /\binsurance\b.*\b(poora|pura) kaam|(renewal|nayi policy|insurance)\b.*\bhum\b.*\bkar(wa|va)? ?(dete|deti|te)\b|insurance desk\b.*\b(kai|alag-alag|several|many)\b|(denting|accident(al)?|body ?shop|body (and|&) paint).*\b(hota hai|hoti hai|listed|hamara)\b|(इंश्योरेंस|insurance).*(पूरा काम|डेस्क कई)|(renewal|रिन्यूअल|पॉलिसी).*(हम|hum) .*(करवा|कर) ?देते|(डेंटिंग|एक्सीडेंटल|accidental|बॉडी (and|एंड) पेंट).*(होता है|listed|लिस्टेड)/i,
    insGain: /\bncb\b.*(fa+yda|benefit|discount)|jeb se kam|(quote|quotation)\b.*\b(bhej|send|share)|एन ?सी ?बी.*(फ़?ायदा|डिस्काउंट)|जेब से कम|(कोट|कोटेशन|quotation|quote).*भेज/i,
    insTell: /\b(claim|policy|renewal)\b.*\b(rc|licen[cs]e|fir|documents?|id proof)\b|\bfir\b.*\b(claim|theft|accident)|\b(idv|zero-?dep\w*|add-?ons?)\b|premium\b.*depend|(rto|registration)\b.*insurance|insurance\b.*\bjud|आई ?डी ?वी|ज़?ीरो-?डेप|आर ?टी ?ओ|प्रीमियम.*डिपेंड/i,
    insGive: /baad mein' bol|'later'|(copy|number|status)\b.*\b(share|bata|bhej|de) ?d(o|ijiye|ijie)|'बाद में'|(नंबर|copy|कॉपी).*(बता|शेयर|share|भेज|कर) ?दीजिए/i,
    glad: /swagat|welcome|achha laga|accha laga|khushi|aapka din|\b(phir|fir|jald|jaldi) mil|good (choice|to)|badhiya (choice|pasand)|स्वागत|खुशी|अच्छा लगा/i,
  });
  const has = (k, t) => R[k].test(t);
  /* the customer's words: her face while she listens on and waits; also the colour of the whole answer */
  const heard = (t) => has("hurt", t) ? "concern" : has("stuck", t) ? "concern" : has("angry", t) ? "sorry" : has("thanks", t) ? "happy" : has("worry", t) ? "empathy"
    : has("good", t) ? "excited" : has("hello", t) ? "warm" : has("number", t) ? "listen" : /\?|kya|kaise|kaun|kab|kitn|kahan|क्या|कैसे|कौन|कब|कित|कहा/i.test(t) ? "curious" : "listen";
  /* her sentence: what she says wins, but after bad news no line of that turn gets a grin */
  const BAD = { concern: 1, sorry: 1, empathy: 1, concerned: 1, apologetic: 1 };
  const moodOf = (asked) => (asked === undefined ? F.asked : asked ? heard(asked) : "");
  const ease = (t, i) => (/\d{5}/.test(t.replace(/\D/g, "")) && !/lakh|lac|crore|लाख/i.test(t) ? "explaining" : has("start", t) ? ["enthusiastic", "proud"][i % 2] : has("spec", t) ? ["proud", "proud", "explaining"][i % 3]
    : /[\d₹]/.test(t) || has("number", t) ? "explaining" : has("yes", t) || t.length < 26 ? ["happy", "friendly"][i % 2] : ["friendly", "explaining", "proud"][i % 3]);   // the everyday ones
  /* the look of the next sentence: the same one does not run over two sentences, except the explaining of figures (and bad news) */
  const fresh = (z, was, n) => { const b = say(z); if (b !== was || BAD[moodOf()]) return b; if (has("ask", z)) return b === "curious" ? "friendly" : "curious"; if (b === "explaining") return has("spec", z) ? "proud" : /\d/.test(z) ? b : "friendly";
    const e = ease(z, n); return e !== was ? e : was === "friendly" ? "explaining" : "friendly"; };
  const turnAt = () => Math.max(0, (F.sn || 0) - 1);   // which sentence of this answer
  function say(t, asked) { const a = moodOf(asked); return pick(t, a) || (BAD[a] && turnAt() < 4 ? (turnAt() ? "reassuring" : a === "sorry" ? "apologetic" : "concerned") : ease(t, F.tot || 0)); }
  function pick(t, a) {   // "" = nothing in these words calls for a look of its own
    const bad = BAD[a];
    if (has("sorry", t) || (a === "sorry" && !turnAt())) return "apologetic";
    if (bad && has("feel", t)) return "concerned";
    if (has("soothe", t)) return "reassuring";
    if (has("feel", t)) return bad || /bura|dukh|बुरा|दुख/i.test(t) ? "concerned" : "";
    if (has("done", t) || /^ho gaya ji|(note|book|confirm)\w* ho (ga|chuk)/i.test(t)) return bad ? "reassuring" : "happy";
    if (has("ask", t)) return bad ? "concerned" : has("want", t) ? "curious" : has("offer", t) ? ["enthusiastic", "curious", "friendly"][(F.tot || 0) % 3] : "curious";
    if (has("find", t) || has("cant", t)) return "check";
    if (has("no", t)) return "reassuring";
    if (bad) return has("grave", t) ? "serious" : "";
    if (!/\d{5}/.test(t.replace(/\D/g, ""))) {   // insurance (a line with a phone number stays "explaining")
      if (has("insGive", t)) return "friendly";
      if (has("insGain", t)) return "happy";
      if (has("insTell", t)) return "explaining";
      if (has("insDo", t)) return "proud";
      if (has("insHelp", t)) return "reassuring";
    }
    if (has("thanks", t)) return "happy";
    if (has("glad", t)) return "happy";
    if (has("bye", t) || has("hello", t)) return "friendly";
    if (has("now", t)) return "serious";
    if (has("opened", t)) return "happy";
    if (has("win", t) && !has("terms", t)) return "enthusiastic";
    if (has("team", t)) return "reassuring";
    if (has("pride", t)) return "proud";
    return "";
  }
  const F = window.__hhFX = { E, TEN, say, heard, hold: (n) => { F.pin = n; if (n) F.name = n; kick(); }, name: "neutral", asked: "", line: 0, at: 0, log: [], paints: 0, v: {}, pin: "" };
  const set = (n) => { if (F.pin) return; if (n !== F.name) { F.log.push([Math.round(performance.now()), n]); if (F.log.length > 80) F.log.shift(); } F.name = n; F.at = performance.now(); kick(); };
  /* embed.html setReaction(): every state change and every sentence, typed card and speech-to-speech alike */
  F.react = (state, text) => {
    if (state === "talking" || state === "greeting") { const t = String(text || "").trim(); if (!t || t === F.last) return; F.last = t; if (F.pin && !TEN[F.pin]) return;
      if (state === "greeting") { F.line++; return set("friendly"); } if (rt() && W.el && !W.el._fxd) return;   // the live call: its transcript is followed below, word by word
      F.line++; plan(t, true); }
    else if (state === "thinking") { F.thinkAt = performance.now(); kick(); }
    else F.last = "";
  };
  const hears = (t) => { F.asked = heard(t); F.line = F.sn = 0; F.last = ""; F.thinkAt = performance.now(); W.ph = []; F.side = rnd() < 0.5 ? -1 : 1; set(F.asked); };
  // ------------------------------------------------------------------ the phrase plan: what she shows WHILE a sentence goes on
  /* The sentence is cut into phrases (comma, aur / lekin / toh ..., or ~45 letters). Each has its own look, stress words, head side and
     gaze. Where she is in the text is an estimate (65 ms a letter, as in s2s.js), pulled straight at every real pause of the voice.
     Public research used: brow lifts start ~0.27 s before and last 0.3-0.6 s around a stressed word, most stressed words have none;
     speakers look away while they plan a thought and come back to the listener at its end, up/side for effort, down for sympathy. */
  const CPS = 65, JOIN = /^(aur|lekin|magar|par|toh?|ya|kyun?ki|isliye|jisme[in]?|jis|agar|phir|and|but|so|because|which|or|then|और|लेकिन|मगर|तो|या|क्योंकि|इसलिए|जिसमें|जिसमे|अगर|फिर)$/i;
  const EMPH = /\d|₹|^(sabse|bahu?t|bilkul|zaroor|zaruri|turant|sirf|free|best|naya|nayi|new|special|genuine|certified|pakka|poora|puri|lakh|hazaa?r|saal|very|only|really|always|never|first|fortuner|innova|hycross|crysta|hyryder|glanza|taisor|rumion|camry|hilux|vellfire|सबसे|बहुत|बिल्कुल|बिलकुल|ज़?रूर|तुरंत|सिर्फ़?|फ़?्री|नया|नई|पूरा|पूरी|लाख|हज़?ार|साल|फ़?ॉर्च्यूनर|इनोवा|ग्लैंज़?ा)/i;
  const rnd = Math.random, W = { ph: [], i: -1, pos: 0, memo: new Map(), el: null, text: "", side: 1, kind: "" };
  const rt = () => { const k = window.__hhSPK; return !!window.__hhVoice && !!window.__hhS2S && !(k && k.el && !k.el.paused && !k.el.ended); };
  function cut(text) {
    const out = []; let cur = null, n = 0, sent = true; const end = () => { if (cur) { cur.n = n - cur.at; out.push(cur); cur = null; } };
    for (const w of text.split(/\s+/)) { if (!w) continue; const bare = w.replace(/[^\p{L}\p{M}\p{N}₹]+/gu, ""), len = cur ? n - cur.at : 0;
      if (cur && ((len > 20 && JOIN.test(bare)) || len > 46)) end();
      if (!cur) { cur = { at: n, s: "", first: sent, stop: false, hit: [] }; sent = false; }
      if (EMPH.test(bare)) cur.hit.push(n); cur.s += (cur.s ? " " : "") + w; n += bare.length + 1 + 3 * (bare.match(/\d/g) || []).length;   // a digit is a whole word aloud
      if (/[.?!।]["'”)]*$/.test(w)) { cur.stop = true; end(); sent = true; } else if (/[,;:–—]$/.test(w) && n - cur.at > 9) end(); }
    end(); return out;
  }
  function plan(text, fresh) {
    if (fresh) { W.i = -1; W.pos = 0; W.memo.clear(); W.base = ""; } W.text = text; W.ph = cut(text); kick();
  }
  /* she begins a phrase: its look, head side, stress beats and where her eyes go */
  const DAILY = { neutral: 1, friendly: 1, explaining: 1 };
  function enter(p, now) {
    const all = W.ph, bad = BAD[F.asked], lastOne = p.stop && all[all.length - 1] === p; let d = W.memo.get(p.at);
    if (!d) {
      /* one look is held through the sentence; a phrase whose words call for another one changes it once, to the sentence's end. The seven
         special ones do not run over two sentences (but after bad news they may): then it is neutral, friendly or explaining again. */
      if (p.first) { F.sn = (F.sn || 0) + 1; F.tot = (F.tot || 0) + 1; const was = W.base, z0 = []; for (let j = all.indexOf(p); j < all.length; j++) { z0.push(all[j].s); if (all[j].stop) break; }
        if (z0.length > 1 && has("ask", z0[z0.length - 1])) z0.pop();   // a question at the end of the sentence belongs to its last phrase
        const z = z0.join(" "); W.base = fresh(z, was, F.tot); W.turned = false; }
      else if (!W.turned) { const own = pick(p.s, F.asked); if (own && own !== W.base && !(DAILY[own] && !p.stop)) { W.base = own; W.turned = true; } }
      W.memo.set(p.at, d = { n: W.base, amp: 0.88 + 0.12 * rnd() });
    }
    const st = TEN[spoken(F.pin || d.n)];
    W.side = rnd() < 0.7 ? -W.side : W.side; W.head = W.side * (0.2 + 0.4 * rnd()) * st.head; W.amp = d.amp; W.asy = (rnd() - 0.35) * 0.9;
    if (d.n !== F.name) set(d.n);
    // stress: the marked words, at least 0.75 s apart; a phrase without one gets a light beat now and then
    W.hits = []; for (const h of p.hit) if (!W.hits.length || h - W.hits[W.hits.length - 1] > 12) W.hits.push(h); if (!W.hits.length && (p.first || rnd() < 0.4)) W.hits.push(p.at + (p.first ? 0 : 4 + Math.floor(rnd() * 8)));
    // eyes: away while a thought starts, back on the customer before it ends; a question, thanks or hello is said TO them
    const ms = p.n * CPS, to = lastOne; if (to) G.until = Math.min(G.until, now + 120);
    else if (ms > 900 && rnd() < st.gaze * (p.first ? (p.at ? 0.6 : 0.8) : 0.25)) away(now, Math.min(ms - 450, 550 + 650 * rnd()), bad);
  }
  const G = { x: 0, y: 0, until: 0, mx: 0, my: 0, mAt: 0, side: 1 };
  function away(now, ms, down) { if (rnd() < 0.65) G.side = -G.side; G.x = G.side * (down ? 0.18 + 0.15 * rnd() : 0.34 + 0.26 * rnd()); G.y = down ? 0.2 + 0.15 * rnd() : rnd() < 0.6 ? -0.15 - 0.25 * rnd() : 0.12 + 0.15 * rnd(); G.until = now + ms; }
  // beats: quick up, slow down, laid over the springs
  const beats = []; let beatAt = -1e9, beatKind = "";
  function beat(now, k, a) { beats.push([k, now, a]); if (beats.length > 6) beats.shift(); beatAt = now; beatKind = k; }
  const env = (u, up, down) => (u <= 0 || u >= up + down ? 0 : u < up ? 0.5 - 0.5 * Math.cos((Math.PI * u) / up) : 0.5 + 0.5 * Math.cos((Math.PI * (u - up)) / down));
  function stress(now, a = 1) {   // brow, nod, both, or only the eyes; never the same three times
    const st = TEN[spoken(F.pin || F.name)], [m0, m1, m2] = st.mix, x = rnd(); let k = x < m0 ? "brow" : x < m0 + m1 ? "nod" : x < m0 + m1 + m2 ? "both" : "eyes"; if (k === beatKind && rnd() < 0.6) k = k === "nod" ? "brow" : "nod";
    beat(now, k, a * st.beat * (0.7 + 0.45 * rnd()));
  }
  const log = document.getElementById("log");
  new MutationObserver((ms) => { for (const m of ms) { const b = m.target.nodeType === 3 ? m.target.parentElement : m.target, bl = b && b.closest && b.closest(".bot") || [...m.addedNodes].find((x) => x.classList && x.classList.contains("bot")); if (bl && !bl._fxd && rt()) { W.el = bl; W.grow = 1; } const n = m.target.nodeType === 3 ? m.target.parentElement : [...m.addedNodes].find((x) => x.classList && x.classList.contains("user")) || m.target, el = n && n.closest && n.closest(".user"); if (!el) continue;
    const t = el.textContent.trim(); if (t.length < 2 || el._fx === t) continue; el._fx = t; hears(t); } }).observe(log, { childList: true, subtree: true, characterData: true });
  // ------------------------------------------------------------------ the patch
  var dead = false;   // no WebGL: the listeners above are already on (2026-12-15: they threw at every sentence)
  const cv = document.createElement("canvas"), wrap = document.createElement("div");
  cv.width = C.w * Z; cv.height = C.h * Z; wrap.className = "hg on"; wrap.style.zIndex = 7; wrap.setAttribute("aria-hidden", "true");
  cv.style.cssText = `position:absolute;left:${C.x / 6.4}%;top:${C.y / 8.92}%;width:${C.w / 6.4}%;height:${C.h / 8.92}%;visibility:hidden`; wrap.append(cv);
  const gl = cv.getContext("webgl", { alpha: true, premultipliedAlpha: true, antialias: false, depth: false }); if (!gl) { dead = true; return; } box.append(wrap);
  const VS = "attribute vec2 a;varying vec2 u;void main(){u=vec2(a.x*.5+.5,.5-a.y*.5);gl_Position=vec4(a,0.,1.);}";
  /* landmarks measured on the calm take. d = how far the skin moves at this point (px, y down); the picture is read at p - d.
     Alpha follows |d|: where nothing moves the sharp video itself shows. */
  const FS = `precision highp float;varying vec2 u;uniform sampler2D s,l;uniform vec4 lb;uniform float la;uniform float k[12];uniform vec4 c;uniform vec4 mi;uniform vec2 mt;
  float g(vec2 p,float x,float y,float a,float b){vec2 q=(p-vec2(x,y))/vec2(a,b);return exp(-dot(q,q));}
  void main(){vec2 f=c.xy+u*c.zw,p=vec2(mi.x*(f.x-mt.x)+mi.z*(f.y-mt.y),mi.y*(f.x-mt.x)+mi.w*(f.y-mt.y));vec2 d=vec2(0.);
  float il=g(p,296.,240.,24.,20.),ir=g(p,342.,240.,24.,20.),ol=g(p,243.,229.,24.,15.),or=g(p,397.,229.,24.,15.);
  float bl=g(p,268.,233.,42.,19.),br=g(p,372.,233.,42.,19.);
  d.y-=k[0]*(7.5*(il+ir)-2.4*(ol+or)); d.y-=k[1]*7.5*(bl+br); d+=k[2]*(vec2(4.,3.6)*il+vec2(-4.,3.6)*ir); d.y-=k[3]*8.*br;
  d.y-=k[4]*(3.2*(g(p,262.,259.,26.,9.)+g(p,378.,259.,26.,9.))-.8*(g(p,262.,279.,26.,8.)+g(p,378.,279.,26.,8.)));
  d.y+=k[5]*(1.3*(g(p,262.,259.,26.,8.)+g(p,378.,259.,26.,8.))-3.*(g(p,262.,284.,30.,10.)+g(p,378.,284.,30.,10.)));
  float ml=g(p,272.,380.,32.,30.),mr=g(p,364.,380.,32.,30.),cl=g(p,246.,338.,38.,36.),cr=g(p,390.,338.,38.,36.);
  d+=k[6]*(vec2(-5.,-8.)*ml+vec2(5.,-8.)*mr+vec2(-1.,-3.)*cl+vec2(1.,-3.)*cr); d.y+=k[7]*6.*(ml+mr)-k[7]*1.6*g(p,318.,384.,28.,26.);
  d+=k[8]*vec2(5.,-7.)*mr; d.y-=k[9]*(p.y-382.)*.38*g(p,318.,382.,58.,24.);
  d+=vec2(k[10]*8.5,k[11]*4.5)*(g(p,263.,268.,17.,9.)+g(p,377.,268.,17.,9.));
  vec2 e=min(u,1.-u)*c.zw;float m=smoothstep(0.,14.,min(e.x,e.y));d*=m;
  vec2 q=f-d,r=(q-lb.xy)/lb.zw;vec4 t=texture2D(s,q/vec2(640.,892.));
  if(la>0.&&r.x>0.&&r.y>0.&&r.x<1.&&r.y<1.){vec4 b=texture2D(l,r)*la;t=b+t*(1.-b.a);}   // the live lips over the video, both premultiplied
  gl_FragColor=t*smoothstep(.04,.35,length(d));}`;
  let P = null, lipKey = -1; const U = {};
  function init() {
    const sh = (t, x) => { const o = gl.createShader(t); gl.shaderSource(o, x); gl.compileShader(o); if (!gl.getShaderParameter(o, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(o)); return o; };
    P = gl.createProgram(); gl.attachShader(P, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(P, sh(gl.FRAGMENT_SHADER, FS)); gl.linkProgram(P); gl.useProgram(P);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const a = gl.getAttribLocation(P, "a"); gl.enableVertexAttribArray(a); gl.vertexAttribPointer(a, 2, gl.FLOAT, false, 0, 0);
    for (const t of [1, 0]) { gl.activeTexture(gl.TEXTURE0 + t); gl.bindTexture(gl.TEXTURE_2D, gl.createTexture()); for (const [n, v] of [[gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE], [gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR]]) gl.texParameteri(gl.TEXTURE_2D, n, v); }   // 0 = the playing video, 1 = the live lips
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true); for (const n of ["k", "c", "mi", "mt", "s", "l", "lb", "la"]) U[n] = gl.getUniformLocation(P, n); gl.uniform4f(U.c, C.x, C.y, C.w, C.h); gl.uniform1i(U.s, 0); gl.uniform1i(U.l, 1); gl.uniform4f(U.lb, mouth.x, mouth.y, mouth.w, mouth.h); lipKey = -1;
  }
  try { init(); } catch (e) { F.err = String(e); wrap.remove(); dead = true; return; }
  cv.addEventListener("webglcontextlost", (e) => { e.preventDefault(); P = null; srcKey = ""; lipKey = -1; cv.style.visibility = "hidden"; }); cv.addEventListener("webglcontextrestored", () => { try { init(); } catch (e) {} });
  // ------------------------------------------------------------------ the muscles, on soft springs
  const M = {}; for (const n of [...K, "tilt", "drop"]) M[n] = [0, 0];
  /* 2026-12-16 owner "looks do not hold": ease in ~0.35 s, stay for the phrase (at least 0.9 s), ease out ~0.6 s; the light brow beats are softer. ?hold=0 as before */
  const HOLD = q.get("hold") !== "0", SLOW = { inner: 1, brow: 1, furrow: 1, brow1: 1, wide: 1, squint: 1, up: 1, down: 1 }, held = {};
  const keep = (n, t, now) => { const h = (held[n] ||= { t: 0, at: 0, ph: -1 }); if ((t * h.t >= 0 && Math.abs(t) >= Math.abs(h.t) * 0.98) || (now - h.at > 900 && (W.i !== h.ph || now - h.at > 2600))) { if (Math.abs(t - h.t) > 0.02) { h.at = now; h.ph = W.i; } h.t = t; } return h.t; };
  const arr = new Float32Array(12); const X = {}; let run = false, last = 0, amp = 0, key = "", srcKey = "", loud = 0, quiet = 0, was = false, hrOff = 0, nodAt = 0;
  function kick() { if (!dead && !run) { run = true; last = 0; requestAnimationFrame(step); } }
  function target(now) {
    const sp = B.classList.contains("speaking"), hr = B.classList.contains("hearing"); if (F.pin) return [E[F.pin] || {}, TEN[F.pin] && sp && W.i >= 0 ? W.amp || 1 : 1];
    if (sp) { F.spAt = now; F.thinkAt = 0; return [E[spoken(F.name)], W.i >= 0 ? W.amp || 1 : 1]; }
    if (hr) { if (!F.hearAt) { F.hearAt = now; nodAt = now + 1200 + 900 * rnd(); } hrOff = now; } else if (now - hrOff > 1500) F.hearAt = 0;
    if (F.hearAt && !(F.thinkAt > F.hearAt)) return [now - F.at < 4000 && BAD[F.name] ? E[F.name] : E.listen, 1];   // the gaps between the customer's words are still listening
    // the answer takes a moment: first the reaction to what was said, then she thinks (not after bad news: her face stays with the customer)
    if (F.thinkAt && now - F.thinkAt < 15000) return now - F.thinkAt > 1100 && !BAD[F.asked] ? [E.think, 1] : [E[F.name] || {}, 1];
    const g = now - Math.max(F.spAt || 0, F.at); return g < 900 ? [E[F.name] || {}, 0.9] : g < 3200 ? (BAD[F.asked] ? [E.care, 0.7] : [E.warm, 0.6]) : [E.neutral, 0];   // her turn is over: a short warm look (after bad news a caring one), then calm
  }
  // the calm loop's own (filmed) blinks, frames at 25 fps: [lids start, lids open again]
  const BLINK = [[93, 111], [137, 155], [181, 206]], LOOP = 292;
  const lids = (v, f) => { if (S.R && S.R.on) return 1 - S.R.shut; if (v.dataset.n !== "idle") return 1; for (const [a, b] of BLINK) if (f > a - 2 && f < b + 2) return Math.max(0, Math.min(1, Math.max((a + 1 - f) / 3, (f - b + 1) / 3))); return 1; };
  /* Her filmed blinks take 0.7-1 s, a person's 0.2-0.4: they run faster, and between them the loop runs a little slower or faster
     so that the next one falls on the end of a phrase. No lid is drawn. */
  let rv = null; const rate = (v, r) => { if (rv && rv !== v) { rv.playbackRate = 1; rv = null; } if (v && Math.abs(v.playbackRate - r) > 0.07) { v.playbackRate = r; rv = r === 1 ? null : v; } };
  function tempo(v, f, sp) {
    if (!sp || !v || v.dataset.n !== "idle" || S.say || (S.R && S.R.on)) { if (rv) rate(rv, 1); return; }
    let next = 1e9; for (const [a, b] of BLINK) { if (f >= a && f < b) return rate(v, 1.6); next = Math.min(next, (a - f + LOOP) % LOOP); }
    const p = W.ph[W.i], left = p ? ((p.at + p.n - W.pos) * CPS) / 1000 : 0, r = left > 0.3 ? next / 25 / left : 0; rate(v, r > 0.85 && r < 1.3 ? Math.round(r * 10) / 10 : next > 60 ? 1.25 : 1);
  }
  /* her voice moves the plan on */
  function speak(now, dt, o) {
    const on = o > 0.14; quiet = on ? 0 : quiet + dt * 1000;
    if (W.el && !W.el._fxd && W.grow && rt() && now - (W.gAt || 0) > 120) { W.grow = 0; W.gAt = now; W.used = W.el; plan(W.el.textContent.trim(), W.seen !== W.el); W.seen = W.el; }
    const p = W.ph[W.i], q = W.ph[W.i + 1], end = p ? p.at + p.n : 0;
    if (quiet < 260) W.pos += (dt * 1000) / CPS; else if (p) W.hold = true;
    if (W.hold && on) { W.hold = false; if (q && Math.abs(W.pos - end) < 13) W.pos = end; else if (p && W.pos - p.at < 10) W.pos = p.at; }   // the voice goes on after a real pause: that is where the next phrase starts
    if (q && W.pos >= q.at) { W.i++; enter(q, now); }
    // stress lands on the next rise of the voice near the marked word
    const up = o > 0.42 && loud <= 0.42; loud = o; const h = W.hits && W.hits[0];
    if (h !== undefined && W.pos > h - 4 && (up || W.pos > h + 4)) { W.hits.shift(); if (now - beatAt > 650) stress(now); } else if (up && now - beatAt > TEN[spoken(F.pin || F.name)].gap) stress(now, 0.7);
    // a breath between phrases: a trace of a smile (never after bad news or with a "no")
    if (quiet > 170 && !W.br) { W.br = 1; const s = TEN[spoken(F.pin || F.name)]; if (p && !BAD[F.asked] && !s.down && !s.furrow && rnd() < 0.7) W.smile = now + 750; else if (p && rnd() < 0.5) beat(now, "nod", 0.6); } else if (on) W.br = 0;
  }
  function eyes(now, sp) {
    if (now > G.mAt) { G.mAt = now + 600 + 1700 * rnd(); G.mx = (rnd() - 0.5) * 0.16; G.my = (rnd() - 0.5) * 0.1; }   // eyes are never quite still
    if (!sp && F.thinkAt && now - F.thinkAt > 2600 && !BAD[F.asked]) { const u = (now - F.thinkAt) % 3400; G.back = u < 900; } else G.back = false;   // a long wait: now and then she looks back at the customer
  }
  /* 2026-12-15 slow computer: while she speaks and the page runs under ~35 pictures a second, the face patch is faded out (head, nod, lips and
     video go on). If that does not make it faster the patch was not the reason: it comes back and is left alone for a while. ?fx=full = never. */
  const Q = F.load = { ms: 17, off: false, at: 0, was: 0, slow: 0, fine: 0, rest: 8000, skip: 0, full: q.get("fx") === "full" };
  function pace(now, gap, sp) {
    if (!sp || Q.full || gap <= 0) { Q.slow = 0; return; } const g = Math.min(gap, 120); Q.ms += (g - Q.ms) * Math.min(1, g / 600);
    if (!Q.off) { Q.slow = Q.ms > 28 ? Q.slow + g : 0; if (Q.slow > 1200 && now > Q.skip) { Q.off = true; Q.at = now; Q.was = Q.ms; Q.fine = Q.slow = 0; } return; }
    if (now - Q.at > 2500 && !Q.fine && Q.ms > Q.was * 0.85) { Q.off = false; Q.skip = now + 30000; return; }   // no help
    Q.fine = Q.ms < 20 ? Q.fine + g : Math.min(Q.fine, 1); if (Q.fine > Q.rest) { Q.off = false; Q.rest = Math.min(60000, Q.rest * 2); }
  }
  function step(now) {
    const gap = last ? now - last : 0, dt = Math.min(0.05, (gap || 16) / 1000); last = now; const sp = B.classList.contains("speaking") && (!F.pin || !!TEN[F.pin]), v = V[S.f], p = v && v.classList.contains("on") ? rest(v) : null, o = S.N ? S.N.o : 0, xb = !!v && (v.dataset.n || "").slice(0, 2) === "x_";   // a filmed expression is on: the drawn one only adds life to it
    if (sp && S.body) S.body(((n) => (n === "neutral" ? "friendly" : n))(spoken(F.pin || F.name)));
    if (sp && !was) { quiet = 0; W.br = 1; W.smile = 0; F.hearAt = 0; if (F.thinkAt && now - F.thinkAt > 1100 && !BAD[F.asked]) { G.side = F.side || 1; G.x = 0.5 * G.side; G.y = -0.25; G.until = now + 450; } }   // from thinking into the first words: the eyes come back while she starts
    if (!sp && was) { if (W.i >= 0) W.ph = []; W.i = -1; W.hits = []; W.smile = 0; G.until = 0; F.last = ""; if (W.used) { W.used._fxd = 1; W.used = null; } } was = sp;
    pace(now, document.hidden ? 0 : gap, sp); if (sp) speak(now, dt, o);
    const [e, w] = target(now), hear = !sp && !F.pin && F.hearAt && e !== E.think; eyes(now, sp); if (!F.pin) tempo(v, p ? p[1] : 0, sp);
    if (hear && now > nodAt) { const gap = now - hrOff > 60; if (gap || now > nodAt + 1600) { nodAt = now + 2200 + 1600 * rnd(); if (S.cur !== "listen1" && rnd() < 0.7) { beat(now, "nod", 0.8); if (rnd() < 0.5) beat(now + 420, "nod", 0.5); } else beat(now, "brow", 0.7); } }   // "haan, sun rahi hoon": best in a gap of the customer's speech
    amp += Math.max(-dt / 0.12, Math.min(dt / 0.25, (p && P && !Q.off ? 1 : 0) - amp)); amp = Math.max(0, Math.min(1, amp));
    const s = now / 1000, live = 1 + 0.1 * Math.sin(s * 1.3) + 0.07 * Math.sin(s * 2.9 + 1), act = sp || (!F.pin && w > 0), gone = sp && now < G.until, asy = sp ? W.asy || 0 : 0.15;   // a held face is never frozen
    X.brow = X.inner = X.wide = X.drop = X.brow1 = X.squint = 0;
    for (let i = beats.length - 1; i >= 0; i--) { const [k, t, a] = beats[i], u = now - t; if (u > 900) { beats.splice(i, 1); continue; } const b = (HOLD ? env(u, 280, 600) : env(u, 150, 430)) * a, n = env(u, 250, 560) * a;
      if (k === "brow" || k === "both") { if (e.inner > 0 || e.furrow) X.inner += 0.2 * b; else { X.brow += 0.36 * b; X.brow1 += 0.16 * b * asy; X.wide += 0.12 * b; } } if (k === "nod" || k === "both") X.drop += 2.6 * n; if (k === "eyes") X.squint += 0.35 * b; }
    if (xb) { X.brow *= 0.5; X.brow1 *= 0.5; X.inner *= 0.5; X.drop *= 0.5; } X.wide -= 0.9 * Math.max(0, M.ly[0]);   // the upper lids go down with the eyes; without it a look down was a stare
    let sum = 0; const open = p ? lids(v, p[1]) : 1;
    for (const n in M) { let t = (e[n] || 0) * w * (xb ? (HOLD && SLOW[n] ? 0.35 : 0.2) : 1); if (HOLD && SLOW[n]) t = sp ? keep(n, t, now) : (held[n] = null, t);
      if (n === "lx") t = (G.back ? 0 : t * (F.side || 1)) + (gone ? G.x : 0) + (act ? G.mx : 0); else if (n === "ly") t = (G.back ? 0 : t) + (gone ? G.y : 0) + (act ? G.my : 0);
      if (n === "lx") t = Math.max(-0.65, Math.min(0.65, t)); else if (n === "ly") t = Math.max(-0.45, Math.min(0.35, t));
      else if (sp && n === "tilt") t = t * 0.8 + (W.head || 0) * (xb ? 0.3 : 1); else if (sp && now < W.smile && n === "up") t += 0.1; else if (sp && now < W.smile && n === "squint") t += 0.08;
      if (K.includes(n) && n[0] !== "l") t *= live; if (sp && !e.ten && (n === "up" || n === "down")) t *= 0.75; if (sp && n === "press") t = 0; if (n === "smirk" && act) t += 0.14 * asy * M.up[0]; else if (n === "brow1" && act) t += 0.22 * asy * M.brow[0];
      const wn = n === "lx" || n === "ly" ? 22 : n === "tilt" || n === "drop" ? 4 : HOLD && SLOW[n] ? (Math.abs(t) > Math.abs(M[n][0]) ? 9.5 : 5.6) : sp ? 5.5 : Math.abs(t) > Math.abs(M[n][0]) ? 9 : 4.5, x = M[n][0] - t, c = M[n][1] + wn * x, q = Math.exp(-wn * dt); M[n] = [t + (x + c * dt) * q, (M[n][1] - wn * c * dt) * q];
      F.v[n] = M[n][0] + (X[n] || 0); if (n === "brow" || n === "wide" || n === "inner") F.v[n] = Math.min(1, F.v[n]); if (n[0] === "l" || n === "wide") F.v[n] *= open; if (K.includes(n)) sum += Math.abs(F.v[n]); }   // shut lids are not pushed about
    const rg = S.R ? 1 - S.R.g : 1; box.style.rotate = (rg * F.v.tilt * 0.8).toFixed(3) + "deg"; box.style.translate = "0 " + (rg * F.v.drop).toFixed(2) + "px";   // split_real.js: the head alone does it
    if (sum < 0.02 && !w && !beats.length && !rv && Math.abs(M.tilt[0]) < 0.01) { cv.style.visibility = "hidden"; box.style.rotate = box.style.translate = ""; key = ""; run = false; return; }
    if (T.run && T.at !== now) setTimeout(() => requestAnimationFrame(step)); else requestAnimationFrame(step);   // always after split_hg's frame(): else the patch showed the lips of one frame ago
    if (!p || amp <= 0 || v.readyState < 2 || document.hidden) { if (!p || amp <= 0) { cv.style.visibility = "hidden"; key = ""; } return; }
    for (let i = 0; i < 12; i++) arr[i] = F.v[K[i]] * amp;
    if (S.R) { S.R.k = arr; S.R.phrase = W.i; } if (S.R && S.R.on) { if (cv.style.visibility !== "hidden") cv.style.visibility = "hidden"; key = srcKey = ""; return; }   // the same muscles, drawn in split_real.js' picture
    const m = p[0], k1 = v.dataset.n + p[1] + "|" + (T.a > 0 ? T.paints + "," + T.a.toFixed(2) : ""), k2 = k1 + "|" + Array.from(arr, (x) => x.toFixed(2)).join(); if (k2 === key) return; key = k2;
    /* 2026-12-15 speed: the picture goes from the video straight to the graphics card, once per new video frame; the lips are their own small
       texture. The canvas copy in between was re-made at every lip move and took about 1/3 of the main thread. */
    const k0 = v.dataset.n + p[1]; if (k0 !== srcKey) { srcKey = k0; F.ups = (F.ups || 0) + 1; gl.activeTexture(gl.TEXTURE0); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, v); }
    if (T.a > 0 && lipKey !== T.paints) { lipKey = T.paints; gl.activeTexture(gl.TEXTURE1); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, mouth.cv); }
    gl.uniform1f(U.la, T.a);
    const det = m[0] * m[3] - m[1] * m[2]; gl.uniform1fv(U.k, arr); gl.uniform4f(U.mi, m[3] / det, -m[1] / det, -m[2] / det, m[0] / det); gl.uniform2f(U.mt, m[4], m[5]);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); cv.style.visibility = "visible"; F.paints++;
  }
  new MutationObserver(() => { if (B.classList.contains("speaking") || B.classList.contains("hearing")) kick(); }).observe(B, { attributes: true, attributeFilter: ["class"] });
})();
