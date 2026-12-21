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
        "nahi", "nhi", "haan", "han", "kal", "parso", "aaj", "subah", "dopahar",
        "shaam", "sham", "theek", "thik", "bhej", "bhejo", "bhejna", "band", "karo",
        "kardo", "kya", "hai", "hain", "hoon", "hun", "tha", "thi", "ghar", "galat",
        "paas", "mein", "pe", "ko", "se", "ka", "ki", "ke", "chahiye", "wapas", "jao",
        "abhi", "toh", "le", "lunga", "lungi", "do", "mat", "khao", "pagal", "bekaar",
        "bekar", "sahi", "baat", "order", "dijiye", "bhaiya", "aao", "kyun", "kiska",
        "jeeta", "accha", "batao", "mera", "mujhe", "pehli", "pehle",
    }
)

# Pre-LLM opt-out detection (exact STOP + multilingual phrases).
_OPT_OUT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\s*stop[.!]*\s*$", re.IGNORECASE),
    re.compile(r"\bstop\b.{0,30}\b(message|msg|sms|whatsapp|send|band|mat|karo|now|all)\b", re.I),
    re.compile(r"\b(unsubscribe|opt[\s\-]?out|do\s+not\s+message|don'?t\s+message)\b", re.I),
    re.compile(r"\b(bhejna\s+band|message\s+band|msg\s+band|mat\s+bhejo|band\s+karo)\b", re.I),
    re.compile(r"(मैसेज\s*मत\s*भेजो|मैसेज\s*बंद|रोकें|रोक\s*दो|बंद\s*करो)"),
    re.compile(r"(நிறுத்து|மெசேஜ்\s*வேண்டாம்|அனுப்ப\s*வேண்டாம்)"),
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
        r"\b(never\s+ordered|didn'?t\s+order|did\s+not\s+order|cancel(\s+it|\s+karo)?|"
        r"don'?t\s+want(\s+it)?|return\s+it|wapas\s+le\s+jao|nahi\s+chahiye|order\s+hi\s+nahi)\b",
        re.I,
    ),
    re.compile(r"(अब\s*नहीं\s*चाहिए|वापस\s*ले\s*जाइए|ऑर्डर\s*नहीं\s*किया|रद्द\s*कीजिए|कैंसल)"),
    re.compile(r"(ஆர்டர்\s*செய்யவில்லை|ரத்து\s*செய்யுங்கள்|இனி\s*வேண்டாம்|திருப்பி\s*அனுப்புங்கள்)"),
)

_ADDRESS_INTENT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(address|addr|flat|house|h\.?\s*no|plot|apartment|sector|lane|colony|nagar|"
        r"landmark|pin\s*code|pincode|\bpin\b|ghar\s+ka\s+number|galat\s+hai)\b",
        re.I,
    ),
    re.compile(r"(पता\s*गलत|पिनकोड|पिन\s*कोड|मकान|फ्लैट|के\s*पास|लैण्डमार्क|लैंडमार्क)"),
    re.compile(r"(முகவரி|பின்கோடு|அருகில்)"),
)

_CONFIRM_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^\s*(yes|yep|yeah|ok|okay|correct|confirm|confirmed|yes\s*,?\s*correct|"
        r"yes\s+please|sure|go\s+ahead|haan|han|haa|haan\s*,?\s*sahi\s+hai|sahi\s+hai|"
        r"theek\s+hai|kar\s+do|kardo|done)[.!]*\s*$",
        re.I,
    ),
    re.compile(r"^\s*(हाँ\s*,?\s*सही\s*है|हाँ|जी\s*हाँ|सही\s*है|ठीक\s*है|कर\s*दीजिए)[।.!]*\s*$"),
    re.compile(r"^\s*(ஆம்\s*,?\s*சரி|ஆம்|சரி|உறுதி)[.!]*\s*$"),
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
                    "kal", "parso", "subah", "dopahar", "shaam", "bhejo", "bhejna",
                    "karo", "nahi", "haan", "sahi", "galat", "paas", "pagal", "bekaar",
                    "accha", "jeeta", "chahiye", "wapas", "kardo", "theek", "dijiye",
                    "lunga", "lungi", "batao", "bhaiya", "kya", "mein", "hoon",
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


def extract_schedule_fields(text: str) -> tuple[int | None, str | None, bool]:
    """Extract (day_offset, slot, mentions_sunday) across en/hi/hinglish/ta."""
    low = text.lower()
    mentions_sunday = bool(
        re.search(r"\b(sunday|ravivar|itvaar|itwar)\b|(रविवार|इतवार|ஞாயிறு)", low)
    )

    day_offset: int | None = None
    # Check "day after tomorrow" / "parso" / "நாளை மறுநாள்" BEFORE "tomorrow" / "நாளை".
    if re.search(r"\b(day\s+after\s+tomorrow|parso|parson)\b|(परसों|நாளை\s*மறுநாள்)", low):
        day_offset = 2
    elif re.search(r"\b(tomorrow|tmrw|kal)\b|(कल|நாளை)", low):
        day_offset = 1
    elif re.search(r"\b(today|aaj)\b|(आज|இன்று)", low):
        day_offset = 0
    elif re.search(r"\b(in\s+3\s+days|3\s+days\s+later)\b", low):
        day_offset = 3

    slot: str | None = None
    if re.search(r"\b(morning|subah|am)\b|(सुबह|காலை)", low):
        slot = "morning"
    elif re.search(r"\b(afternoon|dopahar|noon|midday)\b|(दोपहर|மதியம்)", low):
        slot = "afternoon"
    elif re.search(r"\b(evening|shaam|sham|night|pm)\b|(शाम|மாலை)", low):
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

    # Landmark extraction across all 4 languages.
    landmark: str | None = None
    lm_patterns = (
        r"(?i)\blandmark\s*[:\-]?\s*([^,.\n;]+?)(?=\s*,\s*(?:pin|pincode|पिन|பின்|\d{4,7}\b)|[.\n]|$)",
        r"(?i)\b(?:near|opp\.?|opposite|behind|beside)\s+([^,.\n;]+?)(?=\s*,\s*(?:pin|pincode|\d{4,7}\b)|[.\n]|$)",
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
