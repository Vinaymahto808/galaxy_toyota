"""Roman-script Hinglish -> Devanagari for the Hindi words only.

Why: an English neural voice reading "aap kis area mein hain" applies English phonetics to the Hindi words
("mein" -> "mine", "hai" -> "hay"), which is what makes the bot sound robotic. A hi-IN voice pronounces
Devanagari natively and reads the English words that stay in Latin script with an Indian-English accent,
which is exactly the Delhi-NCR Hinglish we want.

Only words in the dictionary are converted; anything else (service, pickup, Gurgaon, AC, Swift) is left
alone, so an unknown Hindi word is never mangled worse than it is today. Punctuation and case are kept.
"""
from __future__ import annotations

import re

# Roman spelling (lower-case) -> Devanagari. Several spellings map to one word on purpose.
WORDS: dict[str, str] = {
    # greetings / particles
    "namaste": "नमस्ते", "namaskar": "नमस्कार", "ji": "जी", "haan": "हाँ", "ha": "हाँ", "han": "हाँ", "nahi": "नहीं",
    "nahin": "नहीं", "nai": "नहीं", "na": "ना", "bhi": "भी", "toh": "तो", "to": "तो", "hi": "ही", "aur": "और", "ya": "या",
    "lekin": "लेकिन", "par": "पर", "pe": "पे", "kyunki": "क्योंकि", "kyuki": "क्योंकि", "agar": "अगर", "phir": "फिर",
    "fir": "फिर", "bas": "बस", "sirf": "सिर्फ़", "matlab": "मतलब", "shukriya": "शुक्रिया", "dhanyavaad": "धन्यवाद",
    "maaf": "माफ़", "arre": "अरे", "achha": "अच्छा", "acha": "अच्छा", "accha": "अच्छा", "achi": "अच्छी", "achhi": "अच्छी",
    "theek": "ठीक", "thik": "ठीक", "sahi": "सही", "galat": "ग़लत", "bilkul": "बिल्कुल", "zaroor": "ज़रूर", "jarur": "ज़रूर",
    "haanji": "हाँ जी", "okay": "okay",
    # postpositions / pronouns
    "ka": "का", "ki": "की", "ke": "के", "ko": "को", "se": "से", "mein": "में", "me": "में", "main": "मैं", "mujhe": "मुझे",
    "mera": "मेरा", "meri": "मेरी", "mere": "मेरे", "hum": "हम", "humein": "हमें", "hume": "हमें", "hamara": "हमारा",
    "hamari": "हमारी", "hamare": "हमारे", "humara": "हमारा", "humari": "हमारी", "humare": "हमारे", "aap": "आप",
    "aapka": "आपका", "aapki": "आपकी", "aapke": "आपके", "aapko": "आपको", "aapse": "आपसे", "apna": "अपना", "apni": "अपनी",
    "apne": "अपने", "unka": "उनका", "unki": "उनकी", "unke": "उनके", "unko": "उनको", "uska": "उसका", "uski": "उसकी",
    "uske": "उसके", "usko": "उसको", "iska": "इसका", "iski": "इसकी", "iske": "इसके", "isko": "इसको", "yeh": "यह", "ye": "ये",
    "woh": "वो", "wo": "वो", "is": "इस", "us": "उस", "isme": "इसमें", "usme": "उसमें", "inme": "इनमें", "yahan": "यहाँ",
    "yaha": "यहाँ", "wahan": "वहाँ", "waha": "वहाँ", "sab": "सब", "sabhi": "सभी", "kuch": "कुछ", "kuchh": "कुछ", "koi": "कोई",
    "kisi": "किसी", "kis": "किस", "kaun": "कौन", "kaunsa": "कौनसा", "kaunsi": "कौनसी", "kaunse": "कौनसे", "konsa": "कौनसा",
    "konsi": "कौनसी", "kya": "क्या", "kyun": "क्यों", "kyu": "क्यों", "kab": "कब", "kahan": "कहाँ", "kaha": "कहाँ",
    "kaise": "कैसे", "kaisa": "कैसा", "kaisi": "कैसी", "kitna": "कितना", "kitni": "कितनी", "kitne": "कितने",
    "jo": "जो", "jab": "जब", "tab": "तब", "jahan": "जहाँ", "jaise": "जैसे", "waise": "वैसे", "aise": "ऐसे", "aisa": "ऐसा",
    "aisi": "ऐसी", "wala": "वाला", "wali": "वाली", "wale": "वाले", "liye": "लिए", "saath": "साथ", "sath": "साथ",
    "bina": "बिना", "baad": "बाद", "pehle": "पहले", "pahle": "पहले", "andar": "अंदर", "bahar": "बाहर", "upar": "ऊपर",
    "neeche": "नीचे", "paas": "पास", "taraf": "तरफ़", "tak": "तक", "hisaab": "हिसाब", "hisab": "हिसाब", "alawa": "अलावा",
    # verbs: hona / karna / forms
    "hai": "है", "hain": "हैं", "hoon": "हूँ", "hu": "हूँ", "hun": "हूँ", "ho": "हो", "tha": "था", "thi": "थी", "the": "थे",
    "hoga": "होगा", "hogi": "होगी", "honge": "होंगे", "hona": "होना", "hone": "होने", "hota": "होता", "hoti": "होती",
    "hote": "होते", "hua": "हुआ", "hui": "हुई", "hue": "हुए", "jayega": "जाएगा", "jayegi": "जाएगी", "jayenge": "जाएंगे",
    "jaega": "जाएगा", "jaegi": "जाएगी", "jaana": "जाना", "jaate": "जाते", "jaata": "जाता", "jaati": "जाती", "gaya": "गया",
    "gayi": "गई", "gaye": "गए", "gai": "गई", "aana": "आना", "aata": "आता", "aati": "आती", "aate": "आते", "aaye": "आए",
    "aayi": "आई", "aaya": "आया", "aaiye": "आइए", "karna": "करना", "karne": "करने", "karni": "करनी", "karta": "करता",
    "karti": "करती", "karte": "करते", "karo": "करो", "kar": "कर", "karo": "करो", "kijiye": "कीजिए", "kijiye": "कीजिए",
    "kariye": "करिए", "karein": "करें", "kare": "करे", "karenge": "करेंगे", "karegi": "करेगी", "karega": "करेगा",
    "karke": "करके", "kiya": "किया", "kiye": "किए", "karwa": "करवा", "karwana": "करवाना", "karwani": "करवानी",
    "karwaiye": "करवाइए", "karwa": "करवा", "karwate": "करवाते", "karwa": "करवा", "karwaye": "करवाएं",
    "dena": "देना", "deti": "देती", "deta": "देता", "dete": "देते", "dijiye": "दीजिए", "do": "दो", "de": "दे",
    "dunga": "दूँगा", "dungi": "दूँगी", "denge": "देंगे", "diya": "दिया", "lena": "लेना", "leti": "लेती", "leta": "लेता",
    "lete": "लेते", "lijiye": "लीजिए", "lo": "लो", "le": "ले", "liya": "लिया", "lein": "लें", "lenge": "लेंगे",
    "bata": "बता", "batana": "बताना", "batati": "बताती", "batata": "बताता", "bataiye": "बताइए", "batao": "बताओ",
    "bataungi": "बताऊँगी", "batayenge": "बताएंगे", "bataye": "बताएं", "batayein": "बताएं", "batayega": "बताएगा",
    "batayegi": "बताएगी", "bol": "बोल", "boliye": "बोलिए", "bolo": "बोलो", "bolna": "बोलना", "bolte": "बोलते",
    "bolti": "बोलती", "sun": "सुन", "suniye": "सुनिए", "sunti": "सुनती", "sunna": "सुनना", "sunte": "सुनते",
    "dekh": "देख", "dekhiye": "देखिए", "dekho": "देखो", "dekhte": "देखते", "dekhti": "देखती", "dekhna": "देखना",
    "dekhenge": "देखेंगे", "dekh": "देख", "samajh": "समझ", "samjha": "समझा", "samjhi": "समझी", "samajhna": "समझना",
    "chahiye": "चाहिए", "chahte": "चाहते", "chahti": "चाहती", "chahta": "चाहता", "chahenge": "चाहेंगे",
    "chahengi": "चाहेंगी", "sakte": "सकते", "sakti": "सकती", "sakta": "सकता", "sakenge": "सकेंगे", "paayi": "पाई",
    "paya": "पाया", "paa": "पा", "paate": "पाते", "raha": "रहा", "rahi": "रही", "rahe": "रहे", "rahega": "रहेगा",
    "rahegi": "रहेगी", "rakhiye": "रखिए", "rakh": "रख", "rakhte": "रखते", "lagega": "लगेगा", "lagegi": "लगेगी",
    "lagta": "लगता", "lagti": "लगती", "lagte": "लगते", "laga": "लगा", "lagi": "लगी", "milega": "मिलेगा",
    "milegi": "मिलेगी", "milta": "मिलता", "milti": "मिलती", "milte": "मिलते", "mil": "मिल", "mila": "मिला",
    "chalta": "चलता", "chalti": "चलती", "chalte": "चलते", "chalate": "चलाते", "chalega": "चलेगा", "chalegi": "चलेगी",
    "chal": "चल", "chaliye": "चलिए", "bhej": "भेज", "bhejti": "भेजती", "bhejta": "भेजता", "bhejna": "भेजना",
    "bhej": "भेज", "bhijwa": "भिजवा", "bhejenge": "भेजेंगे", "uthwa": "उठवा", "uthwani": "उठवानी", "aa": "आ",
    "aaunga": "आऊँगा", "aayegi": "आएगी", "aayega": "आएगा", "aayenge": "आएंगे", "jaa": "जा", "jaiye": "जाइए",
    "soch": "सोच", "sochte": "सोचते", "sochiye": "सोचिए", "pooch": "पूछ", "poochiye": "पूछिए", "poochna": "पूछना",
    "pucho": "पूछो", "puchiye": "पूछिए", "banwa": "बनवा", "banana": "बनाना", "ban": "बन", "banega": "बनेगा",
    "banegi": "बनेगी", "khul": "खुल", "khula": "खुला", "khuli": "खुली", "khulta": "खुलता", "band": "बंद",
    "ruk": "रुक", "rukiye": "रुकिए", "thoda": "थोड़ा", "thodi": "थोड़ी", "thode": "थोड़े", "zyada": "ज़्यादा",
    "jyada": "ज़्यादा", "kam": "कम", "bahut": "बहुत", "bohot": "बहुत", "bahot": "बहुत", "poora": "पूरा", "poori": "पूरी",
    "pura": "पूरा", "puri": "पूरी", "ek": "एक", "do": "दो", "teen": "तीन", "chaar": "चार", "paanch": "पाँच",
    "das": "दस", "lakh": "लाख", "hazaar": "हज़ार", "hazar": "हज़ार", "rupaye": "रुपये", "rupay": "रुपये", "paise": "पैसे",
    # nouns / adjectives common in a workshop / showroom call
    "gaadi": "गाड़ी", "gadi": "गाड़ी", "gaadiyan": "गाड़ियाँ", "kaam": "काम", "baat": "बात", "baatein": "बातें",
    "din": "दिन", "raat": "रात", "subah": "सुबह", "shaam": "शाम", "aaj": "आज", "kal": "कल", "parso": "परसों",
    "abhi": "अभी", "turant": "तुरंत", "jaldi": "जल्दी", "der": "देर", "waqt": "वक़्त", "time": "time", "ghar": "घर",
    "jagah": "जगह", "pata": "पता", "number": "number", "naam": "नाम", "dikkat": "दिक्कत", "pareshani": "परेशानी",
    "awaaz": "आवाज़", "awaz": "आवाज़", "thanda": "ठंडा", "thandi": "ठंडी", "garam": "गरम", "dhuan": "धुआँ",
    "jhatka": "झटका", "kharab": "ख़राब", "naya": "नया", "nayi": "नई", "purana": "पुराना", "purani": "पुरानी",
    "chota": "छोटा", "choti": "छोटी", "bada": "बड़ा", "badi": "बड़ी", "sasta": "सस्ता", "sasti": "सस्ती",
    "mehnga": "महँगा", "mehngi": "महँगी", "mahanga": "महँगा", "sahi": "सही", "asli": "असली", "nakli": "नकली",
    "tez": "तेज़", "dheere": "धीरे", "aaram": "आराम", "aasaan": "आसान", "mushkil": "मुश्किल", "zaroori": "ज़रूरी",
    "jaruri": "ज़रूरी", "khaas": "ख़ास", "alag": "अलग", "wapas": "वापस", "wapis": "वापस", "saamne": "सामने",
    "insaan": "इंसान", "aadmi": "आदमी", "bhai": "भाई", "sir": "sir", "madam": "madam", "team": "team",
    "haftе": "हफ़्ते", "hafte": "हफ़्ते", "hafta": "हफ़्ता", "mahina": "महीना", "mahine": "महीने", "saal": "साल",
    "baar": "बार", "dobara": "दोबारा", "phirse": "फिर से", "ekdum": "एकदम", "kaafi": "काफ़ी", "kafi": "काफ़ी",
    "shayad": "शायद", "pakka": "पक्का", "pakki": "पक्की", "sach": "सच", "jhoot": "झूठ", "umeed": "उम्मीद",
    "madad": "मदद", "sawaal": "सवाल", "sawal": "सवाल", "jawaab": "जवाब", "jawab": "जवाब", "kharcha": "ख़र्चा",
    "daam": "दाम", "keemat": "क़ीमत", "badhiya": "बढ़िया", "mast": "मस्त", "theekhai": "ठीक है",
    "gurgaon": "Gurgaon", "dilli": "दिल्ली", "noida": "Noida",
    # names the persona says about herself (an English voice reads "Neha" as "Nee-ha")
    "neha": "नेहा", "riya": "रिया", "priya": "प्रिया",
    # 2026-11-28: Hindi words of the fixed lines that were still Latin (Swara read "doon" as "दून")
    "doon": "दूँ", "dono": "दोनों", "maine": "मैंने", "ismein": "इसमें", "usmein": "उसमें", "isliye": "इसलिए",
    "taaki": "ताकि", "har": "हर", "ghante": "घंटे", "ghanta": "घंटा", "jata": "जाता", "jati": "जाती", "jate": "जाते",
    "padta": "पड़ता", "padti": "पड़ती", "padega": "पड़ेगा", "padegi": "पड़ेगी", "seedha": "सीधा", "diye": "दिए",
    "karwane": "करवाने", "zaroorat": "ज़रूरत", "khol": "खोल", "baje": "बजे", "sabse": "सबसे", "khud": "ख़ुद",
    "jisme": "जिसमें", "shuru": "शुरू", "bhejiye": "भेजिए", "hamein": "हमें", "poore": "पूरे", "saare": "सारे",
}

# 2026-12-01 speech QA: Hindi words of real replies that were still Latin. Swara guessed them through its English
# front-end ("mat" -> "मैट" risk), and a Devanagari customer saw them in Roman inside a Hindi line ("इसके baare में
# और कुछ jaanna है"). Counted over 15 test calls + data/spoken_lines.json + the fast answers. Added after the original
# list, so fastpath.to_roman (reads WORDS backwards, first spelling wins) keeps its existing spellings.
_MORE_WORDS = {
    "jaanna": "जानना", "jaanne": "जानने", "jaankari": "जानकारी", "baare": "बारे", "cheez": "चीज़", "cheezein": "चीज़ें",
    "mat": "मत", "degi": "देगी", "dega": "देगा", "dein": "दें", "dene": "देने", "aksar": "अक्सर", "kamzor": "कमज़ोर",
    "rahiye": "रहिए", "log": "लोग", "logon": "लोगों", "nikal": "निकल", "peeche": "पीछे", "khade": "खड़े", "khada": "खड़ा",
    "lage": "लगे", "lag": "लग", "lagate": "लगाते", "lagaiye": "लगाइए", "lagenge": "लगेंगे", "lagani": "लगानी",
    "ghis": "घिस", "ghisne": "घिसने", "ghisein": "घिसें", "yahin": "यहीं", "wahin": "वहीं", "chinta": "चिंता",
    "jayaz": "जायज़", "kabhi": "कभी", "lagbhag": "लगभग", "karun": "करूँ", "karoon": "करूँ", "karungi": "करूँगी",
    "karunga": "करूँगा", "aakar": "आकर", "lekar": "लेकर", "dekhkar": "देखकर", "zyadatar": "ज़्यादातर", "chhota": "छोटा",
    "chhoti": "छोटी", "chhote": "छोटे", "sake": "सके", "sakein": "सकें", "khatra": "ख़तरा", "rokiye": "रोकिए",
    "rok": "रोक", "aag": "आग", "dikh": "दिख", "dikhe": "दिखे", "dikhen": "दिखें", "dikhte": "दिखते", "kholiye": "खोलिए",
    "jaayein": "जाएँ", "jaaye": "जाए", "doori": "दूरी", "bhejne": "भेजने", "cheekhne": "चीखने", "chalaiye": "चलाइए",
    "chalne": "चलने", "afsos": "अफ़सोस", "pahuncha": "पहुँचा", "pahunch": "पहुँच", "ise": "इसे", "usi": "उसी",
    "isi": "इसी", "la": "ला", "ja": "जा", "di": "दी", "jaisa": "जैसा", "jaisi": "जैसी", "bataya": "बताया",
    "batayi": "बताई", "batate": "बताते", "rehte": "रहते", "rehti": "रहती", "rehta": "रहता", "taur": "तौर", "aam": "आम",
    "nazdeek": "नज़दीक", "chhod": "छोड़", "khule": "खुले", "wajah": "वजह", "gaadiyon": "गाड़ियों", "badalte": "बदलते",
    "badalne": "बदलने", "badalna": "बदलना", "badalni": "बदलनी", "badlein": "बदलें", "mausam": "मौसम",
    "shamil": "शामिल", "chamak": "चमक", "dhool": "धूल", "paani": "पानी", "aane": "आने", "aani": "आनी", "baaki": "बाकी",
    "aage": "आगे", "jisse": "जिससे", "kai": "कई", "banta": "बनता", "chaaron": "चारों", "bachati": "बचाती",
    "bachane": "बचाने", "saaf": "साफ़", "safai": "सफ़ाई", "payega": "पाएगा", "marzi": "मर्ज़ी", "yaani": "यानी",
    "warna": "वरना", "tarah": "तरह", "dekhne": "देखने", "bade": "बड़े", "utha": "उठा", "dhyan": "ध्यान",
    "barabar": "बराबर", "zang": "ज़ंग", "chahein": "चाहें", "salah": "सलाह", "badh": "बढ़", "chakkar": "चक्कर",
    "naye": "नए", "tabhi": "तभी", "pahiye": "पहिए", "toot": "टूट", "hata": "हटा", "kinare": "किनारे", "takkar": "टक्कर",
    "hafton": "हफ़्तों", "khatam": "ख़त्म", "nazar": "नज़र", "asar": "असर", "milne": "मिलने", "lene": "लेने",
    "walon": "वालों", "dilwa": "दिलवा", "kara": "करा", "lijiyega": "लीजिएगा", "dijiyega": "दीजिएगा",
    "bataiyega": "बताइएगा", "kijiyega": "कीजिएगा", "ghabraiye": "घबराइए", "pareshan": "परेशान", "seedhe": "सीधे",
    "jitna": "जितना", "jitni": "जितनी", "chuki": "चुकी", "chuka": "चुका", "humne": "हमने", "aapne": "आपने",
    "unhe": "उन्हें", "unhein": "उन्हें", "hamesha": "हमेशा", "pehli": "पहली", "pehla": "पहला", "doosra": "दूसरा",
    "doosri": "दूसरी", "raste": "रास्ते", "rasta": "रास्ता", "beech": "बीच", "zarurat": "ज़रूरत", "zarur": "ज़रूर",
    "samajhti": "समझती", "paayi": "पाई", "karwaenge": "करवाएंगे", "karwayenge": "करवाएंगे", "bhijwa": "भिजवा",
    "maariye": "मारिए", "shubh": "शुभ", "kahiye": "कहिए", "rakhna": "रखना", "rakhein": "रखें", "sakoon": "सकूँ",
}
for _k, _v in _MORE_WORDS.items():
    WORDS.setdefault(_k, _v)

# 2026-12-09 QA (service, sales, locations): Hindi words of the Galaxy Toyota fixed lines / fast answers that a
# Devanagari customer still saw in Roman ("saaton दिन", "khulte हैं", "bechti हूँ", "laiye", "bata saken", "Kripya").
_GT_WORDS = {
    "saaton": "सातों", "saat": "सात", "khulte": "खुलते", "khulta": "खुलता", "khulti": "खुलती", "bechti": "बेचती",
    "bechte": "बेचते", "rakhti": "रखती", "rakhte": "रखते", "laiye": "लाइए", "laaiye": "लाइए", "laiyega": "लाइएगा",
    "laana": "लाना", "surakshit": "सुरक्षित", "yaad": "याद", "saken": "सकें", "bataun": "बताऊँ", "bataoon": "बताऊँ",
    "leni": "लेनी", "lena": "लेना", "kripya": "कृपया", "karwaun": "करवाऊँ", "karwaoon": "करवाऊँ", "seedhi": "सीधी",
    "suvidha": "सुविधा", "daal": "डाल", "ghanton": "घंटों", "shaamil": "शामिल", "lapten": "लपटें", "kharidi": "ख़रीदी",
    "kharidni": "ख़रीदनी", "jise": "जिसे", "badha": "बढ़ा", "lagwana": "लगवाना", "pichhli": "पिछली", "pichli": "पिछली",
    "pichhle": "पिछले", "pichle": "पिछले", "judte": "जुड़ते", "judta": "जुड़ता", "waah": "वाह", "saari": "सारी",
    "pasand": "पसंद", "samjhaungi": "समझाऊँगी", "unhone": "उन्होंने", "ne": "ने", "hon": "हों", "jald": "जल्द",
    "sampark": "संपर्क", "inmein": "इनमें", "unse": "उनसे", "paayein": "पाएँ", "andaaza": "अंदाज़ा", "zikr": "ज़िक्र",
    "lambi": "लंबी", "dabate": "दबाते", "dabaiye": "दबाइए", "lagaungi": "लगाऊँगी", "kismein": "किसमें", "padte": "पड़ते",
    "doosre": "दूसरे", "kifayati": "किफ़ायती", "bana": "बना", "bani": "बनी", "banti": "बनती", "mangwa": "मँगवा",
    "rakhiyega": "रखिएगा", "badhta": "बढ़ता", "badhne": "बढ़ने", "badhayein": "बढ़ाएँ", "badalta": "बदलता",
    "uttam": "उत्तम", "hawa": "हवा", "itna": "इतना", "kehti": "कहती", "ginti": "गिनती", "badlaav": "बदलाव",
    "maafi": "माफ़ी", "shehar": "शहर", "milengi": "मिलेंगी", "bachat": "बचत", "legi": "लेगी", "dikhti": "दिखती",
    "fayda": "फ़ायदा", "tayyar": "तैयार", "likha": "लिखा", "payenge": "पाएँगे", "teeno": "तीनों", "teenon": "तीनों",
    "poochte": "पूछते", "chali": "चली", "sankhya": "संख्या", "pahunchati": "पहुँचाती", "paisa": "पैसा",
    "nuksaan": "नुकसान", "roop": "रूप", "isse": "इससे", "maang": "माँग", "jaayega": "जाएगा", "bhejo": "भेजो",
    "bhejte": "भेजते", "yahi": "यही", "sa": "सा", "si": "सी", "li": "ली", "ab": "अब", "gali": "गली",
    "dopahar": "दोपहर", "dophar": "दोपहर", "khule": "खुले", "jaisi": "जैसी", "milti": "मिलती", "milte": "मिलते",
    "hisaab": "हिसाब", "hisab": "हिसाब", "chalne": "चलने", "padegi": "पड़ेगी", "jaankari": "जानकारी", "seedhe": "सीधे",
    "kaunsa": "कौनसा", "konsa": "कौनसा", "konsi": "कौनसी", "kaunse": "कौनसे", "nayi": "नई", "naya": "नया",
    "purani": "पुरानी", "purana": "पुराना", "kharidna": "ख़रीदना", "lijiye": "लीजिए", "dijiye": "दीजिए",
    "bataiye": "बताइए", "sakti": "सकती", "sakta": "सकता", "jayegi": "जाएगी", "jayega": "जाएगा", "hoti": "होती",
    "hota": "होता", "hote": "होते", "rupaye": "रुपये", "rupay": "रुपये", "hazaar": "हज़ार", "hazar": "हज़ार",
    "crore": "करोड़", "karod": "करोड़", "rakhungi": "रखूँगी", "rakhunga": "रखूँगा", "dungi": "दूँगी",
    "karwa": "करवा", "karwati": "करवाती", "batati": "बताती", "bataungi": "बताऊँगी", "dilwati": "दिलवाती",
    "samjhaun": "समझाऊँ", "likhi": "लिखी", "likhe": "लिखे", "paungi": "पाऊँगी", "chahen": "चाहें",
    "bataayegi": "बताएगी", "batayegi": "बताएगी", "karwaungi": "करवाऊँगी", "jis": "जिस", "dekhni": "देखनी",
    "laayenge": "लाएँगे", "karu": "करूँ", "bharne": "भरने", "dusri": "दूसरी", "reh": "रह", "behtar": "बेहतर",
    "sunke": "सुनके", "dubara": "दुबारा", "lagna": "लगना", "chunein": "चुनें", "mamla": "मामला", "bhaiya": "भैया",
    "pure": "पूरे", "jiska": "जिसका", "dekha": "देखा", "paaya": "पाया",
    "jaye": "जाए", "baithe": "बैठे", "dukh": "दुख", "puchh": "पूछ", "chalana": "चलाना", "saku": "सकूँ",
}
for _k, _v in _GT_WORDS.items():
    WORDS.setdefault(_k, _v)

# 2026-11-28 ("car sounds awkward"): English words left in Latin are read by hi-IN Swara with a guessed
# phonetics that changes with the neighbours. Measured with Swara + Whisper: "car le aaiye" -> "का ले आए",
# "car's" -> "कास", "oil" -> "ओई", "gear" -> "गिया", "genuine" -> "जन्यून", "number" -> "नमबर", "OEM" -> "OM",
# "AB" (in DL 3C AB 1234) -> "अब", "Creta" -> "Crater", "Venue" -> "Venning", "i20" -> "I-B's",
# "WagonR" -> "Wegener", "Delhi" -> "डेली". The workshop vocabulary therefore gets its natural Hindi spelling,
# which Swara reads the same way every time. Kept apart from WORDS: fastpath.to_roman reads WORDS backwards
# and hindi_ratio counts Hindi words only. Keys are lower-case; lookups are case-insensitive.
LEXICON: dict[str, str] = {
    # the car itself
    "car": "कार", "cars": "कार्स", "vehicle": "व्हीकल", "vehicles": "व्हीकल्स", "auto": "ऑटो",
    "repair": "रिपेयर", "repairs": "रिपेयर्स", "service": "सर्विस", "services": "सर्विसेज़", "servicing": "सर्विसिंग",
    "number": "नंबर", "model": "मॉडल", "brand": "ब्रांड", "brands": "ब्रांड्स",
    # parts / systems
    "brake": "ब्रेक", "brakes": "ब्रेक्स", "clutch": "क्लच", "gear": "गियर", "gearbox": "गियरबॉक्स", "engine": "इंजन",
    "battery": "बैटरी", "batteries": "बैटरीज़", "tyre": "टायर", "tyres": "टायर्स", "tire": "टायर", "tires": "टायर्स",
    "wheel": "व्हील", "wheels": "व्हील्स", "oil": "ऑयल", "filter": "फ़िल्टर", "filters": "फ़िल्टर्स", "coolant": "कूलेंट",
    "fluid": "फ़्लूइड", "fluids": "फ़्लूइड्स", "suspension": "सस्पेंशन", "steering": "स्टीयरिंग", "bumper": "बंपर",
    "bonnet": "बोनट", "windshield": "विंडशील्ड", "wiper": "वाइपर", "wipers": "वाइपर्स", "headlight": "हेडलाइट",
    "light": "लाइट", "lights": "लाइट्स", "mirror": "मिरर", "door": "डोर", "dashboard": "डैशबोर्ड",
    "compressor": "कंप्रेसर", "radiator": "रेडिएटर", "silencer": "साइलेंसर", "horn": "हॉर्न", "body": "बॉडी",
    "panel": "पैनल", "interior": "इंटीरियर", "exterior": "एक्सटीरियर", "part": "पार्ट", "parts": "पार्ट्स",
    "genuine": "जेनुइन", "original": "ओरिजिनल", "aftermarket": "आफ़्टरमार्केट", "fuel": "फ़्यूल", "petrol": "पेट्रोल",
    "diesel": "डीज़ल", "electrical": "इलेक्ट्रिकल", "wiring": "वायरिंग", "pad": "पैड", "pads": "पैड्स",
    # work done
    "alignment": "अलाइनमेंट", "balancing": "बैलेंसिंग", "denting": "डेंटिंग", "dent": "डेंट", "painting": "पेंटिंग",
    "paint": "पेंट", "polish": "पॉलिश", "polishing": "पॉलिशिंग", "coating": "कोटिंग", "ceramic": "सिरेमिक",
    "detailing": "डिटेलिंग", "wash": "वॉश", "washing": "वॉशिंग", "cleaning": "क्लीनिंग", "rubbing": "रबिंग",
    "inspection": "इंस्पेक्शन", "diagnosis": "डायग्नोसिस", "scanning": "स्कैनिंग", "check": "चेक",
    "checkup": "चेकअप", "change": "चेंज", "replacement": "रिप्लेसमेंट", "replace": "रिप्लेस", "damage": "डैमेज",
    "scratch": "स्क्रैच", "scratches": "स्क्रैचेज़", "problem": "प्रॉब्लम", "issue": "इश्यू", "towing": "टोइंग",
    # money / paperwork
    "insurance": "इंश्योरेंस", "claim": "क्लेम", "claims": "क्लेम्स", "cashless": "कैशलेस", "cash": "कैश",
    "policy": "पॉलिसी", "surveyor": "सर्वेयर", "estimate": "एस्टिमेट", "warranty": "वारंटी", "guarantee": "गारंटी",
    "payment": "पेमेंट", "price": "प्राइस", "bill": "बिल", "invoice": "इनवॉइस", "discount": "डिस्काउंट",
    "offer": "ऑफ़र", "free": "फ़्री", "approval": "अप्रूवल", "depreciation": "डेप्रिसिएशन",
    # booking flow
    "pickup": "पिकअप", "drop": "ड्रॉप", "booking": "बुकिंग", "book": "बुक", "slot": "स्लॉट", "confirm": "कन्फ़र्म",
    "confirmation": "कन्फ़र्मेशन", "callback": "कॉलबैक", "call": "कॉल", "workshop": "वर्कशॉप",
    "workshops": "वर्कशॉप्स", "mechanic": "मैकेनिक", "mechanics": "मैकेनिक्स", "technician": "टेक्नीशियन",
    "advisor": "एडवाइज़र", "centre": "सेंटर", "center": "सेंटर", "location": "लोकेशन", "address": "एड्रेस",
    "whatsapp": "व्हाट्सऐप", "website": "वेबसाइट", "form": "फ़ॉर्म", "photo": "फ़ोटो", "photos": "फ़ोटोज़",
    # places
    "delhi": "दिल्ली", "gurugram": "गुरुग्राम", "gurgaon": "गुड़गाँव", "noida": "नोएडा", "faridabad": "फ़रीदाबाद",
    "ghaziabad": "ग़ाज़ियाबाद", "dwarka": "द्वारका", "okhla": "ओखला", "sector": "सेक्टर", "phase": "फ़ेज़",
    "nagar": "नगर", "moti": "मोती",
    # makes
    "maruti": "मारुति", "suzuki": "सुज़ुकी", "hyundai": "ह्युंडई", "tata": "टाटा", "mahindra": "महिंद्रा",
    "honda": "होंडा", "toyota": "टोयोटा", "kia": "किआ", "skoda": "स्कोडा", "volkswagen": "फ़ॉक्सवैगन",
    "renault": "रेनॉ", "nissan": "निसान", "ford": "फ़ोर्ड", "mercedes": "मर्सिडीज़", "audi": "ऑडी",
    "jeep": "जीप", "volvo": "वॉल्वो", "citroen": "सिट्रोएन", "jaguar": "जैगुआर",
    # models
    "swift": "स्विफ़्ट", "dzire": "डिज़ायर", "baleno": "बलेनो", "brezza": "ब्रेज़ा", "ertiga": "अर्टिगा",
    "wagonr": "वैगन आर", "alto": "ऑल्टो", "celerio": "सेलेरियो", "ciaz": "सियाज़", "creta": "क्रेटा",
    "venue": "वेन्यू", "verna": "वरना", "aura": "ऑरा", "alcazar": "अल्काज़ार", "tucson": "टूसॉन",
    "nexon": "नेक्सॉन", "punch": "पंच", "harrier": "हैरियर", "safari": "सफ़ारी", "tiago": "टियागो",
    "tigor": "टिगोर", "altroz": "अल्ट्रोज़", "scorpio": "स्कॉर्पियो", "thar": "थार", "bolero": "बोलेरो",
    "city": "सिटी", "amaze": "अमेज़", "innova": "इनोवा", "fortuner": "फ़ॉर्च्यूनर", "glanza": "ग्लैंज़ा",
    "seltos": "सेल्टॉस", "sonet": "सोनेट", "carens": "कैरेन्स", "hector": "हेक्टर", "astor": "एस्टर",
    "kushaq": "कुशाक", "slavia": "स्लाविया", "virtus": "वर्टस", "taigun": "टाइगुन", "kwid": "क्विड",
    "magnite": "मैग्नाइट", "ecosport": "इकोस्पोर्ट", "grand": "ग्रैंड",
}
# 2026-12-09 QA (Galaxy Toyota sales / service / locations): the dealership words, Toyota models and Delhi outlet names
# of the fixed lines, still Latin inside a Devanagari reply ("Galaxy टोयोटा", "Narela", "test drive", "showroom").
# Never add a word that is also Roman Hindi here ("main" = मैं, "puri" = पूरी): LEXICON is looked up before WORDS.
LEXICON.update({
    # dealership / sales
    "showroom": "शोरूम", "showrooms": "शोरूम्स", "bodyshop": "बॉडीशॉप", "bodyshops": "बॉडीशॉप्स", "shop": "शॉप",
    "outlet": "आउटलेट", "outlets": "आउटलेट्स", "test": "टेस्ट", "drive": "ड्राइव", "driving": "ड्राइविंग",
    "sales": "सेल्स", "galaxy": "गैलेक्सी", "brochure": "ब्रोशर", "brochures": "ब्रोशर्स", "variant": "वेरिएंट",
    "quote": "कोट", "quotation": "कोटेशन", "mileage": "माइलेज", "registration": "रजिस्ट्रेशन", "registered": "रजिस्टर्ड",
    "depend": "डिपेंड", "maintenance": "मेंटेनेंस", "control": "कंट्रोल", "exact": "एग्ज़ैक्ट", "mobile": "मोबाइल",
    "phone": "फ़ोन", "company": "कंपनी", "companies": "कंपनियाँ", "budget": "बजट", "automatic": "ऑटोमैटिक",
    "manual": "मैनुअल", "listed": "लिस्टेड", "list": "लिस्ट", "seater": "सीटर", "seaters": "सीटर", "hybrid": "हाइब्रिड",
    "electric": "इलेक्ट्रिक", "start": "स्टार्ट", "renewal": "रिन्यूअल", "renew": "रिन्यू", "send": "सेंड",
    "note": "नोट", "noted": "नोटेड", "express": "एक्सप्रेस", "button": "बटन", "share": "शेयर", "option": "ऑप्शन",
    "options": "ऑप्शंस", "certified": "सर्टिफ़ाइड", "area": "एरिया", "climate": "क्लाइमेट", "desk": "डेस्क",
    "status": "स्टेटस", "periodic": "पीरियॉडिक", "page": "पेज", "feature": "फ़ीचर", "wireless": "वायरलेस",
    "gloss": "ग्लॉस", "plan": "प्लान", "plans": "प्लान्स", "seat": "सीट", "power": "पावर", "airbag": "एयरबैग",
    "family": "फ़ैमिली", "type": "टाइप", "colour": "कलर", "color": "कलर", "colours": "कलर्स", "trust": "ट्रस्ट",
    "loan": "लोन", "proof": "प्रूफ़", "roadside": "रोडसाइड", "assistance": "असिस्टेंस", "cover": "कवर",
    "minute": "मिनट", "minutes": "मिनट", "range": "रेंज", "detail": "डिटेल", "details": "डिटेल्स", "sunroof": "सनरूफ़",
    "ground": "ग्राउंड", "clearance": "क्लीयरेंस", "help": "हेल्प", "amount": "अमाउंट", "extended": "एक्सटेंडेड",
    "complaint": "कंप्लेंट", "arrange": "अरेंज", "beautification": "ब्यूटीफ़िकेशन", "link": "लिंक",
    "customer": "कस्टमर", "space": "स्पेस", "turbo": "टर्बो", "torque": "टॉर्क", "top": "टॉप", "used": "यूज़्ड",
    "cruise": "क्रूज़", "safety": "सेफ़्टी", "capacity": "कैपेसिटी", "copy": "कॉपी", "please": "प्लीज़",
    "screen": "स्क्रीन", "daily": "डेली", "insurer": "इंश्योरर", "insurers": "इंश्योरर्स", "availability": "अवेलेबिलिटी",
    "available": "अवेलेबल", "care": "केयर", "underbody": "अंडरबॉडी", "smiles": "स्माइल्स", "base": "बेस",
    "ventilated": "वेंटिलेटेड", "premium": "प्रीमियम", "system": "सिस्टम", "protection": "प्रोटेक्शन",
    "benefit": "बेनिफ़िट", "benefits": "बेनिफ़िट्स", "documents": "डॉक्यूमेंट्स", "document": "डॉक्यूमेंट",
    "rate": "रेट", "finance": "फ़ाइनेंस", "senior": "सीनियर", "manager": "मैनेजर", "waiting": "वेटिंग",
    "strong": "स्ट्रॉन्ग", "claimed": "क्लेम्ड", "scheduled": "शेड्यूल्ड", "schedule": "शेड्यूल", "general": "जनरल",
    "annual": "एनुअल", "camera": "कैमरा", "charger": "चार्जर", "charging": "चार्जिंग", "display": "डिस्प्ले",
    "contact": "कॉन्टैक्ट", "charges": "चार्जेज़", "charge": "चार्ज", "license": "लाइसेंस", "licence": "लाइसेंस",
    "exchange": "एक्सचेंज", "purchase": "परचेज़", "delivery": "डिलीवरी", "nearest": "नियरेस्ट", "period": "पीरियड",
    "accessories": "एक्सेसरीज़", "accessory": "एक्सेसरी", "cost": "कॉस्ट", "health": "हेल्थ", "data": "डेटा",
    "rupees": "रुपये", "rupee": "रुपया", "standard": "स्टैंडर्ड", "cabin": "केबिन", "aadhaar": "आधार", "aadhar": "आधार",
    "bank": "बैंक", "banks": "बैंक्स", "size": "साइज़", "current": "करंट", "timing": "टाइमिंग", "timings": "टाइमिंग्स",
    "email": "ईमेल", "accident": "एक्सीडेंट", "scheme": "स्कीम", "digit": "डिजिट", "dealer": "डीलर", "value": "वैल्यू",
    "highway": "हाईवे", "smart": "स्मार्ट", "infotainment": "इंफ़ोटेनमेंट", "chassis": "चेसिस",
    "ownership": "ओनरशिप", "support": "सपोर्ट", "tenure": "टेन्योर", "transfer": "ट्रांसफ़र", "bonus": "बोनस",
    "income": "इनकम", "salary": "सैलरी", "statement": "स्टेटमेंट", "corporate": "कॉर्पोरेट",
    "eligibility": "एलिजिबिलिटी", "package": "पैकेज", "packages": "पैकेजेज़", "process": "प्रोसेस",
    "intimate": "इंटिमेट", "intimation": "इंटिमेशन", "comment": "कमेंट", "comprehensive": "कॉम्प्रिहेंसिव",
    "complex": "कॉम्प्लेक्स", "touchscreen": "टचस्क्रीन", "alloy": "अलॉय", "factory": "फ़ैक्ट्री", "apply": "अप्लाई",
    "evaluation": "इवैल्यूएशन", "passport": "पासपोर्ट", "cancel": "कैंसल", "record": "रिकॉर्ड", "sorry": "सॉरी",
    "complimentary": "कॉम्प्लिमेंट्री", "compact": "कॉम्पैक्ट", "normal": "नॉर्मल", "hatchback": "हैचबैक",
    "luxury": "लग्ज़री", "version": "वर्ज़न", "stock": "स्टॉक", "visit": "विज़िट", "commercial": "कमर्शियल",
    "facility": "फ़ैसिलिटी", "appointment": "अपॉइंटमेंट", "network": "नेटवर्क", "interested": "इंटरेस्टेड",
    "coordinate": "कोऑर्डिनेट", "interest": "इंटरेस्ट", "assistant": "असिस्टेंट", "executive": "एग्ज़ीक्यूटिव",
    "department": "डिपार्टमेंट", "team": "टीम", "verify": "वेरिफ़ाई", "transparent": "ट्रांसपेरेंट",
    "calculate": "कैलकुलेट", "private": "प्राइवेट", "office": "ऑफ़िस", "suggest": "सजेस्ट", "message": "मैसेज",
    "video": "वीडियो", "spare": "स्पेयर", "km": "किलोमीटर", "kms": "किलोमीटर", "kilometre": "किलोमीटर",
    "kilometres": "किलोमीटर", "kg": "किलो", "litre": "लीटर", "percent": "परसेंट", "ex": "एक्स", "on": "ऑन",
    "road": "रोड", "rd": "रोड", "open": "ओपन", "slow": "स्लो", "ready": "रेडी", "sunday": "संडे",
    "online": "ऑनलाइन", "fire": "फ़ायर", "brigade": "ब्रिगेड", "safe": "सेफ़", "side": "साइड", "best": "बेस्ट",
    "deal": "डील", "offers": "ऑफ़र्स", "launch": "लॉन्च", "tax": "टैक्स",
    # address words (Delhi outlet addresses are read aloud)
    "industrial": "इंडस्ट्रियल", "estate": "एस्टेट", "district": "डिस्ट्रिक्ट", "plot": "प्लॉट", "block": "ब्लॉक",
    "pocket": "पॉकेट", "near": "नियर", "opposite": "ऑपोज़िट", "opp": "ऑपोज़िट", "metro": "मेट्रो", "station": "स्टेशन",
    "crossing": "क्रॉसिंग", "ring": "रिंग", "outer": "आउटर", "water": "वॉटर", "tank": "टैंक", "colony": "कॉलोनी",
    "park": "पार्क", "floor": "फ़्लोर", "box": "बॉक्स", "mall": "मॉल", "site": "साइट", "place": "प्लेस",
    "memorial": "मेमोरियल", "garden": "गार्डन", "vihar": "विहार", "enclave": "एन्क्लेव", "marg": "मार्ग", "bagh": "बाग़",
    "udyog": "उद्योग",
    # Galaxy Toyota outlets and nearby places (dealers.json)
    "narela": "नरेला", "azadpur": "आज़ादपुर", "lajpat": "लाजपत", "shalimar": "शालीमार", "chattarpur": "छतरपुर",
    "chhatarpur": "छतरपुर", "gokalpuri": "गोकलपुरी", "mundka": "मुंडका", "najafgarh": "नजफ़गढ़", "rajapuri": "राजापुरी",
    "mayapuri": "मायापुरी", "matiala": "मटियाला", "saboli": "सबोली", "masudabad": "मसूदाबाद", "nirmal": "निर्मल",
    "wazirabad": "वज़ीराबाद", "mehrauli": "महरौली", "karnal": "करनाल", "rajasthan": "राजस्थान", "safiabad": "सफ़ियाबाद",
    "shivaji": "शिवाजी", "gautam": "गौतम", "indra": "इंद्रा", "khasra": "खसरा", "agarwal": "अग्रवाल",
    "mutiny": "म्यूटिनी", "rajouri": "राजौरी", "punjabi": "पंजाबी", "karol": "करोल", "janakpuri": "जनकपुरी",
    "pitampura": "पीतमपुरा", "rohini": "रोहिणी", "tilak": "तिलक", "kirti": "कीर्ति",
    # Toyota models
    "taisor": "टेज़र", "rumion": "रूमियन", "hyryder": "हाइराइडर", "crysta": "क्रिस्टा", "hycross": "हाइक्रॉस",
    "legender": "लेजेंडर", "hilux": "हाइलक्स", "camry": "कैमरी", "vellfire": "वेलफ़ायर", "ebella": "एबेला",
    "urban": "अर्बन", "cruiser": "क्रूज़र", "land": "लैंड", "corolla": "कोरोला", "altis": "ऑल्टिस",
    # more words of the fixed lines (2026-12-09 re-scan)
    "thousand": "हज़ार", "up": "अप", "request": "रिक्वेस्ट", "back": "बैक", "tie": "टाई", "down": "डाउन",
    "time": "टाइम", "validity": "वैलिडिटी", "zero": "ज़ीरो", "dep": "डेप", "add": "ऐड", "ons": "ऑन्स", "paid": "पेड",
    "self": "सेल्फ़", "employed": "एम्प्लॉयड", "pre": "प्री", "date": "डेट", "extend": "एक्सटेंड",
    "specific": "स्पेसिफ़िक", "slip": "स्लिप", "business": "बिज़नेस", "white": "व्हाइट", "silver": "सिल्वर",
    "black": "ब्लैक", "grey": "ग्रे", "gray": "ग्रे", "red": "रेड", "blue": "ब्लू", "pearl": "पर्ल",
    "metallic": "मेटैलिक", "platinum": "प्लैटिनम", "bronze": "ब्रॉन्ज़", "connect": "कनेक्ट",
    "india": "इंडिया", "valid": "वैलिड", "transferable": "ट्रांसफ़रेबल", "convenient": "कन्वीनिएंट",
    "generally": "जनरली", "term": "टर्म", "handle": "हैंडल", "figure": "फ़िगर", "info": "इन्फ़ो",
    "starting": "स्टार्टिंग", "spec": "स्पेक", "smooth": "स्मूद", "non": "नॉन", "state": "स्टेट", "roughly": "रफ़ली",
    "checking": "चेकिंग", "inform": "इन्फ़ॉर्म", "matching": "मैचिंग", "actual": "एक्चुअल",
    "score": "स्कोर", "grade": "ग्रेड", "choice": "चॉइस", "motor": "मोटर", "wise": "वाइज़", "first": "फ़र्स्ट",
    "closest": "क्लोज़ेस्ट", "day": "डे", "days": "डेज़", "all": "ऑल", "gas": "गैस", "catalogue": "कैटलॉग",
    "update": "अपडेट", "protect": "प्रोटेक्ट", "timeline": "टाइमलाइन", "compare": "कंपेयर", "fitted": "फ़िटेड",
    "series": "सीरीज़", "download": "डाउनलोड", "refund": "रिफ़ंड", "full": "फ़ुल", "sedan": "सेडान",
    "speed": "स्पीड", "cheapest": "चीपेस्ट", "authorized": "ऑथराइज़्ड", "authorised": "ऑथराइज़्ड", "anti": "एंटी",
    "rust": "रस्ट", "treatment": "ट्रीटमेंट", "flexible": "फ़्लेक्सिबल", "financing": "फ़ाइनेंसिंग",
    "return": "रिटर्न", "hygiene": "हाइजीन", "map": "मैप", "direct": "डायरेक्ट", "case": "केस", "police": "पुलिस",
    "final": "फ़ाइनल", "spa": "स्पा", "running": "रनिंग", "lounge": "लाउंज", "wait": "वेट", "currently": "करंटली",
    "glass": "ग्लास", "sound": "साउंड", "rotation": "रोटेशन", "salaried": "सैलरीड", "haryana": "हरियाणा",
    "weekly": "वीकली", "popular": "पॉपुलर", "dual": "ड्यूअल", "tone": "टोन", "inspect": "इंस्पेक्ट",
    "card": "कार्ड", "deductible": "डिडक्टिबल", "assessment": "असेसमेंट", "same": "सेम", "mostly": "मोस्टली",
    "nature": "नेचर", "labour": "लेबर", "hazard": "हैज़र्ड", "barrier": "बैरियर", "truck": "ट्रक", "fleet": "फ़्लीट",
    "google": "गूगल", "urgent": "अर्जेंट", "escalate": "एस्केलेट", "forward": "फ़ॉरवर्ड", "accidental": "एक्सीडेंटल",
    "privacy": "प्राइवेसी", "coverage": "कवरेज", "year": "ईयर", "duration": "ड्यूरेशन", "directly": "डायरेक्टली",
    "doorstep": "डोरस्टेप", "efficiency": "एफ़िशिएंसी", "eligible": "एलिजिबल", "saturday": "सैटरडे",
    "better": "बेटर", "long": "लॉन्ग", "transmission": "ट्रांसमिशन", "roof": "रूफ़", "plz": "प्लीज़",
    "saket": "साकेत", "gujarat": "गुजरात", "easy": "ईज़ी", "technology": "टेक्नोलॉजी", "live": "लाइव",
    "great": "ग्रेट", "step": "स्टेप", "remote": "रिमोट", "mild": "माइल्ड", "fully": "फ़ुली",
    "temporary": "टेम्पररी", "condition": "कंडीशन", "conditioning": "कंडीशनिंग", "advanced": "एडवांस्ड",
    "upper": "अपर", "affordable": "अफ़ोर्डेबल", "prefer": "प्रेफ़र", "new": "न्यू", "no": "नो",
})
# lower-case acronyms in fixed lines ("petrol, cng mein"): spelt like the capitals
ACRONYM_LOWER = frozenset("cng lpg suv muv mpv emi rto ncb idv rsa upi kyc pdf itr csd noc puc rc gst amt cvt tsg".split())
# Capitals that are real acronyms even when 4+ letters long; any other all-caps word of 4+ letters is read as a word
# (a capitalised address "GALI NO-1 ... NEAR WATER TANK" came out "जी ए एल आई ... एन ई ए आर").
ACRONYMS_LONG = frozenset("ICICI HDFC DSIDC NCAP ADAS CIBIL IRDA IRDAI SIAM ARAI MSIL TKM TKML NEFT RTGS IMPS GSTIN".split())

# Acronyms are spelt out letter by letter in Devanagari: Latin "OEM" came out "OM", "ACR" "SCR", "AB" "अब".
# Digits are spelt out only inside registration plates (prices, times and phone numbers stay digits).
LETTERS: dict[str, str] = {
    "A": "ए", "B": "बी", "C": "सी", "D": "डी", "E": "ई", "F": "एफ़", "G": "जी", "H": "एच", "I": "आई", "J": "जे",
    "K": "के", "L": "एल", "M": "एम", "N": "एन", "O": "ओ", "P": "पी", "Q": "क्यू", "R": "आर", "S": "एस", "T": "टी",
    "U": "यू", "V": "वी", "W": "डब्ल्यू", "X": "एक्स", "Y": "वाई", "Z": "ज़ेड",
}
DIGITS: dict[str, str] = {
    "0": "ज़ीरो", "1": "वन", "2": "टू", "3": "थ्री", "4": "फ़ोर", "5": "फ़ाइव", "6": "सिक्स", "7": "सेवन", "8": "एट",
    "9": "नाइन",
}
# All-caps words that are read as words, not letters (and short English words that may appear in capitals).
ACRONYM_WORDS: dict[str, str] = {
    "OK": "ओके", "PAN": "पैन", "ACKO": "एको", "PADS": "पैड्स", "NO": "नो", "SO": "सो", "TO": "टू", "THE": "द",
    "AND": "एंड", "FOR": "फ़ॉर", "KM": "किलोमीटर", "KMS": "किलोमीटर",
}
# an all-caps word whose Roman-Hindi reading is wrong in an address ("MAIN ROAD" is not "मैं रोड")
_CAPS_WORDS: dict[str, str] = {"main": "मेन", "no": "नंबर"}
_HAS_VOWEL = re.compile(r"[AEIOUY]")
# Model names with digits, said the way Delhi says them.
_MODELS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\bi-?10\b", re.I), "आई टेन"),
    (re.compile(r"\bi-?20\b", re.I), "आई ट्वेंटी"),
    (re.compile(r"\bXUV\s?-?300\b", re.I), "एक्स यू वी थ्री हंड्रेड"),
    (re.compile(r"\bXUV\s?-?3XO\b", re.I), "एक्स यू वी थ्री एक्स ओ"),
    (re.compile(r"\bXUV\s?-?400\b", re.I), "एक्स यू वी फ़ोर हंड्रेड"),
    (re.compile(r"\bXUV\s?-?500\b", re.I), "एक्स यू वी फ़ाइव हंड्रेड"),
    (re.compile(r"\bXUV\s?-?700\b", re.I), "एक्स यू वी सेवन हंड्रेड"),
]
# Indian registration plates: DL 3C AB 1234, HR26DK8337, UP-16-BT-0001. State code must be a real one.
_STATES = ("AN AP AR AS BR CG CH DD DL DN GA GJ HP HR JH JK KA KL LA LD MH ML MN MP MZ NL OD OR PB PY RJ SK TN TR "
           "TS UK UP WB")
_PLATE = re.compile(r"\b(" + "|".join(_STATES.split()) + r")[ -]?(\d{1,2})[ -]?([A-Z]{0,3})[ -]?([A-Z]{0,3})[ -]?(\d{4})\b",
                    re.I)
_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
_SPACED_PHONE = re.compile(r"(?<!\d)(?<!\d )(\d(?: \d){4}) (\d(?: \d){4})(?! ?\d)")
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_VOWEL_END = re.compile(r"[ा-ौॢॣअ-औ]$")


def group_phone_digits(text: str) -> str:
    """A read-back mobile number "9 8 7 6 5 4 3 2 1 0" -> "9 8 7 6 5, 4 3 2 1 0" for the voice."""
    return _SPACED_PHONE.sub(lambda m: m.group(1) + ", " + m.group(2), text or "")


def _spell(chars: str) -> str:
    return " ".join(LETTERS.get(c.upper()) or DIGITS.get(c, c) for c in chars if not c.isspace())


def _plate(m: re.Match) -> str:
    state, rto, s1, s2, num = m.groups()
    # DL 3C AB 1234: "3C" is the district code, "AB" the series; HR 26 DK 8337: "DK" is the series
    groups = [state, rto + s1, s2, num] if s2 else [state, rto, s1, num]
    return ", ".join(_spell(g) for g in groups if g)


def _plural(base: str) -> str | None:
    deva = LEXICON.get(base)
    if deva is None:
        return None
    return deva + ("ज़" if _VOWEL_END.search(deva) else "्स")


def _english_word(w: str) -> str | None:
    """Devanagari for a known English word (case-insensitive), its plural or possessive; None if unknown."""
    low = w.lower()
    if low in LEXICON:
        return LEXICON[low]
    if low.endswith("'s"):                       # car's -> कार्स (said like the plural)
        return _plural(low[:-2])
    if low.endswith("s") and len(low) > 3:       # parts, tyres, brakes, workshops...
        return _plural(low[:-1])
    return None


# --- phrases first (2026-12-09 QA): times, "to" between numbers, place names, address numbers -------------------
# "Timing 09:30 am to 07:30 pm" came out "Timing 09:30 am तो 07:30 pm" (Hinglish "to" = "so"); now it is
# "सुबह 9:30 से शाम 7:30 तक", the way a Delhi advisor says it.
_AMPM = r"([ap])(?:\.\s?m\b\.?|\s?m\b)"     # am, pm, a.m. ("pm." ending a sentence keeps its full stop)
_T = r"(\d{1,2})(?:[:.](\d{2}))?"
_TIME_RANGE = re.compile(r"(?<![\d:.])" + _T + r"\s*(?:" + _AMPM + r")?\s*(?:to|till|until|se|-|–|—)\s*" + _T + r"\s*"
                         + _AMPM + r"(\s+tak\b)?", re.I)
_TIME_ONE = re.compile(r"(?<![\d:.])" + _T + r"\s*" + _AMPM, re.I)
_UP_TO = re.compile(r"\bup\s*-?\s*to\s+(₹\s?[\d.,]+(?:\s*(?:lakh|crore|hazaa?r|rupe\w*))?|[\d.,]+\s*(?:%|percent\b|lakh\b|"
                    r"crore\b|km\b|kms\b|years?\b|saal\b|din\b|days?\b|rupe\w*|hazaa?r\b)?)", re.I)
_NUM_TO_NUM = re.compile(r"(\d)\s+to\s+(?=\d)", re.I)
_NEW_DELHI = re.compile(r"\bnew\s+delhi\b", re.I)
_ADDR_NO = re.compile(r"\b(plot|gali|kh|khasra|shop|house|flat|gate|unit|room|h)\s+no\b\.?\s*[-–]?\s*(?=\d)", re.I)
_ROMAN_NUM = re.compile(r"\b((?i:phase|plot|sector|block|pocket|stage|part|okhla))\s*[-–]?\s*(III|II|IV|I)(?![A-Za-z])")
_ROMAN_VALUE = {"I": "1", "II": "2", "III": "3", "IV": "4"}


def _period(h: int, ampm: str) -> str:
    if ampm.lower() == "a":
        return "रात" if h == 12 or h < 4 else "सुबह"
    if h == 12 or h < 4:
        return "दोपहर"
    return "शाम" if h <= 7 else "रात"


def _clock(h: str, m: str | None) -> str:
    return str(int(h)) + (f":{m}" if m and m != "00" else "")


def _time_range(mt: re.Match) -> str:
    h1, m1, ap1, h2, m2, ap2, _tak = mt.groups()
    if not ap1:     # "9 to 5 pm": the start is the morning when it is a later hour than the end
        ap1 = "a" if ap2.lower() == "p" and int(h1) > int(h2) and int(h1) != 12 else ap2
    p1, p2 = _period(int(h1), ap1), _period(int(h2), ap2)
    start = f"{p1} {_clock(h1, m1)}"
    end = _clock(h2, m2) if p1 == p2 else f"{p2} {_clock(h2, m2)}"
    return f"{start} से {end} तक"


def _time_one(mt: re.Match) -> str:
    h, m, ap = mt.groups()
    return f"{_period(int(h), ap)} {_clock(h, m)}"


def _phrases(text: str) -> str:
    text = _TIME_RANGE.sub(_time_range, text)
    text = _TIME_ONE.sub(_time_one, text)
    text = _UP_TO.sub(lambda mt: mt.group(1).rstrip() + " तक", text)
    text = _NUM_TO_NUM.sub(r"\1 से ", text)
    text = _NEW_DELHI.sub("नई दिल्ली", text)
    text = _ADDR_NO.sub(lambda mt: mt.group(1) + " नंबर ", text)
    return _ROMAN_NUM.sub(lambda mt: mt.group(1) + " " + _ROMAN_VALUE[mt.group(2)], text)


def to_devanagari(text: str) -> str:
    """Hindi words and the known English workshop words -> Devanagari; acronyms and registration plates are
    spelt out. Anything else (unknown English words, prices, phone numbers) is returned untouched; clock times
    are said the Hindi way ("सुबह 9:30 से शाम 7:30 तक")."""
    if not text or _DEVANAGARI.search(text):
        return text  # already Hindi script (customer typed Hindi): leave it

    text = _PLATE.sub(_plate, text)
    text = _phrases(text)
    # a read-back mobile number "9 8 7 6 5 4 3 2 1 0" in one breath -> "9 8 7 6 5, 4 3 2 1 0": the 5 + 5 grouping a
    # Delhi advisor uses on the phone (voice only; the caption keeps the server's text)
    text = group_phone_digits(text)
    for pat, spoken in _MODELS:
        text = pat.sub(spoken, text)

    def repl(m: re.Match) -> str:
        w = m.group(0)
        if w.isupper() and len(w) >= 2 and "'" not in w:
            if w in ACRONYM_WORDS:
                return ACRONYM_WORDS[w]
            low = w.lower()
            if len(w) >= 3 and low in LEXICON:   # CAR, AUTO, FREE written in capitals
                return LEXICON[low]
            if len(w) >= 4 and w not in ACRONYMS_LONG and _HAS_VOWEL.search(w):
                # GALI, NEAR, WATER, TANK in a capitalised address: a word, not letters (2026-12-09 location QA)
                eng = _CAPS_WORDS.get(low) or _english_word(w) or WORDS.get(low)
                return eng or w.capitalize()
            if len(w) <= 5:                      # AC, ACR, OEM, GST, NCR, ICICI: letters as letters
                return _spell(w)                 # spaced: joined "एसी" was heard as "ऐसी", "एनसीआर" as "एंसियार"
            return _english_word(w) or w        # long capitals (INSURANCE) are words, not letters
        if len(w) == 1 and w.isupper() and w != "I":   # "A – Block", "T-Gloss", variants "E, S, G, V"
            return LETTERS[w]
        if w == "Hi":                            # the greeting "Hi ji" (Swara said "ही जी"); Hindi "hi" is lower-case
            return "हाय"
        if w.lower() in ACRONYM_LOWER:           # "petrol, cng mein": spelt like the capitals
            return _spell(w)
        eng = _english_word(w)
        if eng is not None:
            return eng
        low = w.lower()
        if "'" in low:
            base, _, rest = low.partition("'")
            return WORDS[base] + w[len(base):] if base in WORDS else w
        return WORDS.get(low, w)

    return _WORD.sub(repl, text)


def hindi_ratio(text: str) -> float:
    """Share of alphabetic words that the dictionary knows: a rough 'how Hinglish is this sentence'."""
    words = _WORD.findall(text)
    if not words:
        return 0.0
    return sum(1 for w in words if w.lower() in WORDS) / len(words)
