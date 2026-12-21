"""Reusable PII redaction service for customer names, phone numbers, and addresses.

Legal constraint from Dellivery pilot brief: no customer phone numbers or addresses
may appear in third-party AI logs or application logs.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

PHONE_PLACEHOLDER = "[PHONE_REDACTED]"
NAME_PLACEHOLDER = "[NAME_REDACTED]"
ADDRESS_PLACEHOLDER = "[ADDRESS_REDACTED]"

# Matches Indian mobile numbers with optional +91 / 91 / 0 prefix and separators.
# Carefully avoids matching 6-digit pincodes or long numeric IDs without phone structure.
_PHONE_PATTERN = re.compile(
    r"(?<!\w)(?:(?:\+91[\s\-]?|0?91[\s\-]?|0)?[6-9]\d{4}[\s\-]?\d{5}|"
    r"(?:\+91[\s\-]?)?[6-9]\d{2}[\s\-]\d{3}[\s\-]\d{4})(?!\w)"
)

# Heuristic for Indian street addresses in free text (flat, house, plot, sector, lane, road, etc.).
# Stops before ", pincode ..." so 6-digit serviceability pincodes are not swallowed when present.
_ADDRESS_TEXT_PATTERN = re.compile(
    r"(?i)\b(?:flat|house|h\.?\s*no\.?|plot|apt\.?|apartment|villa|block|bldg|building|"
    r"floor|door\s*no\.?|survey\s*no\.?)\s*[#:\-]?\s*[a-z0-9/\-]+"
    r"(?:,(?!\s*pin\s*code\b)\s*[^,.\n;]{2,60}){0,4}"
)

# Also catch "near <landmark>" or "<sector/lane/colony/nagar/marg>" fragments.
_LANDMARK_OR_LOCALITY_PATTERN = re.compile(
    r"(?i)(?:\b(?:near|opp\.?|opposite|behind|beside|ke\s+paas)\s+[a-z0-9 '&.\-]{2,40})|"
    r"(?:\b[a-z0-9/\-]{1,12}\s*,\s*(?:sector|lane|gali|street|road|colony|nagar|marg|"
    r"enclave|extension|extn|layout|phase|civil\s+lines|park)\b[^.\n;]{0,40})"
)

# Dict keys whose values are always redacted regardless of format.
_PHONE_KEYS = frozenset(
    {
        "phone",
        "phone_number",
        "mobile",
        "mobile_number",
        "customer_phone",
        "contact_number",
        "whatsapp",
        "telephone",
        "tel",
    }
)
_NAME_KEYS = frozenset(
    {
        "name",
        "customer_name",
        "recipient_name",
        "full_name",
        "first_name",
        "last_name",
        "contact_name",
    }
)
_ADDRESS_KEYS = frozenset(
    {
        "line1",
        "line2",
        "line_1",
        "line_2",
        "address_line1",
        "address_line2",
        "street",
        "street_address",
        "landmark",
        "house_no",
        "house_number",
        "full_address",
        "delivery_address",
    }
)
# Keys inside item objects whose "name" is a product SKU name rather than a person name.
_NON_PII_PARENT_KEYS = frozenset({"items", "products", "brand", "brands"})


class PIIRedactor:
    """Stateless-capable PII scrubber supporting known customer names and nested payloads."""

    def __init__(self, known_names: Iterable[str] | None = None) -> None:
        self._base_known_names = self._normalize_names(known_names)

    @staticmethod
    def _normalize_names(names: Iterable[str] | None) -> tuple[str, ...]:
        if not names:
            return ()
        cleaned = {n.strip() for n in names if isinstance(n, str) and len(n.strip()) >= 2}
        # Replace longest names first so full names match before single tokens.
        return tuple(sorted(cleaned, key=len, reverse=True))

    def _compile_name_patterns(self, extra_names: Iterable[str] | None) -> list[re.Pattern[str]]:
        combined = set(self._base_known_names)
        if extra_names:
            combined.update(self._normalize_names(extra_names))
        ordered = sorted(combined, key=len, reverse=True)
        return [re.compile(rf"(?i)(?<!\w){re.escape(name)}(?!\w)") for name in ordered]

    @staticmethod
    def _harvest_names(data: Any, *, parent_key: str | None = None) -> list[str]:
        found: list[str] = []
        if isinstance(data, Mapping):
            for key, value in data.items():
                key_l = str(key).lower()
                if (
                    key_l in _NAME_KEYS
                    and isinstance(value, str)
                    and len(value.strip()) >= 2
                    and parent_key not in _NON_PII_PARENT_KEYS
                ):
                    found.append(value.strip())
                else:
                    found.extend(PIIRedactor._harvest_names(value, parent_key=key_l))
        elif isinstance(data, (list, tuple)):
            for item in data:
                found.extend(PIIRedactor._harvest_names(item, parent_key=parent_key))
        return found

    def redact_text(
        self,
        text: str,
        *,
        known_names: Iterable[str] | None = None,
        redact_addresses: bool = True,
    ) -> str:
        """Redact phone numbers, known customer names, and street address patterns from text."""
        if not text:
            return text
        result = _PHONE_PATTERN.sub(PHONE_PLACEHOLDER, text)
        for pattern in self._compile_name_patterns(known_names):
            result = pattern.sub(NAME_PLACEHOLDER, result)
        if redact_addresses:
            result = _ADDRESS_TEXT_PATTERN.sub(ADDRESS_PLACEHOLDER, result)
            result = _LANDMARK_OR_LOCALITY_PATTERN.sub(ADDRESS_PLACEHOLDER, result)
        return result

    def redact_payload(
        self,
        data: Any,
        *,
        known_names: Iterable[str] | None = None,
        _parent_key: str | None = None,
        _harvested: bool = False,
    ) -> Any:
        """Recursively redact sensitive keys and text values in dicts/lists/tuples."""
        names = list(self._base_known_names)
        if known_names:
            names.extend(self._normalize_names(known_names))
        if not _harvested:
            names.extend(self._harvest_names(data, parent_key=_parent_key))

        if isinstance(data, Mapping):
            result: dict[str, Any] = {}
            for key, value in data.items():
                key_l = str(key).lower()
                if key_l in _PHONE_KEYS and value is not None:
                    result[str(key)] = PHONE_PLACEHOLDER
                elif (
                    key_l in _NAME_KEYS
                    and value is not None
                    and _parent_key not in _NON_PII_PARENT_KEYS
                ):
                    result[str(key)] = NAME_PLACEHOLDER
                elif key_l in _ADDRESS_KEYS and value is not None:
                    result[str(key)] = ADDRESS_PLACEHOLDER
                elif key_l == "address" and isinstance(value, str):
                    result[str(key)] = ADDRESS_PLACEHOLDER
                else:
                    result[str(key)] = self.redact_payload(
                        value,
                        known_names=names,
                        _parent_key=key_l,
                        _harvested=True,
                    )
            return result

        if isinstance(data, list):
            return [
                self.redact_payload(
                    item,
                    known_names=names,
                    _parent_key=_parent_key,
                    _harvested=True,
                )
                for item in data
            ]

        if isinstance(data, tuple):
            return tuple(
                self.redact_payload(
                    item,
                    known_names=names,
                    _parent_key=_parent_key,
                    _harvested=True,
                )
                for item in data
            )

        if isinstance(data, str):
            return self.redact_text(data, known_names=names)

        return data

    def redact_customer_context(
        self,
        *,
        name: str | None = None,
        phone: str | None = None,
        address_line1: str | None = None,
        landmark: str | None = None,
        text: str = "",
    ) -> str:
        """Scrub a message using explicit customer record fields."""
        extra_names: Sequence[str] = (name,) if name else ()
        scrubbed = text
        if phone:
            digits = "".join(ch for ch in phone if ch.isdigit())
            if len(digits) >= 10:
                tail = digits[-10:]
                scrubbed = re.sub(
                    rf"(?:\+91[\s\-]?|91[\s\-]?|0)?{re.escape(tail[:5])}[\s\-]?{re.escape(tail[5:])}",
                    PHONE_PLACEHOLDER,
                    scrubbed,
                )
            scrubbed = scrubbed.replace(phone, PHONE_PLACEHOLDER)
        if address_line1 and len(address_line1.strip()) >= 4:
            scrubbed = re.sub(
                re.escape(address_line1.strip()),
                ADDRESS_PLACEHOLDER,
                scrubbed,
                flags=re.IGNORECASE,
            )
        if landmark and len(landmark.strip()) >= 3:
            scrubbed = re.sub(
                re.escape(landmark.strip()),
                ADDRESS_PLACEHOLDER,
                scrubbed,
                flags=re.IGNORECASE,
            )
        return self.redact_text(scrubbed, known_names=extra_names)


default_pii_redactor = PIIRedactor()
