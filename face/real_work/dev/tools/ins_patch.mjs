// node ins_patch.mjs <split_expr.js>: the insurance sentences, with the eleven looks she already has
import fs from "fs";const p=process.argv[2];let s=fs.readFileSync(p,"utf8");if(s.includes("insHelp:")){console.log("already there");process.exit()}
const nl=s.includes("\r\n")?"\r\n":"\n";const put=(a,b)=>{if(s.split(a).length!==2)throw Error("anchor "+a);s=s.replace(a,()=>b)};
put("    glad: /swagat",[
"    // 2026-12-16 owner: insurance too, with the looks she has (no new clip). Help with a claim = reassuring, what we do = proud, a benefit / a quote on its way = happy",
"    insHelp: /\\b(claims?)\\b.*\\b(madad|help|handle|assist\\w*|sambhal)|cashless|surveyor|tie-?up insur|(क्लेम|claim).*(मदद|हैंडल|असिस्ट)|कैशलेस|सर्वेयर/i,",
"    insDo: /\\binsurance\\b.*\\b(poora|pura) kaam|(renewal|nayi policy|insurance)\\b.*\\bhum\\b.*\\bkar(wa|va)? ?(dete|deti|te)\\b|insurance desk\\b.*\\b(kai|alag-alag|several|many)\\b|(denting|accident(al)?|body ?shop|body (and|&) paint).*\\b(hota hai|hoti hai|listed|hamara)\\b|(इंश्योरेंस|insurance).*(पूरा काम|डेस्क कई)|(renewal|रिन्यूअल|पॉलिसी).*(हम|hum) .*(करवा|कर) ?देते|(डेंटिंग|एक्सीडेंटल|accidental|बॉडी (and|एंड) पेंट).*(होता है|listed|लिस्टेड)/i,",
"    insGain: /\\bncb\\b.*(fa+yda|benefit|discount)|jeb se kam|(quote|quotation)\\b.*\\b(bhej|send|share)|एन ?सी ?बी.*(फ़?ायदा|डिस्काउंट)|जेब से कम|(कोट|कोटेशन|quotation|quote).*भेज/i,",
"    insTell: /\\b(claim|policy|renewal)\\b.*\\b(rc|licen[cs]e|fir|documents?|id proof)\\b|\\bfir\\b.*\\b(claim|theft|accident)|\\b(idv|zero-?dep\\w*|add-?ons?)\\b|premium\\b.*depend|(rto|registration)\\b.*insurance|insurance\\b.*\\bjud|आई ?डी ?वी|ज़?ीरो-?डेप|आर ?टी ?ओ|प्रीमियम.*डिपेंड/i,",
"    insGive: /baad mein' bol|'later'|(copy|number|status)\\b.*\\b(share|bata|bhej|de) ?d(o|ijiye|ijie)|'बाद में'|(नंबर|copy|कॉपी).*(बता|शेयर|share|भेज|कर) ?दीजिए/i,",
"    glad: /swagat"].join(nl));
put('    if (has("thanks", t)) return "happy";'+nl,['    if (!/\\d{5}/.test(t.replace(/\\D/g, ""))) {   // insurance (a line with a phone number stays "explaining")',
'      if (has("insGive", t)) return "friendly";','      if (has("insGain", t)) return "happy";','      if (has("insTell", t)) return "explaining";','      if (has("insDo", t)) return "proud";','      if (has("insHelp", t)) return "reassuring";','    }','    if (has("thanks", t)) return "happy";',''].join(nl));
fs.writeFileSync(p,s);console.log("patched");
