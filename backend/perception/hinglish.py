"""
Hinglish (Roman Hindi) -> Devanagari transliteration for TTS.

Why: Kokoro's Hindi voice (hf_beta) is trained on Devanagari script.
Feeding it Roman Hinglish makes it guess Latin letters with Hindi
phonetics — slow, uneven durations and broken pronunciation,
especially for English loanwords. Converting the *spoken* text to
Devanagari (display text stays Roman Hinglish) fixes this.

Method: a dictionary for common words (pronouns, verbs, greetings,
everyday English loanwords) plus a rule-based phonetic fallback for
unknown words, so unseen vocabulary still gets a reasonable
Hindi-accented pronunciation instead of letter-by-letter mush.
"""

from __future__ import annotations

import re

# ── Dictionary: Roman word -> Devanagari ─────────────────────────────────────
# Spellings variants users/models commonly produce are all covered.

_WORDS: dict[str, str] = {
    # greetings / politeness
    "namaste": "नमस्ते", "namaskar": "नमस्कार", "hello": "हैलो", "hi": "हाय",
    "hii": "हाय", "hey": "हे", "bye": "बाय", "goodbye": "गुडबाय",
    "please": "प्लीज़", "plz": "प्लीज़", "sorry": "सॉरी", "sori": "सॉरी",
    "thanks": "थैंक्स", "thank": "थैंक", "you": "यू", "welcome": "वेलकम",
    "dhanyavaad": "धन्यवाद", "dhanyavad": "धन्यवाद", "shukriya": "शुक्रिया",
    "theek": "ठीक", "thik": "ठीक", "ok": "ओके", "okay": "ओके",
    "ha": "हाँ", "haa": "हाँ", "haan": "हाँ", "hmm": "हम्म",
    "achha": "अच्छा", "acha": "अच्छा", "accha": "अच्छा", "bahut": "बहुत",
    "bohot": "बहुत", "bahot": "बहुत", "bahuthe": "बहुत", "badiya": "बढ़िया",
    "badia": "बढ़िया", "kya": "क्या", "kia": "क्या", "kyun": "क्यों", "kyu": "क्यों",
    "kyunki": "क्योंकि", "kyonki": "क्योंकि", "kaise": "कैसे", "kese": "कैसे",
    "kaisi": "कैसी", "kaisa": "कैसा", "kab": "कब", "kahan": "कहां", "kaha": "कहां",
    "kidhar": "किधर", "kaun": "कौन", "kon": "कौन", "kitna": "कितना", "kitne": "कितने",
    "kitni": "कितनी", "kitneka": "कितने का", "kaisahe": "कैसा है",
    # pronouns / postpositions
    "main": "मैं", "mein": "में", "mai": "मैं", "mujhe": "मुझे", "mera": "मेरा",
    "meri": "मेरी", "mere": "मेरे", "mujhko": "मुझको", "tum": "तुम", "tumhe": "तुम्हें",
    "tumhara": "तुम्हारा", "tumhari": "तुम्हारी", "aap": "आप", "aapko": "आपको",
    "aapka": "आपका", "aapki": "आपकी", "woh": "वह", "wo": "वह", "voh": "वह",
    "yeh": "यह", "ye": "यह", "is": "इस", "us": "उस", "in": "इन", "un": "उन",
    "isey": "इसे", "ise": "इसे", "usey": "उसे", "use": "उसे", "unhe": "उन्हें",
    "unhein": "उन्हें", "hum": "हम", "humein": "हमें", "hamara": "हमारा",
    "hamari": "हमारी", "sab": "सब", "sabhi": "सभी", "koi": "कोई", "koi": "कोई",
    "kuch": "कुछ", "kuchh": "कुछ", "sabse": "सबसे", "iska": "इसका", "iski": "इसकी",
    "uska": "उसका", "uski": "उसकी", "iskaa": "इसका", "yehlo": "यह लो",
    "ka": "का", "ki": "की", "ke": "के", "ko": "को", "se": "से", "ne": "ने",
    "par": "पर", "pe": "पे", "tak": "तक", "liye": "लिए", "bina": "बिना",
    "baad": "बाद", "pehle": "पहले", "pahle": "पहले", "ab": "अब", "abhi": "अभी",
    "phir": "फिर", "fir": "फिर", "kabhi": "कभी", "hamesha": "हमेशा", "hamesa": "हमेशा",
    "aaj": "आज", "kal": "कल", "parso": "परसों", "din": "दिन", "raat": "रात",
    "subah": "सुबह", "shaam": "शाम", "samay": "समय", "waqt": "वक़्त",
    "ghanta": "घंटा", "minute": "मिनट", "second": "सेकंड",
    # hai-family / common verbs
    "hai": "है", "hain": "हैं", "hoon": "हूँ", "hun": "हूँ", "ho": "हो", "hoga": "होगा",
    "hogi": "होगी", "honge": "होंगे", "tha": "था", "thi": "थी", "the": "थे",
    "nahi": "नहीं", "nahin": "नहीं", "nahee": "नहीं", "mat": "मत", "kabhi": "कभी",
    "karo": "करो", "kar": "कर", "karke": "करके", "karke": "करके", "kije": "कीजिए",
    "kijiye": "कीजिए", "karna": "करना", "karke": "करके", "hua": "हुआ", "hui": "हुई",
    "hue": "हुए", "gaya": "गया", "gayi": "गई", "gaye": "गए", "aaya": "आया", "aayi": "आई",
    "aaye": "आए", "jao": "जाओ", "ja": "जा", "raha": "रहा", "rahi": "रही", "rahe": "रहे",
    "raha hai": "रहा है", "chahiye": "चाहिए", "chahta": "चाहता", "chahti": "चाहती",
    "chaho": "चाहो", "batao": "बताओ", "bata": "बता", "bataen": "बताइए", "bataye": "बताइए",
    "bataiye": "बताइए", "bolo": "बोलो", "bol": "बोल", "boliye": "बोलिए", "kaho": "कहो",
    "kaha": "कहा", "kaha hai": "कहा है", "sunao": "सुनाओ", "suno": "सुनो", "samjho": "समझो",
    "samajh": "समझ", "samajh gaya": "समझ गया", "samajh gayi": "समझ गई",
    "dekho": "देखो", "dekha": "देखा", "dikhao": "दिखाओ", "likho": "लिखो", "likha": "लिखा",
    "padho": "पढ़ो", "padha": "पढ़ा", "bhejo": "भेजो", "bheja": "भेजा",
    "kholo": "खोलो", "band karo": "बंद करो", "chala": "चला", "chali": "चली",
    "chalao": "चलाओ", "ruko": "रुको", "ruk": "रुक", "aao": "आओ", "aa": "आ",
    "lao": "लाओ", "le": "ले", "lo": "लो", "de": "दे", "do": "दो", "dijiye": "दीजिए",
    "lena": "लेना", "dena": "देना", "hona": "होना", "hone": "होने",
    "socho": "सोचो", "socha": "सोचा", "jaante": "जानते", "janta": "जानता",
    "maine": "मैंने", "naam": "नाम", "saade": "साढ़े", "sade": "साढ़े",
    "baje": "बजे", "bajey": "बजे", "lagta": "लगता", "lagti": "लगती",
    "lagte": "लगते", "kaam": "काम", "baat": "बात", "baatein": "बातें",
    "karta": "करता", "karti": "करती", "karte": "करते", "hota": "होता",
    "hoti": "होती", "cheez": "चीज़", "cheezein": "चीज़ें", "matlab": "मतलब",
    "janti": "जानती", "jaano": "जानो", "jaanta": "जानता", "pahchan": "पहचान",
    "bhool": "भूल", "bhoolo": "भूलो", "bhool gaye": "भूल गए",
    "yaad": "याद", "dhyaan": "ध्यान", "dhyan": "ध्यान", "zaroor": "ज़रूर", "jarur": "ज़रूर",
    "sakta": "सकता", "sakti": "सकती", "sakte": "सकते", "sakto": "सकतो",
    "achhe": "अच्छे", "achhi": "अच्छी", "much": "मच", "such": "सच", "touch": "टच",
    "number": "नंबर", "numbers": "नंबर", "on": "ऑन", "off": "ऑफ़", "hazar": "हज़ार",
    "bilkul": "बिल्कुल", "zaroori": "ज़रूरी", "mushkil": "मुश्किल", "aasan": "आसान",
    "chhota": "छोटा", "chota": "छोटा", "bada": "बड़ा", "badi": "बड़ी", "naya": "नया",
    "nayi": "नई", "purana": "पुराना", "purani": "पुरानी", "accha": "अच्छा",
    "bura": "बुरा", "buri": "बुरी", "sahi": "सही", "galat": "ग़लत", "galt": "ग़लत",
    "garam": "गरम", "thanda": "ठंडा", "thandi": "ठंडी", "tez": "तेज़",
    "pehle": "पहले", "baadmein": "बाद में", "baadme": "बाद में", "andar": "अंदर",
    "bahar": "बाहर", "upar": "ऊपर", "neeche": "नीचे", "saamne": "सामने", "peeche": "पीछे",
    "idhar": "इधर", "udhar": "उधर", "yahaan": "यहाँ", "yahan": "यहाँ", "wahaan": "वहाँ",
    "wahan": "वहाँ", "ghar": "घर", "paas": "पास", "door": "दूर", "waala": "वाला",
    "waali": "वाली", "waale": "वाले", "jaisa": "जैसा", "jaisi": "जैसी", "aisa": "ऐसा",
    "aisi": "ऐसी", "itna": "इतना", "itne": "इतने", "utna": "उतना", "jitna": "जितना",
    "lekin": "लेकिन", "magar": "मगर", "parantu": "परंतु", "isliye": "इसलिए", "isiliye": "इसीलिए",
    "kyunki": "क्योंकि", "kyonki": "क्योंकि", "aur": "और", "ya": "या", "bhi": "भी",
    "toh": "तो", "to": "तो", "hi": "ही", "sirf": "सिर्फ़", "sirf": "सिर्फ़",
    "bas": "बस", "bahut": "बहुत", "zyada": "ज़्यादा", "jyada": "ज़्यादा", "kam": "कम",
    "thoda": "थोड़ा", "thora": "थोड़ा", "bahot": "बहुत", "bohot": "बहुत",
    "aajkal": "आजकल", "wagera": "वगैरह", "wagarah": "वगैरह", "etc": "आदि",
    # names / assistant vocab
    "sumeet": "सुमीत", "sumit": "सुमीत", "donna": "डॉना",
    "assistant": "असिस्टेंट", "personal": "पर्सनल", "personal": "पर्सनल",
    "sir": "सर", "madam": "मैडम", "maam": "मैम", "bhai": "भाई", "didi": "दीदी",
    "dost": "दोस्त", "yaar": "यार", "beta": "बेटा", "beta": "बेटा",
    # english loanwords (very common in assistant replies)
    "computer": "कंप्यूटर", "phone": "फ़ोन", "mobile": "मोबाइल", "internet": "इंटरनेट",
    "email": "ईमेल", "file": "फ़ाइल", "files": "फ़ाइलें", "photo": "फ़ोटो",
    "photos": "फ़ोटो", "video": "वीडियो", "music": "म्यूज़िक", "office": "ऑफ़िस",
    "meeting": "मीटिंग", "call": "कॉल", "kaal": "कॉल", "message": "मैसेज", "remind": "रिमाइंड", "reminder": "रिमाइंडर",
    "messages": "मैसेज़", "notification": "नोटिफ़िकेशन", "update": "अपडेट",
    "system": "सिस्टम", "setting": "सेटिंग", "settings": "सेटिंग्स",
    "password": "पासवर्ड", "account": "अकाउंट", "login": "लॉगिन",
    "google": "गूगल", "youtube": "यूट्यूब", "whatsapp": "व्हाट्सएप",
    "bollywood": "बॉलीवुड", "cricket": "क्रिकेट", "football": "फ़ुटबॉल",
    "water": "वाटर", "coffee": "कॉफ़ी", "chai": "चाय", "tea": "टी",
    "lunch": "लंच", "dinner": "डिनर", "breakfast": "ब्रेकफ़ास्ट",
    "car": "कार", "bike": "बाइक", "house": "हाउस", "home": "होम",
    "room": "रूम", "kitchen": "किचन", "food": "फ़ूड", "khana": "खाना",
    "paisa": "पैसा", "money": "मनी", "price": "प्राइस", "cost": "कॉस्ट",
    "time": "टाइम", "date": "डेट", "day": "डे", "today": "टुडे",
    "tomorrow": "टुमॉरो", "yesterday": "यस्टरडे", "tonight": "टुनाइट",
    "morning": "मॉर्निंग", "evening": "ईवनिंग", "night": "नाइट",
    "school": "स्कूल", "college": "कॉलेज", "student": "स्टूडेंट",
    "teacher": "टीचर", "doctor": "डॉक्टर", "hospital": "हॉस्पिटल",
    "job": "जॉब", "work": "वर्क", "business": "बिज़नेस", "market": "मार्केट",
    "shop": "शॉप", "shopping": "शॉपिंग", "travel": "ट्रैवल", "trip": "ट्रिप",
    "ticket": "टिकट", "train": "ट्रेन", "flight": "फ़्लाइट", "bus": "बस",
    "help": "हेल्प", "question": "क्वेश्चन", "answer": "आंसर", "problem": "प्रॉब्लम",
    "company": "कंपनी", "project": "प्रोजेक्ट", "report": "रिपोर्ट",
    "list": "लिस्ट", "detail": "डिटेल", "details": "डिटेल्स", "information": "इन्फॉर्मेशन",
    "right": "राइट", "left": "लेफ़्ट", "next": "नेक्स्ट", "last": "लास्ट",
    "first": "फ़र्स्ट", "second": "सेकंड", "new": "न्यू", "open": "ओपन",
    "close": "क्लोज़", "start": "स्टार्ट", "stop": "स्टॉप", "wait": "वेट", "wait karo": "वेट करो",
    "ready": "रेडी", "sure": "शोर", "surely": "शोरली", "definitely": "डेफ़िनिटली",
    "maybe": "मेबी", "almost": "ऑलमोस्ट", "really": "रियली", "exactly": "एग्ज़ैक्टली",
    "actually": "एक्चुअली", "basically": "बेसिकली", "finally": "फ़ाइनली",
    "congratulations": "कॉन्ग्रेचुलेशंस", "happy": "हैप्पी", "birthday": "बर्थडे",
    "sunday": "संडे", "monday": "मंडे", "tuesday": "ट्यूज़डे", "wednesday": "वेडनेसडे",
    "thursday": "थर्सडे", "friday": "फ़्राइडे", "saturday": "सैटरडे",
    "january": "जनवरी", "february": "फ़रवरी", "march": "मार्च", "april": "अप्रैल",
    "may": "मई", "june": "जून", "july": "जुलाई", "august": "अगस्त",
    "september": "सितंबर", "october": "अक्टूबर", "november": "नवंबर", "december": "दिसंबर",
    "good": "गुड", "bad": "बैड", "great": "ग्रेट", "best": "बेस्ट", "fine": "फ़ाइन",
    "nice": "नाइस", "amazing": "अमेज़िंग", "awesome": "ऑसम", "perfect": "परफ़ेक्ट",
    "important": "इंपॉर्टेंट", "urgent": "अर्जेंट", "free": "फ़्री", "busy": "बिज़ी",
    "tired": "टायर्ड", "bored": "बोर्ड", "hungry": "हंग्री", "thirsty": "थर्स्टी",
    # numbers as words
    "zero": "ज़ीरो", "one": "वन", "two": "टू", "three": "थ्री", "four": "फ़ोर", "five": "फ़ाइव",
    "six": "सिक्स", "seven": "सेवन", "eight": "एट", "nine": "नाइन", "ten": "टेन",
    "hundred": "हंड्रेड", "thousand": "थाउज़ेंड", "lakh": "लाख", "crore": "करोड़",
    "ek": "एक", "do": "दो", "teen": "तीन", "chaar": "चार", "paanch": "पाँच",
    "chhah": "छह", "saat": "सात", "aath": "आठ", "nau": "नौ", "das": "दस",
    "gyarah": "ग्यारह", "baarah": "बारह", "terah": "तेरह", "chaudah": "चौदह",
    "pandrah": "पंद्रह", "solah": "सोलह", "satrah": "सत्रह", "atharah": "अठारह",
    "unnis": "उन्नीस", "bees": "बीस", "ikkees": "इक्कीस", "baais": "बाईस",
    "teis": "तेईस", "chaubees": "चौबीस", "pachees": "पच्चीस", "chhabbees": "छब्बीस",
    "ikattis": "इकतीस", "battees": "बत्तीस", "tainttees": "तैंतीस", "chauttees": "चौंतीस",
    "tees": "तीस", "chaalees": "चालीस", "pachaas": "पचास", "saath": "साठ",
    "sattar": "सत्तर", "assi": "अस्सी", "nabbe": "नब्बे",
}

# Multi-word phrases first (checked before single-word tokenization).
_PHRASES: dict[str, str] = {
    "thank you": "थैंक यू", "good morning": "गुड मॉर्निंग", "good night": "गुड नाइट",
    "good evening": "गुड ईवनिंग", "good afternoon": "गुड आफ़्टरनून",
    "how are you": "हाउ आर यू", "kaisi ho": "कैसी हो", "kaise ho": "कैसे हो",
    "band karo": "बंद करो", "wait karo": "वेट करो", "samajh gaya": "समझ गया",
    "samajh gayi": "समझ गई", "bhool gaye": "भूल गए", "raha hai": "रहा है",
    "kaha hai": "कहा है", "ho gaya": "हो गया", "ho gayi": "हो गई",
    "kaisa hai": "कैसा है", "kaisahe": "कैसा है", "nahi hai": "नहीं है",
    "nahin hai": "नहीं है", "der ho": "देर हो",
}

# ── Phonetic fallback ────────────────────────────────────────────────────────
# Note on single "a": in Hinglish spelling it is almost always the short
# inherent schwa carried by the consonant itself (सुंदर not सुंदार,
# रंग not रांग), so its dependent sign is empty. Long "aa" stays आ/ा.

_VOWELS: list[tuple[str, str, str]] = [  # (roman, independent, dependent sign)
    ("aa", "आ", "ा"), ("ee", "ई", "ी"), ("ii", "ई", "ी"),
    ("oo", "ऊ", "ू"), ("uu", "ऊ", "ू"), ("ai", "ऐ", "ै"), ("au", "औ", "ौ"),
    ("a", "अ", ""), ("i", "इ", "ि"), ("e", "ए", "े"), ("o", "ओ", "ो"), ("u", "उ", "ु"),
]

_CONSONANTS: list[tuple[str, str]] = [  # longest first
    ("chh", "छ"), ("kh", "ख"), ("gh", "घ"), ("jh", "झ"), ("th", "थ"),
    ("dh", "ध"), ("ph", "फ़"), ("bh", "भ"), ("sh", "श"), ("zh", "ज़"),
    ("gy", "ग्य"), ("ks", "क्ष"), ("ny", "न्य"),
    ("k", "क"), ("g", "ग"), ("c", "च"), ("j", "ज"), ("t", "त"), ("d", "द"),
    ("n", "न"), ("p", "प"), ("f", "फ़"), ("b", "ब"), ("m", "म"), ("y", "य"),
    ("r", "र"), ("l", "ल"), ("v", "व"), ("w", "व"), ("s", "स"), ("h", "ह"),
    ("z", "ज़"), ("q", "क़"), ("x", "क्स"),
]

_HALANT = "्"
_NASAL = "ं"


def _phonetic(word: str) -> str:
    """Transliterate one Roman word phonetically (best-effort)."""
    units: list[tuple[str, str, str]] = []  # (kind, base, sign)
    i, n = 0, len(word)
    while i < n:
        matched = False
        for roman, indep, sign in _VOWELS:
            if word.startswith(roman, i):
                units.append(("V", indep, sign))
                i += len(roman)
                matched = True
                break
        if matched:
            continue
        for roman, base in _CONSONANTS:
            if word.startswith(roman, i):
                units.append(("C", base, roman))
                i += len(roman)
                matched = True
                break
        if not matched:
            i += 1  # skip unknown char

    out: list[str] = []
    for idx, (kind, val, extra) in enumerate(units):
        nxt = units[idx + 1] if idx + 1 < len(units) else None
        if kind == "V":
            if idx > 0 and units[idx - 1][0] == "C":
                out.append(extra)  # dependent vowel sign
            else:
                out.append(val)  # independent vowel
        else:
            # Nasal n/m before a consonant -> anusvara (e.g. sundar, rang)
            if extra in ("n", "m") and nxt is not None and nxt[0] == "C":
                out.append(_NASAL)
                continue
            out.append(val)
            if nxt is not None and nxt[0] == "C":
                out.append(_HALANT)
    return "".join(out)


def _convert_word(word: str) -> str:
    w = word.lower()
    if w in _WORDS:
        return _WORDS[w]
    return _phonetic(w)


# ── Numbers ──────────────────────────────────────────────────────────────────

_ONES = ["zero", "ek", "do", "teen", "chaar", "paanch", "chhah", "saat", "aath", "nau",
         "das", "gyarah", "baarah", "terah", "chaudah", "pandrah", "solah", "satrah",
         "atharah", "unnis", "bees", "ikkees", "baais", "teis", "chaubees", "pachees",
         "chhabbees", "sattais", "atthaais", "untees", "tees", "ikattees", "battees",
         "taintees", "chauttees", "painttees", "chhattees", "sainttees", "adtees",
         "unchaalees", "chaalees", "ikyaalees", "byaalees", "taintaalees", "chauwaalees",
         "paintaalees", "chhiyaalees", "sainttaalees", "adtaalees", "unchaas", "pachaas",
         "ikyavan", "bavan", "tirpan", "chauvan", "pachpan", "chhappan", "sattavan",
         "atthavan", "unsath", "saath", "iksath", "baasath", "tirsath", "chaunsath",
         "paintsath", "chhiyaasath", "sarsath", "adsaath", "unhattar", "sattar",
         "ikhattar", "bahattar", "tihattar", "chauhattar", "pachhattar", "chhihattar",
         "satahattar", "atthattar", "unyaasi", "assi", "ikyaasi", "byaasi", "tirasi",
         "chauraasi", "pachaasi", "chhiyaasi", "sataasi", "athaasi", "navaasi",
         "nabbe", "ikyaanbe", "byaanbe", "tiryanbe", "chauranbe", "pachanbe",
         "chhiyaanbe", "sataanbe", "athaanbe", "ninyanbe"]


def _number_words(n: int) -> str:
    """Indian-system number words (Roman) for 0..99999."""
    if n < 0:
        return "minus " + _number_words(-n)
    if n < 100:
        return _ONES[n]
    if n < 1000:
        head, rem = divmod(n, 100)
        return _ONES[head] + " sau" + ((" " + _ONES[rem]) if rem else "")
    if n < 100000:
        head, rem = divmod(n, 1000)
        return _ONES[head] + " hazar" + ((" " + _number_words(rem)) if rem else "")
    # Larger: digit-by-digit is clear when spoken.
    return " ".join(_ONES[int(d)] for d in str(n))


# ── Main entry point ─────────────────────────────────────────────────────────

_TOKEN_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?|\d+|[^\sA-Za-z0-9]+|\s+")


def hinglish_to_devanagari(text: str) -> str:
    """
    Convert Hinglish (Roman) text to Devanagari for Hindi TTS.

    - Phrases and dictionary words first; phonetic fallback otherwise.
    - Digits become spoken Hindi number words.
    - Existing Devanagari passes through untouched.
    - Punctuation and spacing preserved.
    """
    if not text:
        return text

    # Normalize a few contractions before tokenizing.
    lowered_map = {
        "don't": "mat karo", "dont": "mat karo", "can't": "nahi ho sakta",
        "cant": "nahi ho sakta", "won't": "nahi hoga", "it's": "yeh hai",
        "i'm": "main hoon", "i am": "main hoon", "i'll": "main karunga",
        "what's": "kya hai", "whats": "kya hai",
    }
    work = text
    for src, dst in lowered_map.items():
        work = re.sub(re.escape(src), dst, work, flags=re.IGNORECASE)

    # Multi-word phrases (case-insensitive, whole words).
    def _phrase_sub(pattern: str, repl: str, s: str) -> str:
        return re.sub(r"(?i)\b" + pattern + r"\b", repl, s)

    for phrase in sorted(_PHRASES, key=len, reverse=True):
        work = _phrase_sub(re.escape(phrase), _PHRASES[phrase], work)

    out: list[str] = []
    for match in _TOKEN_RE.finditer(work):
        tok = match.group(0)
        if tok.isalpha() and tok.isascii():
            out.append(_convert_word(tok))
        elif tok.isdigit():
            out.append(" ".join(_convert_word(w) for w in _number_words(int(tok)).split()))
        else:
            out.append(tok)  # spaces, punctuation, Devanagari: unchanged
    return "".join(out)


# ── Reverse: Devanagari -> Roman (written replies must never be Devanagari) ─

_DEVA_TO_ROMAN_WORDS: dict[str, str] = {}
for _roman, _deva in _WORDS.items():
    _DEVA_TO_ROMAN_WORDS.setdefault(_deva, _roman)

_DEVA_VOWELS = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo",
    "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
}
_DEVA_SIGNS = {
    "ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo",
    "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
}
_DEVA_CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "ny",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "f", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v",
    "श": "sh", "ष": "sh", "स": "s", "ह": "h",
    "ड़": "r", "ढ़": "rh",
}
_DEVA_NUKTA = {"फ़": "f", "ज़": "z", "क़": "q", "ड\u093c": "r", "ढ\u093c": "rh"}
_HALANT_CH = "्"
_NUKTA_CH = "\u093c"
_NASALS = {"ं", "ँ"}


def _deva_word_to_roman(word: str) -> str:
    if word in _DEVA_TO_ROMAN_WORDS:
        return _DEVA_TO_ROMAN_WORDS[word]
    out: list[str] = []
    i, n = 0, len(word)
    while i < n:
        ch = word[i]
        # consonant+nukta combos
        if i + 1 < n and word[i + 1] == _NUKTA_CH and (ch + _NUKTA_CH) in _DEVA_NUKTA:
            base = _DEVA_NUKTA[ch + _NUKTA_CH]
            i += 2
        elif ch in _DEVA_CONSONANTS:
            base = _DEVA_CONSONANTS[ch]
            i += 1
        elif ch in _DEVA_VOWELS:
            out.append(_DEVA_VOWELS[ch])
            i += 1
            continue
        elif ch in _NASALS:
            out.append("n")
            i += 1
            continue
        elif ch in _DEVA_SIGNS:  # stray sign (shouldn't happen); emit its sound
            out.append(_DEVA_SIGNS[ch])
            i += 1
            continue
        else:
            out.append(ch)
            i += 1
            continue

        # A consonant, now with lookahead for its vowel/inherent handling.
        out.append(base)
        if i >= n:
            break  # word-final inherent 'a' is silent in Hinglish spelling
        nxt = word[i]
        if nxt == _HALANT_CH:
            i += 1  # cluster: no vowel after this consonant
        elif nxt in _DEVA_SIGNS:
            # Word-final long-ee is usually written "i" in Hinglish (doongi, kabhi)
            if nxt == "ी" and i + 1 == n:
                out.append("i")
            else:
                out.append(_DEVA_SIGNS[nxt])
            i += 1
            if i < n and word[i] in _NASALS:
                out.append("n")
                i += 1
        elif nxt in _NASALS:
            out.append("n")
            i += 1
        elif nxt in _DEVA_CONSONANTS or nxt in _DEVA_NUKTA:
            out.append("a")  # inherent schwa between consonants
        # else: next is independent vowel/start of next syllable token —
        # inherent 'a' is also implied between syllables within a word.
        elif nxt in _DEVA_VOWELS:
            out.append("a")
    return "".join(out)


_DEVANAGARI_RUN = re.compile(r"[\u0900-\u097F]+")


def devanagari_to_roman(text: str) -> str:
    """Convert any Devanagari in written text to Roman Hinglish.

    Donna's written replies must always be Roman script (owner rule);
    the model occasionally emits Devanagari (e.g. copying a Hindi
    transcript), so outgoing text is normalized deterministically.
    TTS still transliterates Roman -> Devanagari separately for speech.
    """
    if not text or not re.search(r"[\u0900-\u097F]", text):
        return text

    def _repl(m: re.Match) -> str:
        word = m.group(0)
        # Trailing dandas become periods (and don't block the word-final rule).
        suffix = ""
        while word and word[-1] in ("।", "॥"):
            suffix = "." + suffix
            word = word[:-1]
        return _deva_word_to_roman(word) + suffix if word else suffix

    return _DEVANAGARI_RUN.sub(_repl, text)
