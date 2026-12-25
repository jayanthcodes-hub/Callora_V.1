"""Pan-Indian script transliterator (Telugu -> Tenglish, Devanagari -> Hinglish)
and lightweight Indian language detector.

Zero external dependencies, <0.2 ms per utterance.
Based on sravani-voice-agent/server/tenglish.py and expanded for Hinglish & all
major Indian Unicode script ranges so transcripts are readable in any CRM.
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Telugu Unicode -> Roman Tenglish
# ---------------------------------------------------------------------------
_TE_VOWELS = {
    "అ": "a", "ఆ": "aa", "ఇ": "i", "ఈ": "ee", "ఉ": "u", "ఊ": "oo",
    "ఋ": "ru", "ఎ": "e", "ఏ": "e", "ఐ": "ai", "ఒ": "o", "ఓ": "o", "ఔ": "au",
}
_TE_MATRAS = {
    "ా": "aa", "ి": "i", "ీ": "ee", "ు": "u", "ూ": "oo",
    "ృ": "ru", "ె": "e", "ే": "e", "ై": "ai", "ొ": "o", "ో": "o", "ౌ": "au",
}
_TE_CONSONANTS = {
    "క": "k", "ఖ": "kh", "గ": "g", "ఘ": "gh", "ఙ": "ng",
    "చ": "ch", "ఛ": "chh", "జ": "j", "ఝ": "jh", "ఞ": "ny",
    "ట": "t", "ఠ": "th", "డ": "d", "ఢ": "dh", "ణ": "n",
    "త": "t", "థ": "th", "ద": "d", "ధ": "dh", "న": "n",
    "ప": "p", "ఫ": "ph", "బ": "b", "భ": "bh", "మ": "m",
    "య": "y", "ర": "r", "ఱ": "r", "ల": "l", "ళ": "l",
    "వ": "v", "శ": "sh", "ష": "sh", "స": "s", "హ": "h",
}

# ---------------------------------------------------------------------------
# Devanagari (Hindi / Marathi) -> Roman Hinglish
# ---------------------------------------------------------------------------
_HI_VOWELS = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo",
    "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "ऑ": "o", "ऍ": "e",
}
_HI_MATRAS = {
    "ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo",
    "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ॉ": "o", "ॅ": "e",
}
_HI_CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "ny",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "ळ": "l", "व": "v",
    "श": "sh", "ष": "sh", "स": "s", "ह": "h",
    "क़": "q", "ख़": "kh", "ग़": "gh", "ज़": "z", "ड़": "r", "ढ़": "rh", "फ़": "f",
}

_LOANWORD_FIXES = {
    "halo": "Hello",
    "helo": "Hello",
    "sraavani": "Sravani",
    "shraavani": "Sravani",
    "kaalora": "Callora",
    "kaal": "call",
    "kyaal": "call",
    "vaatsap": "WhatsApp",
    "vaatsapp": "WhatsApp",
    "vaatsaap": "WhatsApp",
    "whatsapa": "WhatsApp",
    "sar": "sir",
    "deeteyils": "details",
    "deeteils": "details",
    "deteyils": "details",
    "metaa": "Meta",
    "instagraam": "Instagram",
    "phaarm": "form",
    "faarm": "form",
    "demo": "demo",
    "praising": "pricing",
    "prais": "price",
    "bajat": "budget",
    "meething": "meeting",
    "meiting": "meeting",
    "seeaarem": "CRM",
    "kanpharm": "confirm",
    "kanfarm": "confirm",
    "kyaansil": "cancel",
    "thaanks": "thanks",
    "thaank": "thank",
    "sori": "sorry",
    "saaree": "sorry",
    "pleej": "please",
    "plij": "please",
    "ok": "okay",
    "oke": "okay",
    "taim": "time",
    "taimu": "time",
    "nambar": "number",
    "nambaru": "number",
    "biji": "busy",
    "bijee": "busy",
    "sarees": "services",
    "sarvis": "service",
    "sarvises": "services",
    "koat": "quote",
    "koteshan": "quotation",
    "teem": "team",
    "paartnar": "partner",
    "baas": "boss",
    "baink": "bank",
    "haidaraabaad": "Hyderabad",
    "bengalooru": "Bengaluru",
    "mumbaee": "Mumbai",
    "dillee": "Delhi",
    "chennaee": "Chennai",
}

_SCRIPT_PATTERNS = {
    "Telugu": re.compile(r"[\u0C00-\u0C7F]"),
    "Devanagari": re.compile(r"[\u0900-\u097F]"),
    "Tamil": re.compile(r"[\u0B80-\u0BFF]"),
    "Kannada": re.compile(r"[\u0C80-\u0CFF]"),
    "Malayalam": re.compile(r"[\u0D00-\u0D7F]"),
    "Bengali": re.compile(r"[\u0980-\u09FF]"),
    "Gujarati": re.compile(r"[\u0A80-\u0AFF]"),
    "Punjabi": re.compile(r"[\u0A00-\u0A7F]"),
    "Odia": re.compile(r"[\u0B00-\u0B7F]"),
    "Urdu": re.compile(r"[\u0600-\u06FF]"),
}

_LATIN_RE = re.compile(r"[A-Za-z]{2,}")
_WORD_RE = re.compile(r"[A-Za-z]+")

_ROMAN_TENGLISH_MARKERS = re.compile(
    r"\b(?:cheppandi|chepthanu|chusthaanu|cheyandi|kaavaali|nunchi|meeru|nenu|andi|garu|"
    r"vaddu|ledhu|ledu|avunu|sare|tarvaatha|ippudu|konchem|gurinchi|pampinchandi|maatlaad|unnaara)\b",
    re.IGNORECASE,
)
_ROMAN_HINGLISH_MARKERS = re.compile(
    r"\b(?:aap|main|hoon|hain|nahi|chahiye|bataiye|batata|bhej|karke|abhi|baad|dekhte|dekh|"
    r"soch|karna|karenge|theek|bilkul|ji|bhai|sirf|thoda|samajh|bol\s*rahi|kar\s*do|kar\s*denge)\b",
    re.IGNORECASE,
)
_ROMAN_TANGLISH_MARKERS = re.compile(
    r"\b(?:sollunga|venum|vendaam|paarkalaam|anuppunga|naan|neenga|irukku|romba|illa|seri)\b",
    re.IGNORECASE,
)
_ROMAN_KANGLISH_MARKERS = re.compile(
    r"\b(?:heli|beku|beda|nodona|kalisi|naanu|neevu|ide|illa|sari|maadi)\b",
    re.IGNORECASE,
)


def _fix_loanwords(roman: str) -> str:
    def _sub(m: re.Match) -> str:
        w = m.group(0)
        return _LOANWORD_FIXES.get(w.lower(), w)

    fixed = _WORD_RE.sub(_sub, roman)
    return re.sub(r"\s+", " ", fixed).strip()


def telugu_to_tenglish(text: str) -> str:
    """Convert Telugu Unicode script into clean, CRM-readable Roman Tenglish."""
    if not text or not _SCRIPT_PATTERNS["Telugu"].search(text):
        return text

    out: list[str] = []
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if ch in _TE_VOWELS:
            out.append(_TE_VOWELS[ch])
            i += 1
        elif ch in _TE_CONSONANTS:
            cons = _TE_CONSONANTS[ch]
            nxt = text[i + 1] if i + 1 < n else ""
            if nxt == "్":
                out.append(cons)
                i += 2
            elif nxt in _TE_MATRAS:
                out.append(cons + _TE_MATRAS[nxt])
                i += 2
            else:
                if nxt == "" or not _SCRIPT_PATTERNS["Telugu"].match(nxt):
                    out.append(cons)
                else:
                    out.append(cons + "a")
                i += 1
        elif ch in ("ం", "ఁ"):
            nxt = text[i + 1] if i + 1 < n else ""
            out.append("m" if nxt in ("ప", "ఫ", "బ", "భ", "మ") else "n")
            i += 1
        elif ch == "ః":
            out.append("h")
            i += 1
        elif ch in _TE_MATRAS:
            out.append(_TE_MATRAS[ch])
            i += 1
        elif ch in ("్", "\u200c", "\u200d"):
            i += 1
        else:
            out.append(ch)
            i += 1

    return _fix_loanwords("".join(out))


def devanagari_to_hinglish(text: str) -> str:
    """Convert Devanagari Unicode script into clean Roman Hinglish."""
    if not text or not _SCRIPT_PATTERNS["Devanagari"].search(text):
        return text

    out: list[str] = []
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        # Handle nukta combinations like क़, ज़, फ़
        if i + 1 < n and text[i + 1] == "़" and (ch + "़") in _HI_CONSONANTS:
            cons = _HI_CONSONANTS[ch + "़"]
            i += 2
            nxt = text[i] if i < n else ""
            if nxt == "्":
                out.append(cons)
                i += 1
            elif nxt in _HI_MATRAS:
                out.append(cons + _HI_MATRAS[nxt])
                i += 1
            else:
                out.append(cons if (nxt == "" or not _SCRIPT_PATTERNS["Devanagari"].match(nxt)) else cons + "a")
            continue

        if ch in _HI_VOWELS:
            out.append(_HI_VOWELS[ch])
            i += 1
        elif ch in _HI_CONSONANTS:
            cons = _HI_CONSONANTS[ch]
            nxt = text[i + 1] if i + 1 < n else ""
            if nxt == "्":
                out.append(cons)
                i += 2
            elif nxt in _HI_MATRAS:
                out.append(cons + _HI_MATRAS[nxt])
                i += 2
            else:
                if nxt == "" or not _SCRIPT_PATTERNS["Devanagari"].match(nxt):
                    out.append(cons)
                else:
                    out.append(cons + "a")
                i += 1
        elif ch in ("ं", "ँ"):
            nxt = text[i + 1] if i + 1 < n else ""
            out.append("m" if nxt in ("प", "फ", "ब", "भ", "म") else "n")
            i += 1
        elif ch == "ः":
            out.append("h")
            i += 1
        elif ch == "।":
            out.append(".")
            i += 1
        elif ch in _HI_MATRAS:
            out.append(_HI_MATRAS[ch])
            i += 1
        elif ch in ("्", "़", "\u200c", "\u200d"):
            i += 1
        else:
            out.append(ch)
            i += 1

    return _fix_loanwords("".join(out))


def romanize_indic_text(text: str) -> str:
    """Romanize Telugu -> Tenglish and Devanagari -> Hinglish while preserving other scripts."""
    if not text:
        return text
    result = telugu_to_tenglish(text)
    result = devanagari_to_hinglish(result)
    return result


def detect_indian_language(text: str) -> str:
    """Detect Indian language or code-mixed style (Tenglish, Hinglish, etc.) from transcript text."""
    if not text or not text.strip():
        return "Indian English"

    has_latin = bool(_LATIN_RE.search(text))

    if _SCRIPT_PATTERNS["Telugu"].search(text):
        return "Tenglish" if has_latin else "Telugu"
    if _SCRIPT_PATTERNS["Devanagari"].search(text):
        return "Hinglish" if has_latin else "Hindi"
    if _SCRIPT_PATTERNS["Tamil"].search(text):
        return "Tanglish" if has_latin else "Tamil"
    if _SCRIPT_PATTERNS["Kannada"].search(text):
        return "Kanglish" if has_latin else "Kannada"
    if _SCRIPT_PATTERNS["Malayalam"].search(text):
        return "Manglish" if has_latin else "Malayalam"
    for lang in ("Bengali", "Gujarati", "Punjabi", "Odia", "Urdu"):
        if _SCRIPT_PATTERNS[lang].search(text):
            return lang

    te_hits = len(_ROMAN_TENGLISH_MARKERS.findall(text))
    hi_hits = len(_ROMAN_HINGLISH_MARKERS.findall(text))
    ta_hits = len(_ROMAN_TANGLISH_MARKERS.findall(text))
    kn_hits = len(_ROMAN_KANGLISH_MARKERS.findall(text))

    scores = {"Tenglish": te_hits, "Hinglish": hi_hits, "Tanglish": ta_hits, "Kanglish": kn_hits}
    best_lang, best_score = max(scores.items(), key=lambda x: x[1])
    if best_score > 0:
        return best_lang
    return "Indian English"
