"""
DONNA OS — Pronunciation / speech-normalization layer (spec §8).

Visible text stays natural Romanized Hinglish; only the internal
speech representation is normalized, and only for the Hindi TTS path
(display text returned to the client is untouched). Built-in defaults
fix the observed transliterator errors (DONNA→सेरा, Sangwan, common
tech terms); Sumeet's own corrections persist in
data/pronunciation.json and override defaults forever after.
"""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

_LOCK = threading.Lock()
_PATH = Path(__file__).resolve().parents[2] / "data" / "pronunciation.json"

# term (lowercase, roman) -> spoken form (Devanagari for Hindi TTS)
BUILTIN: dict[str, str] = {
    "sumeet": "सुमीत",
    "sangwan": "सांगवान",
    "donna": "डॉना",
    "backend": "बैकएंड",
    "frontend": "फ्रंटएंड",
    "database": "डेटाबेस",
    "deployment": "डिप्लॉयमेंट",
    "deploy": "डिप्लॉय",
    "api": "एपीआई",
    "authentication": "ऑथेंटिकेशन",
    "token": "टोकन",
    "architecture": "आर्किटेक्चर",
    "optimize": "ऑप्टिमाइज़",
    "accuracy": "अक्यूरेसी",
    "verify": "वेरिफाई",
    "verified": "वेरिफाइड",
    "successful": "सक्सेसफुल",
    "successfully": "सक्सेसफुली",
    "machine learning": "मशीन लर्निंग",
    "model": "मॉडल",
    "meeting": "मीटिंग",
    "kal": "कल",
}


def _load_user() -> dict:
    try:
        data = json.loads(_PATH.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_user(data: dict) -> None:
    _PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = _PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(_PATH)


def dictionary() -> dict[str, str]:
    """Effective term -> spoken map (user corrections win over built-ins)."""
    merged = dict(BUILTIN)
    merged.update({k.lower(): v for k, v in _load_user().items()})
    return merged


def upsert_correction(term: str, spoken_roman: str) -> dict:
    """Persist Sumeet's correction. Spoken form is stored in Devanagari
    (converted once here) so future synthesis uses it verbatim."""
    term = (term or "").strip()
    spoken_roman = (spoken_roman or "").strip()
    if not term or not spoken_roman:
        return {}
    from backend.perception.hinglish import hinglish_to_devanagari
    spoken_deva = hinglish_to_devanagari(spoken_roman)
    with _LOCK:
        data = _load_user()
        data[term.lower()] = spoken_deva
        _save_user(data)
    return {"term": term, "spoken_roman": spoken_roman, "spoken_devanagari": spoken_deva}


def normalize_speech_text(text: str) -> str:
    """Roman Hinglish -> mixed speech text (dictionary terms in
    Devanagari, rest still Roman for hinglish_to_devanagari to finish).
    Currency symbol is verbalized so TTS engines don't swallow it."""
    if not text:
        return text
    out = text.replace("₹", " रुपये ")
    merged = dictionary()
    # Longest terms first so multi-word entries win over their parts.
    for term in sorted(merged, key=len, reverse=True):
        pattern = r"(?<!\w)" + re.escape(term) + r"(?!\w)"
        out = re.sub(pattern, merged[term], out, flags=re.IGNORECASE)
    return out


def full_speech_text(roman_text: str) -> str:
    """Complete Hindi-path pipeline: normalize, then transliterate.

    LEGACY behaviour (kept for eval/fallback): every word, English
    included, is transliterated to Devanagari. Measured harmful —
    unmapped English words become syllable garbage ("code" → चोदे).
    Prefer full_speech_text_v2 (segmented) for synthesis."""
    from backend.perception.hinglish import hinglish_to_devanagari
    return hinglish_to_devanagari(normalize_speech_text(roman_text))


# ── Segmented speech text v2 (the fix) ────────────────────────────────────────
# Hindi words → Devanagari (curated/phonetic). English words → Latin,
# untouched, so the TTS engine (multilingual ElevenLabs / Edge Swara)
# applies English phonetics to English words instead of reading
# transliteration garbage. Unknown words default to Latin: a Hindi
# word read in Latin by a multilingual engine stays intelligible,
# while an English word transliterated syllable-by-syllable does not
# ("code" → चोदे was the reported failure).

_NAMES_DEVANAGARI = {"sumeet", "sumit", "sangwan", "donna"}

# Function words that must always be Hindi even if an English
# dictionary also contains the spelling ("ka", "ki", "in", "hai"...).
_HINDI_ALWAYS = {
    "hai", "hain", "hoon", "hun", "ho", "hoga", "hogi", "honge", "tha", "thi",
    "ka", "ki", "ke", "ko", "se", "ne", "par", "pe", "tak", "liye", "bina",
    "mein", "main", "mai", "mujhe", "mujhko", "mera", "meri", "mere", "tum",
    "tumhe", "tumhara", "tumhari", "tumhare", "aap", "aapko", "aapka", "aapki",
    "aapke", "aapse", "woh", "wo", "voh", "yeh", "ye", "is", "us", "in", "un",
    "hum", "humein", "hamara", "hamari", "sab", "sabhi", "sabse", "iska", "iski",
    "iskaa", "ise", "isey", "use", "usey", "unhe", "unhein", "kuch", "kuchh",
    "koi", "aur", "ya", "bhi", "toh", "hi", "sirf", "bas", "nahi", "nahin",
    "mat", "kya", "kyun", "kyu", "kyunki", "kaise", "kaisa", "kaisi", "kab",
    "kahan", "kaha", "kidhar", "kaun", "kitna", "kitne", "kitni", "ab", "abhi",
    "phir", "kabhi", "hamesha", "pehle", "pahle", "baad", "aaj", "kal", "parso",
    "karo", "kar", "karke", "kijiye", "kije", "karna", "hua", "hui", "hue",
    "gaya", "gayi", "gaye", "aaya", "aayi", "aaye", "jao", "ja", "raha", "rahi",
    "rahe", "chahiye", "chahta", "chahti", "chaho", "batao", "bata", "bataiye",
    "bolo", "bol", "boliye", "kaho", "sunao", "suno", "samjho", "samajh",
    "dekho", "dekha", "dikhao", "likho", "likha", "padho", "padha", "bhejo",
    "bheja", "kholo", "chalao", "chala", "chali", "ruko", "ruk", "aao", "aa",
    "lao", "le", "lo", "de", "do", "dijiye", "lena", "dena", "hona", "hone",
    "socho", "socha", "jaante", "janta", "jain", "jaano", "pahchan", "bhool",
    "yaad", "dhyaan", "dhyan", "zaroor", "sakta", "sakti", "sakte", "lekin",
    "magar", "isliye", "isiliye", "kyonki", "kyon", "theek", "thik", "achha",
    "acha", "accha", "bahut", "bohot", "bahot", "badiya", "badia", "namaste",
    "namaskar", "dhanyavaad", "shukriya", "zyada", "jyada", "kam", "thoda",
    "thora", "bilkul", "zaroori", "jarur", "mushkil", "aasan", "chhota",
    "chota", "bada", "badi", "naya", "nayi", "purana", "purani", "bura", "buri",
    "sahi", "galat", "galt", "garam", "thanda", "thandi", "tez", "andar",
    "bahar", "upar", "neeche", "saamne", "peeche", "idhar", "udhar", "yahaan",
    "yahan", "wahaan", "wahan", "ghar", "paas", "door", "waala", "waali",
    "waale", "jaisa", "jaisi", "aisa", "aisi", "itna", "itne", "utna", "jitna",
    "kaam", "baat", "baatein", "cheez", "cheezein", "tarah", "tareeke",
    "maine", "naam", "saade", "sade", "baje", "bajey",
    "tarike", "wajah", "hota", "hoti", "hote", "karta", "karti", "karte",
    "lagta", "lagti", "lagte", "samajhta", "samajhti", "sochta", "sochti",
    "dekhta", "dekhti", "likhta", "likhti", "padhta", "padhti", "jaata",
    "jaati", "aata", "aati", "raha", "rahi", "ek", "teen", "chaar", "paanch", "chhah", "saat", "aath", "nau", "das",
    "gyarah", "baarah", "terah", "chaudah", "pandrah", "solah", "satrah",
    "atharah", "unnis", "bees", "ikkees", "baais", "teis", "chaubees",
    "pachees", "chhabbees", "tees", "chaalees", "pachaas", "sattar", "assi",
    "nabbe", "hazar", "lakh", "crore", "matlab", "samajhna", "chahte", "kaafi",
    "kafi", "jaldi", "dhire", "dheere", "saath", "saathe", "bhi", "kabhi",
}

_ENGLISH_LEXICON: set[str] | None = None
_LEXICON_PATH = Path(__file__).resolve().parent / "data" / "english_words.txt.gz"


def _english_lexicon() -> set[str]:
    global _ENGLISH_LEXICON
    if _ENGLISH_LEXICON is None:
        words: set[str] = set()
        try:
            import gzip
            with gzip.open(_LEXICON_PATH, "rt", encoding="utf-8") as fh:
                words = {w.strip() for w in fh if w.strip()}
        except Exception:
            words = set()
        _ENGLISH_LEXICON = words
    return _ENGLISH_LEXICON


_EN_SUFFIXES = (
    "tion", "sion", "ment", "ness", "ity", "ities", "able", "ible", "ous",
    "eous", "ious", "ful", "less", "ling", "ingly", "ism", "ist", "ists",
    "ize", "ise", "ization", "isation",
)
_EN_PREFIXES = ("un", "re", "pre", "pro", "dis", "over", "under", "anti", "inter", "trans", "micro", "multi", "non")
_HI_SUFFIXES = (
    "hai", "hoon", "hain", "ega", "egi", "enge", "unga", "ungi", "oge", "oge",
    "iya", "ata", "ati", "ate", "iti", "aao", "iye",
)


def _looks_english(w: str) -> bool:
    return (w.endswith(_EN_SUFFIXES) or w.endswith("ing") and len(w) > 4
            or any(w.startswith(p) and len(w) > len(p) + 3 for p in _EN_PREFIXES))


def _looks_hindi(w: str) -> bool:
    if any(d in w[1:] for d in ("kh", "gh", "jh", "dh", "bh")):
        return True
    return w.endswith(_HI_SUFFIXES)


def classify_word(word: str) -> str:
    """Return 'hindi' | 'loanword' | 'english' for a roman token."""
    from backend.perception.hinglish import _WORDS
    lw = (word or "").lower()
    if lw in _HINDI_ALWAYS:
        return "hindi"
    in_words = lw in _WORDS
    in_english = lw in _english_lexicon()
    if in_words and not in_english:
        return "hindi"
    if in_words and in_english:
        return "loanword"
    if in_english:
        return "english"
    # Verb-form stemming: karta/karti/karta… root kar in Hindi core.
    for suf in ("ta", "ti", "te", "raha", "rahi", "rahe", "ega", "egi", "enge"):
        if lw.endswith(suf) and lw[:-len(suf)] in _HINDI_ALWAYS:
            return "hindi"
    if _looks_english(lw):
        return "english"
    if _looks_hindi(lw):
        return "hindi"
    return "english"  # safe default: Latin (names/technical terms dominate unknowns)


_TOKEN_RE = re.compile(r"[A-Za-z]+|[^A-Za-z]+")


def segmented_speech_text(text: str, loanword_mode: str = "devanagari") -> str:
    """Hindi→Devanagari, English→Latin, names→Devanagari, digits→spoken
    Hindi numerals. loanword_mode: 'devanagari' uses the curated
    loanword pronunciations (कंप्यूटर); 'latin' keeps loanwords Latin."""
    if not text:
        return text
    from backend.perception.hinglish import _WORDS, _PHRASES, hinglish_to_devanagari

    text = text.replace("₹", " रुपये ")
    user_terms = {k.lower(): v for k, v in _load_user().items()}
    builtin = dictionary()

    tokens = _TOKEN_RE.findall(text)
    word_idx = [i for i, t in enumerate(tokens) if t.isalpha()]

    def _render_word(tok: str) -> str:
        lw = tok.lower()
        if lw in user_terms:
            return user_terms[lw]
        if lw in _NAMES_DEVANAGARI:
            return builtin.get(lw) or _WORDS.get(lw) or hinglish_to_devanagari(tok)
        # Curated tech pronunciations (database→डेटाबेस etc.) in deva mode:
        # these were measured better than Latin for Hindi TTS voices.
        if loanword_mode == "devanagari" and lw in builtin:
            return builtin[lw]
        kind = classify_word(tok)
        if kind == "hindi":
            return _WORDS.get(lw) or hinglish_to_devanagari(tok)
        if kind == "loanword":
            if loanword_mode == "devanagari":
                return builtin.get(lw) or _WORDS.get(lw) or tok
            return tok
        return tok  # english / unknown: Latin untouched

    out: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.isalpha():
            # Two-word phrases (dictionary multiword + _PHRASES) first.
            if i + 2 < len(tokens) and tokens[i + 2].isalpha() and tokens[i + 1].strip() == "":
                pair = f"{tok.lower()} {tokens[i + 2].lower()}"
                if pair in builtin:
                    out.append(builtin[pair])
                    i += 3
                    continue
                if pair in _PHRASES:
                    out.append(_PHRASES[pair])
                    i += 3
                    continue
            out.append(_render_word(tok))
        elif any(ch.isdigit() for ch in tok):
            out.append(hinglish_to_devanagari(tok))
        else:
            out.append(tok)
        i += 1
    return "".join(out)


def full_speech_text_v2(roman_text: str, loanword_mode: str = "devanagari") -> str:
    """Segmented pipeline result — ready for TTS as-is (mixed script)."""
    return segmented_speech_text(roman_text, loanword_mode=loanword_mode)
