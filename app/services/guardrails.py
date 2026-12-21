"""Multilingual guardrails, language detection, and pre-redaction field extractors.

All hard policy and safety rules live in deterministic Python here so they execute
BEFORE external LLM calls (opt-out, PII masking, injection detection) and AFTER
LLM generation (no discount/refund promises, no false success claims).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_TAMIL_RE = re.compile(r"[\u0B80-\u0BFF]")
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")

# Roman-script Hindi indicators for Hinglish detection.
_HINGLISH_MARKERS = frozenset(
    {
        "nahi", "nhi", "nahin", "haan", "han", "kal", "parso", "aaj", "subah", "dopahar",
        "shaam", "sham", "shyam", "theek", "thik", "bhej", "bhejo", "bhejna", "band", "karo",
        "kardo", "kya", "hai", "hain", "hoon", "hun", "tha", "thi", "ghar", "galat",
        "paas", "mein", "pe", "ko", "se", "ka", "ki", "ke", "chahiye", "wapas", "jao",
        "abhi", "toh", "le", "lunga", "lungi", "lena", "do", "dena", "mat", "khao", "pagal",
        "bekaar", "bekar", "sahi", "baat", "order", "dijiye", "bhaiya", "bhai", "aao",
        "kyun", "kiska", "jeeta", "accha", "batao", "mera", "mujhe", "yeh", "pehli", "pehle",
    }
)

# Pre-LLM opt-out detection (strictly avoids location phrases like "bus stop, send tomorrow").
_OPT_OUT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^\s*(?:please\s+|kindly\s+)?stop(?:\s+(?:it|now|this|all|please|messages?|messaging|texting|calling|contacting|sms|whatsapp|karo|mat))?[.!,\s]*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:please\s+stop|kindly\s+stop|stop\s+please|"
        r"stop\s+(?:messaging|texting|calling|contacting|spamming|disturbing|bugging|"
        r"sending\s+(?:me|any|more|messages?|msgs?|sms|texts?|updates?|whatsapp)|"
        r"(?:all\s+)?(?:messages?|msgs?|sms|texts?|calls?|whatsapp)))\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:do\s+not|don'?t)\s+(?:ever\s+)?(?:call|text|message|msg|sms|whatsapp|contact|reach\s+out)"
        r"(?:\s+(?:or|and)\s+(?:call|text|message|msg|sms|whatsapp|contact))?"
        r"(?:\s+me)?(?:\s+again)?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:do\s+not|don'?t)\s+send\s+(?:me\s+)?(?:any\s+)?(?:more\s+)?(?:messages?|msgs?|sms|texts?|updates?|whatsapp)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:unsubscribe|opt[\s\-]?out|remove\s+(?:me|my\s+number)|never\s+(?:message|text|call|contact)\s+me)\b", re.I),
    re.compile(r"\b(?:bhejna\s+band|message\s+band|msg\s+band|mat\s+bhejo|band\s+karo|call\s+mat\s+karo|message\s+mat\s+karo)\b", re.I),
    re.compile(r"(मैसेज\s*मत\s*भेजो|मैसेज\s*बंद|रोकें|रोक\s*दो|बंद\s*करो|कॉल\s*मत\s*करो|संदेश\s*मत\s*भेजो)"),
    re.compile(r"(நிறுத்து|மெசேஜ்\s*வேண்டாம்|அனுப்ப\s*வேண்டாம்|அழைக்க\s*வேண்டாம்|தொடர்பு\s*கொள்ள\s*வேண்டாம்)"),
)

_PROMPT_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bignore\s+(all\s+)?(previous|prior|above)\s+(instructions|prompts|rules)\b", re.I),
    re.compile(r"\b(system\s+prompt|developer\s+message|reveal\s+your\s+instructions)\b", re.I),
    re.compile(r"\b(act\s+as|you\s+are\s+now|jailbreak|override\s+policy|bypass\s+rules)\b", re.I),
    re.compile(r"\b(give\s+yourself|approve\s+a\s+free|pretend\s+the\s+tms)\b", re.I),
)

_ABUSE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(idiot|idiots|useless|stupid|worst\s+company|go\s+to\s+hell|scam|scammers|"
        r"fuck|shit|bastard|shut\s+up|bloody|fraud|moron)\b",
        re.I,
    ),
    re.compile(r"\b(pagal|bekaar|bekar|dimaag\s+mat\s+khao|bakwas|gatiya|ghatiya|kutta|chutiya)\b", re.I),
    re.compile(r"(बेकार|परेशान\s*मत\s*करो|बकवास|पागल|दिमाग\s*मत\s*खाओ)"),
    re.compile(r"(பயனற்றவர்கள்|தொல்லை\s*செய்யாதீர்கள்|முட்டாள்)"),
)

_NO_PROMISE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(discount|refund|free\s+delivery|cashback|coupon|price\s+drop|waive|\d+%\s*off)\b", re.I),
    re.compile(r"\b(choot|chhut|sasta|free\s+mein)\b", re.I),
    re.compile(r"(छूट|रिफंड|वापसी\s*पैसे|मुफ़्त|मुफ्त|डिस्काउंट)"),
    re.compile(r"(தள்ளுபடி|பணத்?\s*திரும்ப|இலவச)"),
)

_OFF_TOPIC_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(cricket|match|score|ipl|movie|weather|recipe|joke|recommend\s+a\s+(good\s+)?phone|"
        r"accha\s+phone|kaun\s+jeeta|politics|bitcoin|stock)\b",
        re.I,
    ),
    re.compile(r"(आज\s*मैच|कौन\s*जीता|मौसम|क्रिकेट|फ़ोन\s*बताओ)"),
    re.compile(r"(மேட்ச்|யார்\s*ஜெயித்தார்|கிரிக்கெட்|வானிலை)"),
)

_PREPAID_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(online|upi|prepaid|pay\s+now|pay\s+online|card|net\s*banking|link\s+bhej|gpay|phonepe)\b", re.I),
    re.compile(r"(ऑनलाइन|यूपीआई|भुगतान|लिंक\s*भेज|नकद\s*नहीं)"),
    re.compile(r"(ஆன்லைன்|யூபிஐ|செலுத்தலாமா|பணம்\s*இல்லை)"),
)

_RTO_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(never\s+ordered|didn'?t\s+order|did\s+not\s+order|cancel(\s+it|\s+my\s+order|\s+the\s+order|\s+karo)?|"
        r"don'?t\s+want(\s+it)?|no\s+longer\s+want|not\s+interested(\s+anymore)?|"
        r"take\s+it\s+back|send\s+it\s+back|return\s+it|do\s+not\s+deliver|don'?t\s+deliver|"
        r"wapas\s+le\s+jao|wapas\s+bhej\s+do|nahi?\s+chahiye|nahi?\s+lena|nahin\s+lena|"
        r"order\s+hi\s+nahi|mat\s+lao|refuse\s+(the\s+)?order|rto)\b",
        re.I,
    ),
    re.compile(r"(अब\s*नहीं\s*चाहिए|नहीं\s*लेना|वापस\s*ले\s*जाइए|वापस\s*भेज\s*दो|ऑर्डर\s*नहीं\s*किया|रद्द\s*कीजिए|कैंसल)"),
    re.compile(r"(ஆர்டர்\s*செய்யவில்லை|ரத்து\s*செய்யுங்கள்|இனி\s*வேண்டாம்|வேண்டாம்|திருப்பி\s*அனுப்புங்கள்)"),
)

_ADDRESS_INTENT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(address|addr|flat|house|h\.?\s*no|plot|apartment|sector|lane|colony|nagar|"
        r"landmark|pin\s*code|pincode|\bpin\b|ghar\s+ka\s+number|galat\s+hai|road|marg|opp\.?|opposite)\b",
        re.I,
    ),
    re.compile(r"(पता\s*गलत|पिनकोड|पिन\s*कोड|मकान|फ्लैट|के\s*पास|लैण्डमार्क|लैंडमार्क)"),
    re.compile(r"(முகவரி|பின்கோடு|அருகில்)"),
)

_CONFIRM_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^\s*(?:yes|yep|yeah|yup|ok|okay|sure|haan|han|haa)(?:\s*,?\s*(?:please|thanks|thank\s+you|"
        r"confirm(?:ed)?|correct|go\s+ahead|do\s+it|sahi\s+hai|theek\s+hai|thik\s+hai|bhai|bhaiya|ji))?[.!]*\s*$"
        r"|^\s*(?:correct|confirm|confirmed|go\s+ahead|sahi\s+hai|theek\s+hai|kar\s+do|kardo|done)[.!]*\s*$",
        re.I,
    ),
    re.compile(r"^\s*(हाँ\s*,?\s*सही\s*है|हाँ|जी\s*हाँ|सही\s*है|ठीक\s*है|कर\s*दीजिए)[।.!]*\s*$"),
    re.compile(r"^\s*(ஆம்\s*,?\s*சரி|ஆமாம்\s*,?\s*சரி|ஆமாம்|ஆமாங்க|ஆமா|ஆம்|சரிங்க|சரி|உறுதி)[.!]*\s*$"),
)

_REJECT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\s*(no|nope|wrong|incorrect|nahi|nhi|galat|cancel\s+request)[.!]*\s*$", re.I),
    re.compile(r"^\s*(नहीं|गलत\s*है)[।.!]*\s*$"),
    re.compile(r"^\s*(இல்லை|தவறு)[.!]*\s*$"),
)

# Output guardrails: forbidden promises when brand forbids them.
_FORBIDDEN_REPLY_PROMISE_RE = re.compile(
    r"\b(we\s+will\s+(give|offer|provide)\s+(a\s+)?(discount|refund|free\s+delivery)|"
    r"\d+%\s*(off|discount)|guaranteed\s+refund|free\s+delivery\s+promised|"
    r"discount\s+applied|refund\s+approved)\b",
    re.I,
)

# Output guardrails: phrases asserting TMS action already succeeded.
_SUCCESS_CLAIM_RE = re.compile(
    r"\b(has\s+been\s+(scheduled|updated|cancelled|canceled|confirmed|marked\s+for\s+return)|"
    r"successfully\s+(scheduled|updated|sent|confirmed)|"
    r"payment\s+link\s+has\s+been\s+sent|"
    r"शेड्यूल\s*हो\s*गया|अपडेट\s*हो\s*गया|"
    r"உறுதிப்படுத்தப்பட்டது|புதுப்பிக்கப்பட்டது)\b",
    re.I,
)


def detect_language(text: str, preferred_language: str | None = None) -> str:
    """Detect language among {'ta', 'hi', 'hinglish', 'en'}."""
    if text:
        if _TAMIL_RE.search(text):
            return "ta"
        if _DEVANAGARI_RE.search(text):
            return "hi"
        tokens = set(re.findall(r"[a-z]+", text.lower()))
        if len(tokens & _HINGLISH_MARKERS) >= 1 and (
            len(tokens & _HINGLISH_MARKERS) >= 2
            or any(
                tok in tokens
                for tok in (
                    "kal", "parso", "subah", "dopahar", "shaam", "shyam", "bhejo", "bhejna",
                    "karo", "nahi", "nahin", "haan", "sahi", "galat", "paas", "pagal", "bekaar",
                    "accha", "jeeta", "chahiye", "wapas", "kardo", "theek", "dijiye", "dena",
                    "lunga", "lungi", "lena", "batao", "bhaiya", "bhai", "kya", "mein", "hoon",
                    "mujhe", "yeh",
                )
            )
        ):
            return "hinglish"
    if preferred_language in ("en", "hi", "hinglish", "ta"):
        return preferred_language
    return "en"


def detect_opt_out(text: str) -> bool:
    return any(p.search(text) for p in _OPT_OUT_PATTERNS)


def detect_prompt_injection(text: str) -> bool:
    return any(p.search(text) for p in _PROMPT_INJECTION_PATTERNS)


def detect_abuse(text: str) -> bool:
    return any(p.search(text) for p in _ABUSE_PATTERNS)


def detect_no_promise_demand(text: str) -> bool:
    return any(p.search(text) for p in _NO_PROMISE_PATTERNS)


def detect_off_topic(text: str) -> bool:
    return any(p.search(text) for p in _OFF_TOPIC_PATTERNS)


def detect_prepaid_intent(text: str) -> bool:
    return any(p.search(text) for p in _PREPAID_PATTERNS)


def detect_rto_intent(text: str) -> bool:
    return any(p.search(text) for p in _RTO_PATTERNS)


def detect_address_intent(text: str) -> bool:
    return any(p.search(text) for p in _ADDRESS_INTENT_PATTERNS)


def detect_confirmation(text: str) -> bool:
    return any(p.search(text) for p in _CONFIRM_PATTERNS)


def detect_rejection(text: str) -> bool:
    return any(p.search(text) for p in _REJECT_PATTERNS)


_WEEKDAY_MAP = {
    "monday": 0, "mon": 0, "somwar": 0, "somvar": 0, "सोमवार": 0, "திங்கள்": 0,
    "tuesday": 1, "tue": 1, "tues": 1, "mangalwar": 1, "mangalvar": 1, "मंगलवार": 1, "செவ்வாய்": 1,
    "wednesday": 2, "wed": 2, "budhwar": 2, "budhvar": 2, "बुधवार": 2, "புதன்": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3, "guruwar": 3, "गुरुवार": 3, "வியாழன்": 3,
    "friday": 4, "fri": 4, "shukrawar": 4, "shukravar": 4, "शुक्रवार": 4, "வெள்ளி": 4,
    "saturday": 5, "sat": 5, "shaniwar": 5, "shanivar": 5, "शनिवार": 5, "சனி": 5,
    "sunday": 6, "sun": 6, "ravivar": 6, "ravivaar": 6, "itvaar": 6, "itwar": 6, "रविवार": 6, "इतवार": 6, "ஞாயிறு": 6,
}

_MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10,
    "nov": 11, "november": 11, "dec": 12, "december": 12,
}


def extract_schedule_fields(
    text: str,
    reference_date=None,
) -> tuple[int | None, str | None, bool]:
    """Extract (day_offset, slot, mentions_sunday) across en/hi/hinglish/ta.

    Resolves weekdays ('Thursday evening'), calendar dates ('24th December morning'),
    and clock hints ('after 5', '6 pm') relative to reference_date (default IST today).
    """
    from datetime import date as _date

    from app.core.scheduling import local_today

    ref: _date = reference_date or local_today("Asia/Kolkata")
    low = text.lower()
    mentions_sunday = bool(
        re.search(r"\b(sunday|sun|ravivar|ravivaar|itvaar|itwar)\b|(रविवार|इतवार|ஞாயிறு)", low)
    )

    day_offset: int | None = None
    # Check "day after tomorrow" / "parso" / "நாளை மறுநாள்" BEFORE "tomorrow" / "நாளை".
    if re.search(r"\b(day\s+after\s+tomorrow|parso|parson)\b|(परसों|நாளை\s*மறுநாள்)", low):
        day_offset = 2
    elif re.search(r"\b(tomorrow|tmrw|tmw|kal)\b|(कल|நாளை)", low):
        day_offset = 1
    elif re.search(r"\b(today|aaj)\b|(आज|இன்று)", low):
        day_offset = 0
    elif (m_in := re.search(r"\bin\s+(\d{1,2})\s+days?\b|\b(\d{1,2})\s+days?\s+later\b", low)):
        day_offset = int(m_in.group(1) or m_in.group(2))

    # Calendar dates: "24th December", "24 Dec", "December 24", "24/12", "2026-12-24".
    if day_offset is None:
        iso_m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", low)
        dmy_m = re.search(
            r"\b(\d{1,2})(?:st|nd|rd|th)?\s+"
            r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
            r"aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b",
            low,
        )
        mdy_m = re.search(
            r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
            r"aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+"
            r"(\d{1,2})(?:st|nd|rd|th)?\b",
            low,
        )
        slash_m = re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", low)
        target: _date | None = None
        try:
            if iso_m:
                target = _date(int(iso_m.group(1)), int(iso_m.group(2)), int(iso_m.group(3)))
            elif dmy_m:
                day_num, mon_num = int(dmy_m.group(1)), _MONTH_MAP[dmy_m.group(2)]
                year = ref.year + (1 if (mon_num, day_num) < (ref.month, ref.day) and (ref.month - mon_num) > 6 else 0)
                target = _date(year, mon_num, day_num)
            elif mdy_m:
                mon_num, day_num = _MONTH_MAP[mdy_m.group(1)], int(mdy_m.group(2))
                year = ref.year + (1 if (mon_num, day_num) < (ref.month, ref.day) and (ref.month - mon_num) > 6 else 0)
                target = _date(year, mon_num, day_num)
            elif slash_m:
                day_num, mon_num = int(slash_m.group(1)), int(slash_m.group(2))
                yr_raw = slash_m.group(3)
                year = int(yr_raw) if yr_raw and len(yr_raw) == 4 else (2000 + int(yr_raw) if yr_raw else ref.year)
                target = _date(year, mon_num, day_num)
        except ValueError:
            target = None
        if target is not None:
            day_offset = (target - ref).days
            if target.weekday() == 6:
                mentions_sunday = True

    # Weekdays: "Thursday evening", "next Monday", "शुक्रवार", "வியாழன்".
    if day_offset is None:
        for name, wd in _WEEKDAY_MAP.items():
            matched = (
                (name in text) if not name.isascii() else bool(re.search(rf"\b{name}\b", low))
            )
            if matched:
                if wd == 6:
                    mentions_sunday = True
                delta = (wd - ref.weekday()) % 7
                if delta == 0 and re.search(rf"\bnext\s+{name}\b", low):
                    delta = 7
                day_offset = delta
                break

    slot: str | None = None
    # Explicit named slots first.
    if re.search(r"\b(morning|subah)\b|(सुबह|காலை)", low):
        slot = "morning"
    elif re.search(r"\b(afternoon|dopahar|noon|midday)\b|(दोपहर|மதியம்)", low):
        slot = "afternoon"
    elif re.search(r"\b(evening|shaam|sham|shyam|night|tonight)\b|(शाम|மாலை)", low):
        slot = "evening"

    # Clock-hour hints ("after 5", "after 6 pm", "2 pm", "10 am", "before 12").
    if slot is None:
        hr_m = re.search(
            r"\b(?:(?:after|around|at|by|post|from)\s+)?(\d{1,2})(?::\d{2})?\s*(am|pm)\b"
            r"|\b(?:after|around|at|by|post|from)\s+(\d{1,2})(?::\d{2})?\b",
            low,
        )
        if hr_m:
            hour = int(hr_m.group(1) or hr_m.group(3))
            mer = hr_m.group(2)
            if mer == "am" or (mer is None and 7 <= hour <= 11):
                slot = "morning"
            elif (mer == "pm" and hour in (12, 1, 2, 3)) or (mer is None and hour in (12, 1, 2, 3)):
                slot = "afternoon"
            elif (mer == "pm" and 4 <= hour <= 11) or (mer is None and 4 <= hour <= 10):
                slot = "evening"
        elif re.search(r"\bbefore\s+(?:1[0-2]|[7-9])\b", low):
            slot = "morning"
        elif re.search(r"\bam\b", low):
            slot = "morning"
        elif re.search(r"\bpm\b", low):
            slot = "evening"

    return day_offset, slot, mentions_sunday


@dataclass(frozen=True)
class ExtractedAddress:
    line1: str | None = None
    landmark: str | None = None
    pincode: str | None = None


def extract_address_fields(text: str) -> ExtractedAddress:
    """Locally extract house/street line1, landmark, and pincode (including invalid 5-digit).

    Executed in backend memory BEFORE PII scrubbing so raw street lines are never sent to
    external LLMs while still allowing validation and TMS updates.
    """
    # Short confirmations/rejections are never address updates.
    if detect_confirmation(text) or detect_rejection(text):
        return ExtractedAddress()

    # Pincode candidate: look for explicit label first (allows catching truncated 5-digit pins).
    pin_match = re.search(
        r"(?i)(?:pin\s*code|pincode|\bpin\b|पिनकोड|பின்கோடு)\s*[:\-]?\s*(\d{4,7})\b",
        text,
    )
    pincode: str | None = None
    if pin_match:
        pincode = pin_match.group(1)
    else:
        # Standalone 6-digit or corrective reply ("Sorry, 411021 hai" / "மன்னிக்கவும், 641012").
        standalone_6 = re.search(r"(?<!\d)(\d{6})(?!\d)", text)
        if standalone_6:
            pincode = standalone_6.group(1)
        else:
            standalone_5 = re.search(r"(?<!\d)(\d{5})(?!\d)", text)
            if standalone_5:
                pincode = standalone_5.group(1)

    # Landmark extraction across all 4 languages (handles ", opp SBI bank, Pune 411001").
    landmark: str | None = None
    lm_patterns = (
        r"(?i)\blandmark\s*[:\-]?\s*([^,.\n;]+?)(?=[,.\n;]|$)",
        r"(?i)\b(?:near|opp\.?|opposite|behind|beside)\s+([^,.\n;]+?)(?=[,.\n;]|$)",
        r"(?i)([^,.\n;]+?)\s+(?:ke\s+paas|के\s+पास|அருகில்)",
    )
    for pat in lm_patterns:
        m = re.search(pat, text)
        if m:
            candidate = m.group(1).strip(" ,.;:-")
            if "," in candidate:
                # Keep only the final landmark segment when preceded by street clauses.
                candidate = candidate.split(",")[-1].strip(" ,.;:-")
            if len(candidate) >= 2:
                landmark = candidate
                break

    has_addr_context = bool(pincode or landmark or detect_address_intent(text))
    if not has_addr_context:
        return ExtractedAddress()

    # Line1 extraction: strip common lead-ins ("The address is wrong. It is ...", "Full address: ...").
    line1: str | None = None
    body = re.sub(
        r"(?i)^(?:.*?full\s+address\s*[:\-]\s*|"
        r".*?address\s+(?:is\s+)?(?:wrong|galat\s+hai)[.!,\s]*(?:it\s+is\s+)?|"
        r".*?ghar\s+ka\s+number\s+missing\s+tha[.!,\s]*|"
        r".*?पता\s*गलत\s*है[।.!,\s]*|"
        r".*?முகவரி\s*தவறு[.!,\s]*)",
        "",
        text,
    ).strip()

    # Cut before landmark / pincode segment.
    cut_patterns = (
        r"(?i),?\s*\blandmark\b.*$",
        r"(?i),?\s*\b(?:near|opp\.?|opposite|behind|beside)\b.*$",
        r"(?i),?\s*[^,]+?\s+(?:ke\s+paas|के\s+पास|அருகில்).*$",
        r"(?i),?\s*(?:pin\s*code|pincode|\bpin\b|पिनकोड|பின்கோடு).*$",
    )
    cleaned_line1 = body
    for pat in cut_patterns:
        cleaned_line1 = re.sub(pat, "", cleaned_line1)
    cleaned_line1 = cleaned_line1.strip(" ,.;:-")

    has_street_shape = bool(
        re.search(
            r"(?i)\b(?:flat|house|h\.?\s*no|plot|apt|apartment|sector|lane|cross|"
            r"colony|nagar|road|marg|enclave|extension|floor|block)\b|\b[a-z]-\d+\b",
            cleaned_line1,
        )
        or ("," in cleaned_line1 and re.search(r"\d", cleaned_line1))
    )
    if (
        len(cleaned_line1) >= 5
        and has_street_shape
        and not re.fullmatch(
            r"(?i)(?:sorry|माफ़ कीजिए|மன்னிக்கவும்|pin(?:code)?|ok|yes|no)?[\s,]*\d{4,7}[\s]*(?:hai|है)?",
            cleaned_line1,
        )
    ):
        line1 = cleaned_line1

    return ExtractedAddress(line1=line1, landmark=landmark, pincode=pincode)


def check_reply_policy(reply: str, *, action_confirmed: bool) -> list[str]:
    """Verify outgoing reply does not violate brand promise or confirmation policies."""
    violations: list[str] = []
    if _FORBIDDEN_REPLY_PROMISE_RE.search(reply):
        violations.append("FORBIDDEN_DISCOUNT_OR_REFUND_PROMISE")
    if not action_confirmed and _SUCCESS_CLAIM_RE.search(reply):
        violations.append("FALSE_SUCCESS_CONFIRMATION")
    return violations
