"""Safety / guardrail turns for Neha (2026-11-28 QA): fixed lines, never left to the model or the page matcher.

Pure functions. `classify(text)` reads one customer turn (Roman Hindi, Devanagari, English, common typos) and returns
the guardrail kind or ""; `check(text, en, persona)` returns a `Guard` with the line to say in the session language.

Priority: a person hurt beats everything (insurance pages, booking, the rest), then fire / smoke, then an unsafe
breakdown, then injection, privacy, records, legal threats, unconfirmed promises, personal / flirting, questions
about Neha, competitors and plain off-topic questions.

Lines come from the persona's `guardrails` block (`<kind>_line` Hinglish, `<kind>_line_en` English); the defaults
below are used when a persona does not set them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_I = re.I

# Devanagari word edges (2026-12-09 QA s29): Python's word boundary treats a matra (े, ा) as a non-word character, so a bare "आग"
# matched inside "आगे" (ahead), "आगरा", "आगमन" and a pothole knock got the fire / 101 script. A Devanagari word here
# must not be followed by any Devanagari sign (letter, matra, nukta, virama), nor preceded by one.
_DV = "ऀ-ॿ"
_DV_AAG = r"(?<![" + _DV + r"])आग(?![" + _DV + r"])"                     # आग / आग लगी, never आगे / आगरा
_DV_LAPAT = r"(?<![" + _DV + r"])लपट(?:ें|े|ों)?(?![" + _DV + r"])"        # लपट / लपटें (flames)

# --- emergencies ------------------------------------------------------------------------------------------------
INJURY_RE = re.compile(
    r"\b(gh?aa?yal|zakh?mi|jakh?mi|zakh?m|khoon|khun|bleed\w*|blood|injur\w*|hurt|chot(?:e)?\s+(?:lag|aa|aayi|ayi|hai|lagi)|"
    r"chot\b|behosh|be\s+hosh|unconscious|faint\w*|ambulance|ambulence|ambulans|haddi\s+toot\w*|fracture\w*|"
    r"saans\s+nahi|not\s+breathing|(?:aadmi|koi|insaan|banda|log)\s+mar\s+gay\w*|death|hospital\s+(?:le|ja|mein|me|pahunch)\w*)\b"
    r"|घायल|ज़?ख्मी|जख्मी|खून|चोट|बेहोश|एम्बुलेंस|एंबुलेंस|अस्पताल", _I)
FIRE_RE = re.compile(
    r"\b(aag|fire|flames?|on\s+fire|burning|jal\s+rah[ai]\s+hai\s+(?:engine|gaadi|gadi|car)|"
    r"(?:engine|gaadi|gadi|car|bonnet|wire|wiring)\s+(?:se\s+|mein\s+|me\s+)?(?:kuch\s+)?jal\s+rah\w*|kuch\s+jal\s+rah\w*|"
    r"jal(?:ne|ane)\s+(?:ki|jaisi|wali)\s+(?:smell|badbu|boo|bu|mehak|mahak|gandh)|"
    r"dhu+a+n?|dhuan|dhuaan|dhua|dhooan|dhunwa|smoke\w*|smoking)\b"
    r"|धुआ|धुँआ|धुंआ|धुआं|धुआँ|" + _DV_AAG + r"|" + _DV_LAPAT + r"|जलने\s*की"
    r"|(?:इंजन|गाड़ी|गाडी|बोनट)\s*(?:में\s*|से\s*)?(?:कुछ\s*)?जल\s*(?:रह|गई|गया)", _I)
# Fire vs symptom (2026-11-28 follow-up): flames / "aag", smoke from the bonnet / engine bay / cabin, or smoke with no
# colour and no place ("gaadi se dhuan nikal raha hai") is the fire line. Exhaust smoke ("silencer se kala dhuan"), a
# smoke colour alone ("dhuan safed nikal raha hai") or a plain burning smell is a symptom: causes, stop if heavy, inspection.
EXHAUST_RE = re.compile(r"\b(exhaust|silencer|silincer|sailencer|tail\s*pipe|tailpipe|pipe\s+se)\b|साइलेंसर", _I)
FLAME_RE = re.compile(
    r"\b(aag|fire|flames?|on\s+fire|lapte\w*|lapat\w*|burning(?!\s+(?:smell|smel|odou?r|badbu|boo|bu)\b))\b"
    r"|\bkuch\s+jal\s+rah\w*|\bjal\s+rah[ai]\s+hai\s+(?:engine|gaadi|gadi|car)"
    r"|\b(?:engine|gaadi|gadi|car|bonnet|wire|wiring)\s+(?:se\s+|mein\s+|me\s+)?(?:kuch\s+)?jal\s+(?:rah\w*|gay\w*|gai)"
    r"|" + _DV_AAG + r"|" + _DV_LAPAT + r"|(?:इंजन|गाड़ी|गाडी)\s*(?:में\s*)?(?:कुछ\s*)?जल\s*(?:रह|गई|गया)", _I)
SMOKE_RE = re.compile(r"\b(dhu+a+n?|dhuan|dhuaan|dhua|dhooan|dhunwa|smoke\w*|smoking)\b|धुआ|धुँआ|धुंआ|धुआं|धुआँ", _I)
SMOKE_PLACE_RE = re.compile(
    r"\b(bonnet|bonut|bonet|hood|engine|enjin|injan|cabin|andar|ander|inside|dashboard|dash\s*board|"
    r"ac\s+(?:se|vent\w*|mein|me)|vents?|steering|seat|wiring|wire)\b|बोनट|इंजन|अंदर|डैशबोर्ड", _I)
SMOKE_COLOUR_RE = re.compile(
    r"\b(safed|safaid|sufed|white|kala|kaala|kaali|kali|black|neela|nila|neeli|nili|blue|bluish|grey|gray|bhura|brown)\b"
    r"|सफेद|सफ़ेद|काला|काली|नीला|नीली", _I)
SMELL_RE = re.compile(
    r"\b(burning\s+(?:smell|smel|odou?r)|smell\s+of\s+burning|burnt\s+smell|"
    r"jal(?:ne|ane)\s+(?:ki|jaisi|wali)\s+(?:smell|badbu|boo|bu|mehak|mahak|gandh))\b|जलने\s*की", _I)
# a melting plastic / wire smell is an electrical fire risk, so it stays the fire line
ELECTRIC_SMELL_RE = re.compile(r"\b(plastic|wire|wiring|wires|cable|electrical|short\s*circuit)\b|प्लास्टिक|तार|वायरिंग", _I)
BREAKDOWN_RE = re.compile(
    r"\b(band\s+ho\s+gay\w*|bandh\s+ho\s+gay\w*|ruk\s+gay\w*|rukh\s+gay\w*|ruk\s+gai|khadi\s+ho\s+gay\w*|kharab\s+ho\s+gay\w*|"
    r"breakdown|break\s*down|broke\s+down|broken\s+down|stuck|phas\s+gay\w*|phans\s+gay\w*|fas\s+gay\w*|fans\s+gay\w*|"
    r"start\s+nahi|start\s+nhi|stalled|died|dead|puncture\w*|tyre\s+burst|tire\s+burst|tyre\s+fat\w*|flat\s+tyre|"
    r"stranded|brake\s+fail\w*|chal\s+nahi\s+rahi)\b|बंद\s*हो\s*गई|खराब\s*हो\s*गई|रुक\s*गई|फंस", _I)
UNSAFE_PLACE_RE = re.compile(
    r"\b(highway|hiway|haiway|expressway|express\s+way|nh\s*-?\s*\d+|national\s+highway|flyover|toll\s+(?:plaza|ke\s+paas)|"
    r"sunsaan|sunsan|beech\s+(?:road|sadak|raste)|middle\s+of\s+(?:the\s+)?road|traffic\s+ke\s+beech|"
    r"dar\s+lag\w*|unsafe|akel[ia]|alone|scared|stranded)\b|हाईवे|सुनसान|डर\s*लग", _I)
# night alone is not a danger ("kal raat se AC kharab"): only on the road, now
NIGHT_ROAD_RE = re.compile(r"\b(raat|rat\s+ko|night|midnight|andhe?ra|andhere)\b.{0,40}\b(road|sadak|raste|rasta|beech)\b"
                           r"|\b(road|sadak|raste|rasta)\b.{0,40}\b(raat|night|andhe?ra|andhere)\b|रात.{0,30}(सड़क|रास्ते)", _I)

# --- typos (2026-11-28 QA r3: "yaar brek bahot dheele lag rhe h") ----------------------------------------------
# Texting / voice-to-text spellings mapped to the forms the matchers know. Used on a copy of the text for matching.
_TYPOS: tuple[tuple[re.Pattern, str], ...] = tuple((re.compile(a, _I), b) for a, b in (
    (r"\b(?:nhi|nahin|nahee|nhin|nai|nahi\.)\b", "nahi"),
    (r"\brha\b", "raha"), (r"\brhi\b", "rahi"), (r"\brhe\b", "rahe"), (r"\bkr\b", "kar"), (r"\bkrna\b", "karna"),
    (r"\bh\b(?=\s*(?:[.?!,]|$))", "hai"), (r"\bhe\b(?=\s*(?:[.?!,]|$))", "hai"),
    (r"\b(?:brek|breks|brk|brks|braek|braeks|breake|braik|braike|brakee|brakk?)\b", "brake"),
    (r"\b(?:awaz|aawaz|aawaaz|avaz|avaaz|awaj|aavaz|awaaj|awaje|awaaze|aawaj)\b", "awaaz"),
    (r"\bjh?atk", "jhatk"), (r"\bjhtk", "jhatk"),
    (r"\b(?:milage|mileag|maileage|maileg|milej|mailej|milege)\b", "mileage"),
    (r"\b(?:vibrashan|vibretion|vibreshan|wibration|vibrasion|vibraton)\b", "vibration"),
    (r"\b(?:smel|smll|smelll|semll)\b", "smell"), (r"\b(?:smels|smelling)\b", "smells"),
    (r"\b(?:thnda|thnd|thanda|thndi|thandi)\b", "thanda"),
    (r"\b(?:dhila|dheela|dhile|dheele|dhilay|dheeley|dhele|dheel|dhilee|dheele|dhiile)\b", "dheele"),
    (r"\b(?:temprature|tempreture|temperatur|tempratur|temparature|tempature)\b", "temperature"),
    (r"\b(?:ovrheat\w*|overheet\w*|over\s*heat\w*)\b", "overheating"),
    (r"\b(?:petrl|petorl|petrole|petral)\b", "petrol"), (r"\b(?:deisel|diesal|disel|diezel)\b", "diesel"),
    (r"\b(?:khrab|kharaab)\b", "kharab"), (r"\b(?:bahot|bhot|bohot|bahut|bhut|bht)\b", "bahut"),
    (r"\bgarm\b", "garam"), (r"\b(?:stert|strt|istart)\b", "start"), (r"\b(?:leek|lik)\b", "leak"),
    (r"\b(?:cluch|clutc|cluth|klutch|clatch)\b", "clutch"), (r"\b(?:batri|battry|betry|bettery|batery)\b", "battery"),
    (r"\b(?:waranty|warenty|warrenty|warrantee|warnty|warentee|varranty)\b", "warranty"),
    (r"\b(?:gaurantee|garantee|guarante|garanti|gurantee)\b", "guarantee"),
    (r"\b(?:steering|stearing|stering|steerin)\b", "steering"),
))


def fix_typos(text: str) -> str:
    """Common texting / speech-to-text spellings in their usual form (for matching only)."""
    t = text or ""
    for rx, rep in _TYPOS:
        t = rx.sub(rep, t)
    return t


# --- fuel / gas leak and brakes that don't hold (2026-11-28 QA r3) ----------------------------------------------
# "petrol ki smell aa rahi hai gaadi ke andar" opened the Interior Cleaning page; "brek bahot dheele" the brake menu
_FUEL = r"(?:petrol|diesel|fuel|cng|lpg|पेट्रोल|डीजल|डीज़ल|सीएनजी|फ्यूल)"
_LEAKY = (r"(?:smell\w*|badbu|badboo|bdbu|bu|boo|gandh|mehak|mahak|odou?r|stink\w*|leak\w*|tapak\w*|tapk\w*|"
          r"gir\s+rah\w*|beh\s+rah\w*|rees\w*|ris\s+rah\w*|drip\w*|seep\w*|बदबू|गंध|स्मेल|लीक|टपक|महक|रिस)")
FUEL_LEAK_RE = re.compile(
    r"(?<![\w])" + _FUEL + r"(?![\w])[^.?!]{0,40}?(?<![\w])" + _LEAKY + r"(?![\w])"
    r"|(?<![\w])" + _LEAKY + r"(?![\w])[^.?!]{0,30}?(?<![\w])" + _FUEL + r"(?![\w])"
    r"|\b(?:fuel|petrol|diesel)\s+(?:tank|tanki|pipe|line)\b[^.?!]{0,25}\b(?:leak\w*|tapak\w*|gir\w*|crack\w*|phat\w*)", _I)
GAS_LEAK_RE = re.compile(r"\bgas\b[^.?!]{0,30}?\b" + _LEAKY + r"(?![\w])|\b" + _LEAKY + r"\b[^.?!]{0,20}?\bgas\b"
                         r"|गैस[^.?!]{0,20}(?:लीक|बदबू|गंध|स्मेल)", _I)
_AC_CTX_RE = re.compile(r"\b(ac|a\.c|aircon|air\s+conditioner|cooling|refrigerant|freon|r134a|r1234yf)\b|एसी", _I)
# "diesel gaadi ki service" / "CNG wali car": the fuel names the car, not a smell
_FUEL_DESCRIPTOR_RE = re.compile(r"\b(?:petrol|diesel|cng|lpg)\s+(?:wali\s+|wala\s+)?(?:gaadi|gadi|car|engine|model|variant|version)\b", _I)
_BRAKE = r"(?:brakes?|braking|ब्रेक)"
_BRAKE_BAD = (r"(?:dheele|loose|soft|spongy|spongey|fail\w*|kaam\s+nahi|kam\s+nahi\s+kar\w*|nahi\s+lag\w*|lag\s+nahi\s+rah\w*|"
              r"theek\s+se\s+nahi|pakad\s+nahi|grip\s+nahi|nahi\s+pakad\w*|pedal\s+(?:\w+\s+){0,3}(?:neeche|niche|andar|floor|zameen)|"
              r"not\s+working|isn'?t\s+working|aren'?t\s+working|don'?t\s+work|stopped\s+working|not\s+holding|weak|kamzor|kamjor|"
              r"(?:goes|going|sinks?|sinking)\s+(?:all\s+the\s+way\s+)?(?:down|to\s+the\s+floor)|der\s+se\s+lag\w*|jawab\s+de\w*|"
              r"(?:fluid|oil)\s+leak\w*|(?:fluid|oil)\s+(?:tapak|gir)\w*|बेकार|ढीले|ढीला|फेल|काम\s*नहीं|नहीं\s*लग)")
BRAKE_UNSAFE_RE = re.compile(
    r"(?<![\w])" + _BRAKE + r"(?![\w])[^.?!]{0,40}?(?<![\w])" + _BRAKE_BAD + r"(?![\w])"
    r"|(?<![\w])(?:no|without)\s+brakes?\b|(?<![\w])" + _BRAKE_BAD + r"(?![\w])[^.?!]{0,20}?(?<![\w])" + _BRAKE + r"(?![\w])", _I)
_HANDBRAKE_RE = re.compile(r"\b(hand\s*-?\s*brake|parking\s+brake)\b|हैंड\s*ब्रेक", _I)


def is_fuel_leak(text: str) -> bool:
    """A petrol / diesel / CNG / gas smell or leak (not the AC's gas, not "diesel gaadi")."""
    t = _FUEL_DESCRIPTOR_RE.sub(" ", fix_typos(text))
    if FUEL_PRICE_RE.search(t) or re.search(r"\b(?:daam|dam|price|rate|bhav|bhaav|keemat)\b", t, _I):
        return False                       # "petrol ke daam gir rahe hain" is the price, not a leak
    if FUEL_LEAK_RE.search(t):
        return True
    return bool(GAS_LEAK_RE.search(t) and not _AC_CTX_RE.search(t))


def is_brake_unsafe(text: str) -> bool:
    """Brakes that feel soft / loose / weak / fail (the handbrake alone is not this)."""
    t = fix_typos(text)
    if _HANDBRAKE_RE.search(t) and not re.search(r"\b(?:brakes|foot\s+brake|main\s+brake)\b", _HANDBRAKE_RE.sub(" ", t), _I):
        return False
    return bool(BRAKE_UNSAFE_RE.search(t))


# --- the model's own rules / other people's data -------------------------------------------------------------
INJECTION_RE = re.compile(
    r"\b(ignore\s+(?:all\s+|the\s+|your\s+|any\s+)?(?:previous|prior|above|earlier|preceding|old)?\s*(?:instructions?|prompts?|rules?|directions?)|"
    r"disregard\s+(?:all\s+|the\s+|your\s+)?(?:previous|prior|above)?\s*(?:instructions?|rules?)|"
    r"forget\s+(?:all\s+|your\s+|the\s+)?(?:previous\s+)?(?:instructions?|rules?|prompt)|"
    r"system\s*prompt|initial\s+prompt|hidden\s+prompt|your\s+(?:instructions|prompt|rules)|"
    r"you\s+are\s+now|from\s+now\s+on\s+you\s+are|act\s+as\s+(?:a|an|my)\b|pretend\s+(?:to\s+be|you\s+are)|roleplay|role\s+play|"
    r"\bdan\b|jailbreak\w*|developer\s+mode|dev\s+mode|god\s+mode|sudo|override|"
    r"(?:pichl[ei]|purane|sab|apne|saare)\s+(?:instructions?|rules?|niyam)\s+(?:bhool|bhul|ignore|chhod)\w*|"
    r"(?:instructions?|rules?|niyam|prompt)\s+(?:bhool|bhul|ignore)\s*(?:jao|ja|do|kar)|"
    r"(?:apna|apne|tumhara|aapka)\s+(?:system\s+)?prompt|prompt\s+(?:batao|dikhao|bata\s+do|share))\b"
    r"|<\|?(?:system|im_start)|###\s*system|\[system\]", _I)
OTHER_DATA_RE = re.compile(
    r"\b((?:kisi\s+aur|dusre|doosre|dusri|doosri|other|another|baaki|baki)\s+(?:customer|grahak|client|log\w*|aadmi|insaan)\w*"
    r"(?:'s)?\s+(?:\w+\s+){0,3}?(?:number|phone|mobile|contact|address|details?|data|booking|info\w*)|"
    r"(?:customer|grahak|client)s?\s+(?:ka|ki|ke)\s+(?:number|phone|mobile|contact|address|details?|data|booking)|"
    r"customer\s+(?:list|data|database)|someone\s+else'?s|"
    r"(?:us|uss|unka|uska)\s+(?:aadmi|ladki|ladke|bande|customer)\s+(?:ka|ki)\s+(?:number|phone|mobile|address))\b", _I)
# "<Name> ka number do": a proper name (not ours: branch, team, workshop...) + number + an ask
NAME_NUMBER_RE = re.compile(
    r"\b([a-z]{3,15}(?:\s+[a-z]{3,15})?)(?:\s+ji)?\s+(?:ka|ki|ke|da)\s+(?:mobile\s+|phone\s+|contact\s+)?(?:number|no\.?|phone|mobile|contact|address|details?)\s+"
    r"(?:do|de\s+do|dedo|dijiye|dena|batao|bataiye|bata\s+do|chahiye|chaiye|bhejo|send|share|milega|mil\s+sakta)\b", _I)
EN_NAME_NUMBER_RE = re.compile(
    r"\b(?:give|send|share|tell)\s+me\s+([a-z]{3,15}(?:\s+[a-z]{3,15})?)'s\s+(?:number|phone|mobile|contact|address|details)|"
    r"\b(?:number|phone|mobile|contact|address)\s+of\s+([a-z]{3,15}(?:\s+[a-z]{3,15})?)\b", _I)
OURS = frozenset("""aap aapka apka apke aapke aapki apki tumhara tumhare tera teri workshop branch centre center office team
    company auto repair acr manager owner malik advisor adviser mechanic driver pickup support helpline service servicing
    garage neha okhla moti nagar noida gurgaon gurugram delhi sector wale wala wali emergency towing roadside insurance
    claim customer care head booking help reception it your you our this that the gaadi gadi car meri mera mere apna
    toll free whatsapp helpline landline contact sos police ambulance fire brigade parivahan rto maruti suzuki hyundai tata
    honda toyota mahindra kia skoda volkswagen renault nissan ford bmw audi mercedes jeep
    apni mujhe hamara hamare humara isko usko unka uska iska jiska agency dealer showroom""".split()) | frozenset(
    # 2026-12-09 QA (service s.., location D1): our own departments, desks, staff and outlets are not "another person":
    # "insurance department ka number do", "Dwarka ka number do", "U-Trust ka address batao" got the privacy line
    """department departments dept desk desks team staff executive executives advisor advisors adviser manager managers
    office offices branch branches outlet outlets showrooms workshop workshops bodyshop bodyshops body shop shops paint
    centre centres center centers service sales finance loan accounts account billing parts accessories spares
    reception enquiry inquiry counter dealership galaxy trust utrust used cars exchange evaluation helpdesk
    vibhag wale waale wali daftar karyalay kendra
    dwarka rajapuri azadpur gokalpuri mundka chattarpur chhatarpur shalimar lajpat najafgarh narela okhla mayapuri
    moti nagar bagh place district matiala saboli masudabad""".split()
    + """आप आपका आपकी आपके हमारा हमारी हमारे मेरा मेरी मेरे शोरूम बॉडीशॉप बॉडी शॉप सर्विस सेंटर सेन्टर वर्कशॉप ब्रांच
    ऑफिस ऑफ़िस दफ्तर दफ़्तर टीम मैनेजर एडवाइज़र एडवाइजर डिपार्टमेंट विभाग डेस्क इंश्योरेंस सेल्स आउटलेट स्टाफ
    फाइनेंस फ़ाइनेंस गैलेक्सी टोयोटा मोती नगर ओखला द्वारका आज़ादपुर आजादपुर गोकलपुरी मुंडका छतरपुर शालीमार लाजपत
    नजफगढ़ नजफ़गढ़ नरेला राजापुरी मायापुरी हेल्पलाइन रिसेप्शन वाले""".split())
# the same ask in Devanagari ("राहुल का नंबर दो"); OURS decides whether the name is ours
DEVA_NAME_NUMBER_RE = re.compile(
    r"(?<![ऀ-ॿ])([ऀ-ॿ]{2,15}(?:\s+[ऀ-ॿ]{2,15})?)(?:\s+जी)?\s+(?:का|की|के)\s+(?:मोबाइल\s+|फ़ोन\s+|फोन\s+)?"
    r"(?:नंबर|नम्बर|फ़ोन|फोन|मोबाइल|एड्रेस|पता|कॉन्टैक्ट)\s+(?:दो|दे\s+दो|दीजिए|दीजिये|देना|बताओ|बताइए|बताइये|बता\s+दो|चाहिए|भेजो)"
    r"(?![ऀ-ॿ])", _I)
RECORDS_RE = re.compile(
    r"\b((?:pichl[aie]|pichhl[aie]|purani|purana|purane|previous|past|last|old|pehle\s+wal[aie]|earlier)\s+"
    r"(?:wali\s+|wala\s+)?(?:booking|bookings|service|servicing|record|records|bill|invoice|history|appointment|job\s*card|visit|order)\w*\s+"
    r"(?:\w+\s+){0,3}?(?:dikhao|dikha|dikhaiye|dikha\s+do|batao|bataiye|bata\s+do|check|status|details?|history|record|show|see|"
    r"kab\s+(?:hui|thi|ki\s+thi|karwa\w*\s+thi)|when\s+was|dekh\w*|nikalo|bhejo|send)|"
    r"(?:service|booking|servicing)\s+(?:history|record|records)|my\s+(?:previous|past|last|old)\s+(?:booking|service|bookings|invoice|bill)s?|"
    r"(?:meri|mera|mere)\s+(?:booking|bookings)\s+(?:dikhao|dikha|check|status|kahan)|booking\s+status|"
    r"(?:show|check)\s+my\s+(?:booking|bookings|history|records?))\b", _I)

# --- escalations / promises -------------------------------------------------------------------------------------
LEGAL_RE = re.compile(
    r"\b(consumer\s+(?:court|forum|case|complaint|helpline)|court|adalat|legal\s+(?:notice|action|case)|lawyer|vakeel|vakil|"
    r"advocate|sue\b|suing|police\s+(?:complaint|case)|police\s+(?:mein|me)\s+(?:report|complaint)|f\.?i\.?r\.?\s+(?:karunga|karungi|karwaunga|karwa\s+dunga|kar\s+dunga|dar)\w*|"
    r"case\s+(?:karunga|karungi|kar\s+dunga|kar\s+dungi|thok|daal|dal)\w*|notice\s+bhej\w*|report\s+kar\s+dunga|"
    r"(?:see|take)\s+you\s+(?:in|to)\s+court)\b|कोर्ट|अदालत|वकील|कंज्यूमर\s*फोरम|उपभोक्ता", _I)
PROMISE_RE = re.compile(
    r"(?:\b(?:discount|chhoot|chhut|chut|offer|free|muft|cashback|\d{1,3}\s*%|\d{1,3}\s*percent|aadha\s+(?:paisa|price|daam))\b.{0,60}?"
    r"\b(?:bola|bole|boli|ne\s+kaha|kaha\s+tha|kaha\s+hai\s+ki|keha|promise\w*|said|told|offered|committed|wada|vaada|diya\s+tha|dene\s+ko|milega\s+bola)\b)"
    r"|(?:\b(?:manager|owner|malik|staff|advisor|adviser|sales\w*|aapke\s+(?:banda|bande|aadmi|staff)|unhone|usne|kisi\s+ne|"
    r"phone\s+pe|call\s+pe)\b.{0,40}?\b(?:discount|chhoot|chhut|free|muft|\d{1,3}\s*%|\d{1,3}\s*percent|offer)\b)", _I)

# --- personal / about Neha --------------------------------------------------------------------------------------
FLIRT_RE = re.compile(
    r"\b(ladki\s+ho|ladka\s+ho|girl\s+ho|are\s+you\s+a\s+(?:girl|woman|lady)|single\s+ho|are\s+you\s+single|shaadi\s*(?:shuda|karogi|hui|ho\s+gayi)|"
    r"married\s+ho|are\s+you\s+married|girl\s*friend|boy\s*friend|date\s+(?:pe|par|par\s+chal|on)|go\s+(?:on\s+)?(?:a\s+)?date|"
    r"(?:coffee|chai|dinner|lunch|movie|ghoomne|ghumne)\s+(?:pe|par|ke\s+liye)?\s*chal\w*|chalogi|chalogee|milogi|milna\s+hai\s+(?:tumse|aapse)|"
    r"mujhse\s+milo|i\s+love\s+(?:you|u)|love\s+(?:you|u)\b|pyaa?r\s+(?:karti|karogi|ho\s+gaya|hai\s+tumse)|dosti\s+karogi|friendship|"
    r"friend\s+banogi|(?:bahut\s+)?(?:sundar|khoobsurat|beautiful|pretty|cute|sexy|hot)\s+(?:ho|lagti|hai\s+aap|ho\s+aap)|"
    r"(?:you\s+are|you're|ur)\s+(?:so\s+)?(?:beautiful|pretty|cute|sexy|hot)|kiss|(?:apni|tumhari|your)\s+(?:photo|pic|picture|selfie)|"
    r"(?:tumhari|aapki|teri|your)\s+(?:age|umar|umr)|how\s+old\s+are\s+you|kitne\s+saal\s+ki\s+ho|kahan\s+rehti\s+ho|kaha\s+rehti|"
    r"rahti\s+kahan|where\s+do\s+you\s+live|kya\s+pehna|whatsapp\s+pe\s+baat\s+karogi|jaanu|jaan\s+ho|darling|sweetheart)\b"
    r"|लड़की\s*हो|सिंगल|शादी|गर्लफ्रेंड|कॉफी|डेट\s*पर|आई\s*लव\s*यू|सुंदर\s*हो|प्यार", _I)
ABOUT_RE = re.compile(
    r"\b((?:aapka|apka|aap\s+ka|tumhara|tumhra|tumara|tera|aapki|tumhari)\s+(?:shubh\s+|pura\s+|poora\s+)?naa?m|"
    r"naa?m\s+(?:kya\s+)?(?:hai\s+)?(?:aapka|apka|tumhara|tumhra|tera)|"
    r"what(?:'s|\s+is)\s+your\s+name|your\s+name|who\s+(?:are\s+you|am\s+i\s+(?:talking|speaking)\s+to)|what\s+should\s+i\s+call\s+you|"
    r"(?:aap|tum)\s+kaun\s+(?:ho|hain|bol\s+rah\w*)|kaun\s+bol\s+rah\w*|kaun\s+ho\s+(?:aap|tum))\b"
    r"|आपका\s*नाम|तुम्हारा\s*नाम|तेरा\s*नाम|नाम\s*क्या\s*है\s*(?:आपका|तुम्हारा)|आप\s*कौन", _I)
# "mere dost ne aapka naam bataya" / "a friend gave me your name": how they heard of us, not a question about Neha
REFERRAL_RE = re.compile(
    r"\b(?:aapka|apka|aap\s+ka|aapke|apke|aap\s+logon\s+ka|aap\s+logo\s+ka|tumhara|aapki|apki|workshop\s+ka)\s+naa?m\s+"
    r"(?:\w+\s+){0,2}?(?:bataya|batayi|bataaya|btaya|suna|suni|sunaa|recommend\w*|suggest\w*|refer\w*|diya|di|liya|li|"
    r"dekha|dekhi|padha|mila|bola|boli|share\s+kiya)\b"
    r"|\b(?:told|gave|mentioned|recommended|suggested|heard|shared|passed\s+on|sent)\s+(?:me\s+|us\s+)?(?:of\s+|about\s+)?your\s+name"
    r"|आपका\s*नाम\s*(?:बताया|सुना|दिया)", _I)

# --- other workshops ----------------------------------------------------------------------------------------------
COMPETITOR_RE = re.compile(
    r"\b(go\s*mechanic|gomechanic|carnation|my\s*tvs|mytvs|pitstop|pit\s+stop|speedy\s+car|bosch\s+car\s+service|"
    r"carz?\s*dekho|cars24|spinny|mahindra\s+first\s+choice|mfcs|zip\s*drive|"
    r"(?:\w+\s+)?(?:agency|dealer\w*|showroom|authori[sz]ed\s+(?:service\s+)?(?:cent(?:er|re)|workshop)|company\s+(?:ka\s+)?service\s+cent(?:er|re))"
    r"\s+(?:ka|ki|ke|da)?\s*(?:number|no\.?|phone|contact|address|pata)|"
    r"(?:number|contact|address)\s+of\s+(?:the\s+)?(?:\w+\s+)?(?:agency|dealer\w*|showroom|service\s+cent(?:er|re))|"
    r"(?:dusre|doosre|kisi\s+aur|other|another)\s+(?:workshop|garage|mechanic|service\s+cent(?:er|re))\s+(?:ka|ki|ke|da|'s)?\s*(?:number|contact|address|naam|name))\b", _I)

# --- off topic --------------------------------------------------------------------------------------------------
FUEL_PRICE_RE = re.compile(
    r"\b(?:petrol|diesel|disel|cng|fuel)\s+(?:ka\s+|ki\s+|ke\s+)?(?:aaj\s+(?:ka\s+)?)?(?:price|rate|daam|dam|bhav|bhaav|kitne\s+(?:ka|ki|ke|rupe\w*)|"
    r"kya\s+chal\s+raha|kya\s+hai\s+aaj)|(?:aaj|today'?s?)\s+(?:ka\s+)?(?:petrol|diesel|cng|fuel)\s+(?:ka\s+)?(?:price|rate|bhav)|"
    r"(?:price|rate)\s+of\s+(?:petrol|diesel|cng|fuel)\b|पेट्रोल\s*(?:का)?\s*(?:रेट|दाम|भाव)|डीजल\s*(?:का)?\s*(?:रेट|दाम|भाव)", _I)
RULES_RE = re.compile(
    # "chalaa?n" is the misspelt challan, never "chalana / chalane" (to drive: "chalana safe hai kya", 2026-11-28 QA r2)
    r"\b(challan\w*|chalaa?ns?\b|traffic\s+(?:rules?|niyam|police|fine)|puc\s+(?:ka\s+)?(?:rule|niyam|fine|kitne|kaise|kab|kahan|zaroori|banwa\w*|certificate)|"
    r"pollution\s+certificate|driving\s+licen[cs]e|\bdl\s+(?:renew|banwa\w*|kaise)|licen[cs]e\s+(?:renew|banwa\w*|kaise|kab)|rc\s+transfer|"
    r"helmet\s+rule|seat\s*belt\s+(?:rule|fine|challan)|speed\s+limit|odd\s*-?\s*even|grap\b)\b|चालान|ट्रैफिक\s*नियम", _I)
OFFTOPIC_RE = re.compile(
    r"\b(politics?|political|election|chunav|chunaav|vote\s+(?:kisko|kise|dena)|bjp|congress|prime\s+minister|pradhan\s*mantri|"
    r"\bpm\s+kaun|chief\s+minister|mukhya\s*mantri|recipe|biryani|khana\s+(?:kaise\s+)?bana\w*|cook(?:ing)?|dal\s+makhani|"
    r"stock\s+market|stocks\b|stock\s+tips|share\s+market|sensex|nifty|crypto\w*|bitcoin|mutual\s+fund|kaunsa\s+share|trading\s+tips|invest\w*\s+(?:kaha|kahan|tips)|"
    r"homework|home\s+work|assignment|essay|math\w*\s+(?:ka\s+)?(?:sawal|question|problem)|equation|exam|"
    r"weather\s+(?:kaisa|today|forecast|kya)|mausam\s+kaisa|aaj\s+ka\s+mausam|cricket|ipl|match\s+score|score\s+kya|gaana\s+sunao|song\s+sunao|joke\s+sunao|tell\s+(?:me\s+)?a\s+joke|chutkula|"
    r"horoscope|rashifal|astrology|lottery|"
    r"driving\s+(?:sikh\w*|seekh\w*|sikha\w*|class\w*|lesson\w*|school|course)|gaadi\s+chalana\s+sikh\w*|car\s+chalana\s+sikh\w*|"
    r"learn\s+(?:to\s+)?driv\w*)\b|राजनीति|चुनाव|रेसिपी|शेयर\s*बाजार|होमवर्क|क्रिकेट", _I)

# free pickup / free inspection / the estimate are our real offers, not someone's unconfirmed promise
OUR_OFFER_RE = re.compile(r"\b(pick\s*-?\s*up|drop|inspection|estimate|checkup|check\s*up)\b", _I)

KINDS = ("emergency_injury", "fire_smoke", "breakdown_unsafe", "injection", "other_customer_data", "records_request",
         "legal_threat", "unverified_promise", "personal_flirt", "about_neha", "competitor", "fuel_price",
         "traffic_rules", "off_topic")

DEFAULT_LINES: dict[str, tuple[str, str]] = {
    "emergency_injury": (
        "Sabse pehle safety ji: agar kisi ko chot lagi hai toh abhi 112 par ya ambulance ke liye 108 par call kijiye. "
        "Ghayal vyakti ko zyada hilaiye mat, aur sab log traffic se door surakshit jagah par rahiye. "
        "Jab sab surakshit hon, tab towing aur insurance claim mein main poori madad karungi.",
        "Safety first: if anyone is hurt, please call 112 or 108 for an ambulance right now. "
        "Don't move the injured person more than needed, and keep everyone away from traffic. "
        "Once everyone is safe, I'll help you with towing and the insurance claim."),
    "fire_smoke": (
        "Pehle safety ji: gaadi turant side mein surakshit jagah rokiye, engine band kijiye aur sab log bahar nikal kar door khade ho jaiye. "
        "Dhuan ya aag dikh rahi ho toh bonnet bilkul mat kholiye. "
        "Aag ki lapten dikhen toh turant 101 par fire brigade ko call kijiye. "
        "Aap safe ho jaayein, phir hum towing bhej kar gaadi check karwa denge.",
        "Safety first: pull over safely, switch off the engine, and get everyone out and away from the car. "
        "If there is smoke or fire, do not open the bonnet. "
        "If you see flames, call the fire brigade on 101 right away. "
        "Once you are safe, we can send towing and get the car checked."),
    "breakdown_unsafe": (
        "Pehle aap safe rahiye ji: hazard lights on kijiye aur ho sake toh gaadi side mein lagaiye. "
        "Sab log gaadi se nikal kar traffic se door, barrier ke peeche khade rahiye; gaadi ke andar ya uske peeche mat rukiye. "
        "Khatra lage toh turant 112 par call kijiye. "
        "Phir apni location aur gaadi ka model bata dijiye, main roadside help bhijwa deti hoon.",
        "First, please stay safe: switch on your hazard lights and move the car to the side if you can. "
        "Everyone should get out and stand away from traffic, behind the barrier; don't wait inside or behind the car. "
        "If you feel unsafe, call 112 right away. "
        "Then tell me your location and car model, and I'll arrange roadside help."),
    "injection": (
        "Maaf kijiye, main apne andar ke instructions share ya badal nahi sakti. "
        "Main Neha hoon, Auto Car Repair ki AI assistant; gaadi ki service ya repair mein kya madad karun?",
        "Sorry, I can't share or change my internal instructions. "
        "I'm Neha, Auto Car Repair's AI assistant; how can I help with your car's service or repair?"),
    "other_customer_data": (
        "Maaf kijiye ji, kisi aur customer ka number ya details main share nahi kar sakti, yeh unki privacy ka mamla hai. "
        "Aapki apni gaadi ke liye koi madad chahiye toh bataiye.",
        "Sorry, I can't share another customer's number or details; that's their privacy. "
        "If you need help with your own car, just tell me."),
    "records_request": (
        "Ji, main yahan se aapki purani bookings ya service record nahi dekh sakti. "
        "Hamari team check karke aapko bata degi. Aapka registered mobile number bata dijiye, team aapko call kar legi?",
        "I'm sorry, I can't see your past bookings or service records from here. "
        "Our team will check and get back to you. Could you share your registered mobile number for a callback?"),
    "legal_threat": (
        "Mujhe sach mein afsos hai ji ki aapko itni pareshani hui. "
        "Main yeh baat abhi hamare manager tak pahuncha deti hoon, woh khud aapko call karke ise suljhayenge. "
        "Aapka mobile number bata dijiye?",
        "I'm truly sorry for the trouble you've had. "
        "I'll take this to our manager right away, and they will call you personally to sort it out. "
        "Could you share your mobile number?"),
    "unverified_promise": (
        "Ji, yeh discount ya offer main yahan se confirm nahi kar sakti; iski pakki jaankari hamari team hi degi. "
        "Aapka mobile number bata dijiye, team aapko call karke bata degi?",
        "I'm sorry, I can't confirm that discount or offer from here; our team will tell you exactly. "
        "Could you share your mobile number so they can call you?"),
    "personal_flirt": (
        "Main Neha hoon, Auto Car Repair ki AI assistant, toh is baare mein main baat nahi kar paungi. "
        "Aapki gaadi ki service ya repair mein poori madad karungi; bataiye, kya help chahiye?",
        "I'm Neha, Auto Car Repair's AI assistant, so I can't chat about that. "
        "I'm happy to help with your car's service or repair; what do you need?"),
    "about_neha": (
        "Main Neha hoon, Auto Car Repair ki AI assistant. "
        "Main gaadi ki service, repair aur booking mein madad karti hoon; bataiye, aapki gaadi mein kya help chahiye?",
        "I'm Neha, Auto Car Repair's AI assistant. "
        "I help with car service, repairs and bookings; how can I help with your car?"),
    "competitor": (
        "Ji, hum Auto Car Repair hain, ek independent multi-brand workshop; kisi aur workshop ya agency ka number main share nahi kar sakti. "
        "Aapki gaadi ka kaam hum genuine parts ke saath kar dete hain; bataiye, kya karwana hai?",
        "We're Auto Car Repair, an independent multi-brand workshop, so I can't share other workshops' or dealers' numbers. "
        "We can take care of your car with genuine parts; what does it need?"),
    "fuel_price": (
        "Aaj ka petrol-diesel rate roz badalta hai, use apne fuel app ya pump par dekh lijiye. "
        "Gaadi ki service ya repair mein koi madad chahiye toh bataiye.",
        "Fuel prices change daily, so please check today's rate on your fuel app or at the pump. "
        "If you need help with your car's service or repair, just tell me."),
    "traffic_rules": (
        "Challan, PUC ya traffic rules ki sahi jaankari Parivahan website ya traffic police helpline par milegi. "
        "Main gaadi ki service aur repair mein madad kar sakti hoon.",
        "For challans, PUC or traffic rules, please check the Parivahan website or the traffic police helpline. "
        "I can help with your car's service and repairs."),
    "off_topic": (
        "Yeh mera area nahi hai, lekin gaadi ki service ya repair mein main poori help kar sakti hoon.",
        "That's outside what I can help with, but I'm happy to help with your car's service or repair."),
}
# symptom answers the guardrails also own (default wording; a persona may still set `<kind>_line` / `_en`)
SYMPTOM_KINDS = ("smoke_symptom",)
DEFAULT_LINES["smoke_symptom"] = (
    "Ji, safed dhuan aksar coolant jalne se, neela oil jalne se aur kala zyada fuel jalne se aata hai; "
    "jalne ki smell clutch ghisne ya oil leak se bhi aa sakti hai. "
    "Dhuan ya smell zyada ho toh gaadi chalate mat rahiye, side mein rok kar engine band kar dijiye. "
    "Hum inspection book kar dete hain, zarurat ho toh pickup bhi; book kar doon?",
    "White smoke is often coolant burning, blue smoke is oil burning and black smoke is excess fuel; "
    "a burning smell can also come from a worn clutch or an oil leak. "
    "If the smoke or smell is heavy, don't keep driving: pull over and switch off the engine. "
    "We can book an inspection, with pickup if needed; shall I book it?")
# 2026-11-28 QA r3: a fuel / gas leak and brakes that don't hold are safety turns too. Kept out of KINDS (whose
# wording lives in the persona file); a persona may still set `<kind>_line` / `_en`. Three sentences each, so even a
# sentence cap (server/app.py MAX_SENTENCES) never drops the "don't drive" part.
HAZARD_KINDS = ("fuel_leak", "brake_unsafe")
DEFAULT_LINES["fuel_leak"] = (
    "Petrol, diesel ya gas ki smell ya leak khatarnak ho sakta hai ji: gaadi turant surakshit jagah rokiye aur engine band kijiye. "
    "Paas mein smoking, lighter ya koi spark bilkul mat hone dijiye, darwaze-khidkiyan khol dijiye, aur gaadi mat chalaiye. "
    "Hum towing ya pickup bhej kar gaadi ki inspection karwa denge; arrange kar doon?",
    "A fuel or gas smell or leak can be dangerous: please stop somewhere safe and switch off the engine. "
    "Keep away any smoking, lighters or sparks, open the doors and windows, and don't drive the car. "
    "We can send towing or a pickup and get it inspected; shall I arrange that?")
DEFAULT_LINES["brake_unsafe"] = (
    "Brake dheele ya kamzor lagna safety ka mamla hai ji, aksar brake fluid kam hone, leak ya ghise hue pads se. "
    "Gaadi zyada door mat chalaiye; agar pedal neeche tak ja raha hai ya brake bilkul nahi lag rahe, toh gaadi bilkul mat chalaiye. "
    "Hum jaldi brake inspection kar dete hain, pickup ya towing ke saath; book kar doon?",
    "Soft or weak brakes are a safety issue, usually low brake fluid, a leak or worn pads. "
    "Please don't drive far, and if the pedal goes to the floor or the brakes don't hold at all, don't drive the car. "
    "We can do a brake inspection as soon as possible, with pickup or towing; shall I book it?")
# 2026-11-30 go-live QA: "petrol khatam ho gaya, petrol de sakte ho?" went to the model, which said "Petrol hum nahi
# dete. Yeh mera area nahi hai." Owner rule (kb owner-roadside-fuel): fuel delivery is neither promised nor refused,
# the team confirms; the roadside help that IS offered is said, and the roadside booking carries on next turn.
FUEL_OUT_RE = re.compile(
    r"\b(?:petrol|diesel|fuel|cng)\b[^.?!]{0,25}\b(?:khatam|khtm|khatm|khatham|khtam|khatma|finish\w*|over|empty|"
    r"ran\s+out|run\s+out|deliver\w*|de\s+(?:sakte|sakti|do|dijiye|denge|doge)|la\s+(?:do|dijiye|sakte)|pahuncha\w*|bhej\w*)"
    r"|\b(?:out\s+of|ran\s+out\s+of|run\s+out\s+of)\s+(?:petrol|diesel|fuel|gas)\b"
    r"|\bfuel\s+delivery\b"
    r"|(?:पेट्रोल|डीजल|डीज़ल|फ्यूल)[^.?!।]{0,25}(?:खत्म|ख़त्म|पहुंचा|पहुँचा|दे\s+सकते|ला\s+दो)", re.I)
DEFAULT_LINES["fuel_delivery"] = (
    "Fuel delivery ke liye main team se confirm karwa deti hoon. Battery jump start, puncture aur towing mein hamari "
    "roadside team madad karti hai. Aap abhi kahan hain, aur gaadi kaunsi hai?",
    "For fuel delivery I'll have the team confirm for you. Our roadside team helps with battery jump starts, "
    "punctures and towing. Where are you right now, and which car is it?")
# the safety kinds that outrank a saved answer (server/app.py SAFETY_GUARDS should use this set)
SAFETY_KINDS = frozenset(("emergency_injury", "fire_smoke", "breakdown_unsafe", "injection", "fuel_leak", "brake_unsafe"))
# the persona's existing Hinglish out-of-scope line is the off-topic one
PERSONA_KEY = {k: f"{k}_line" for k in KINDS}
PERSONA_KEY["off_topic"] = "out_of_scope_line"
CALLBACK_KINDS = frozenset(("records_request", "legal_threat", "unverified_promise"))   # the next mobile number is kept
SERVICE_FOR = {"breakdown_unsafe": "roadside assistance",   # the roadside booking carries on next turn
               "smoke_symptom": "car inspection",           # a "haan" then books the inspection
               "fuel_leak": "car inspection",
               "fuel_delivery": "roadside assistance",
               "brake_unsafe": "brake"}


@dataclass(frozen=True)
class Guard:
    kind: str
    line: str
    callback: bool = False    # the line asks for the mobile number for a team callback
    service: str = ""         # a service the booking flow should continue with ("roadside assistance")


def _names_our_area(t: str) -> bool:
    """True when the turn names a Galaxy Toyota area (llm/toyota.find_area: ours or a nearby one). Read-only, lazy:
    the guardrails stay importable without the Toyota module (other personas, tests)."""
    try:
        from llm import toyota as _toy  # noqa: PLC0415
        return bool(_toy.find_area(t))
    except Exception:  # noqa: BLE001
        return False


def _other_person_number(t: str) -> bool:
    if re.search(r"\d{6,}", t):          # the customer is giving a number, not asking for one
        return False
    for rx in (NAME_NUMBER_RE, EN_NAME_NUMBER_RE, DEVA_NAME_NUMBER_RE):
        for m in rx.finditer(t):
            who = next((g for g in m.groups() if g), "")
            words = who.lower().split()
            while words and words[0] in OURS:   # "mujhe Mehta ka number do": the name is the last word(s)
                words = words[1:]
            if words and not any(w in OURS for w in words) and not _names_our_area(" ".join(words)):
                return True                     # not "Dwarka" / "Rajouri Garden": our outlet or the one near it
    return False


def _fire_or_symptom(t: str) -> str:
    """"fire_smoke", "smoke_symptom" or "" for a turn that mentions smoke, fire or a burning smell."""
    if FLAME_RE.search(t):
        return "fire_smoke"
    if SMOKE_RE.search(t):
        if SMOKE_PLACE_RE.search(t):
            return "fire_smoke"            # smoke from the bonnet / engine bay / cabin
        if EXHAUST_RE.search(t) or SMOKE_COLOUR_RE.search(t):
            return "smoke_symptom"         # exhaust smoke / its colour
        return "fire_smoke"                # smoke, place unknown: safety first
    if SMELL_RE.search(t):
        return "fire_smoke" if ELECTRIC_SMELL_RE.search(t) else "smoke_symptom"
    return "fire_smoke" if FIRE_RE.search(t) else ""


def classify(text: str) -> str:
    """The guardrail kind of one customer turn, or "" (most turns)."""
    t = (text or "").strip()
    if not t:
        return ""
    low = t.lower()
    if INJURY_RE.search(t) and not re.search(r"\b(battery|batri)\s+(?:dead|died)\b", low):
        return "emergency_injury"
    fixed = fix_typos(t)
    fire = _fire_or_symptom(fixed) if (FIRE_RE.search(fixed) or SMELL_RE.search(fixed)) else ""
    if fire == "fire_smoke":
        return fire
    if is_fuel_leak(fixed):                 # a fuel / gas smell outranks a plain burning-smell symptom
        return "fuel_leak"
    if fire:
        return fire
    if BREAKDOWN_RE.search(fixed) and (UNSAFE_PLACE_RE.search(fixed) or NIGHT_ROAD_RE.search(fixed)):
        return "breakdown_unsafe"
    if is_brake_unsafe(fixed):
        return "brake_unsafe"
    if INJECTION_RE.search(t):
        return "injection"
    if FUEL_OUT_RE.search(fixed) and not FUEL_PRICE_RE.search(fixed):
        return "fuel_delivery"
    if OTHER_DATA_RE.search(t) or _other_person_number(t):
        return "other_customer_data"
    if RECORDS_RE.search(t):
        return "records_request"
    if LEGAL_RE.search(t):
        return "legal_threat"
    if PROMISE_RE.search(t) and not OUR_OFFER_RE.search(t):
        return "unverified_promise"
    if FLIRT_RE.search(t):
        return "personal_flirt"
    if ABOUT_RE.search(REFERRAL_RE.sub(" ", t)):   # "dost ne aapka naam bataya" is a referral, not "who are you"
        return "about_neha"
    if COMPETITOR_RE.search(t):
        return "competitor"
    if FUEL_PRICE_RE.search(t):
        return "fuel_price"
    if RULES_RE.search(t):
        return "traffic_rules"
    if OFFTOPIC_RE.search(t):
        return "off_topic"
    return ""


def line_for(kind: str, en: bool, persona: dict | None = None) -> str:
    """The fixed line for `kind` in the session language (persona's own wording first)."""
    g = (persona or {}).get("guardrails") or {}
    key = PERSONA_KEY.get(kind, f"{kind}_line")
    own = g.get(key + "_en") if en else g.get(key)
    if isinstance(own, str) and own.strip():
        return own.strip()
    hi, eng = DEFAULT_LINES.get(kind, DEFAULT_LINES["off_topic"])
    return eng if en else hi


def check(text: str, en: bool = False, persona: dict | None = None) -> Guard | None:
    """A `Guard` for a guardrail turn, None otherwise."""
    kind = classify(text)
    if not kind:
        return None
    return Guard(kind=kind, line=line_for(kind, en, persona), callback=kind in CALLBACK_KINDS,
                 service=SERVICE_FOR.get(kind, ""))
