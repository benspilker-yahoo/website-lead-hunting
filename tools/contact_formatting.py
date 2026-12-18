"""Canonical formatting for North American business contact phone numbers."""
from __future__ import annotations

import re
from urllib.parse import unquote


_PHONE_CANDIDATE_RE = re.compile(
    r"(?<!\d)(?:\+?1[\s().-]*)?\(?\d{3}\)?[\s().-]*\d{3}[\s.-]*\d{4}"
    r"(?:\s*(?:ext(?:ension)?\.?|x|#)\s*\d{1,6})?(?!\d)",
    re.IGNORECASE,
)
_EXTENSION_RE = re.compile(r"(?:ext(?:ension)?\.?|x|#)\s*[:.]?\s*(\d{1,6})\s*$", re.IGNORECASE)
_TEL_EXTENSION_RE = re.compile(r";\s*ext(?:ension)?\s*=?\s*(\d{1,6})", re.IGNORECASE)


def normalize_phone(value: str | None) -> str:
    """Format a US/Canada number as ``(###) ###-####`` and drop a leading +1.

    Dots, spaces, hyphens, and missing opening parentheses are accepted as
    input. A recognized extension is retained after the canonical base number.
    Unsupported or incomplete numbers return an empty string rather than an
    inconsistently formatted value.
    """
    text = unquote(str(value or "")).strip()
    if not text:
        return ""
    text = re.sub(r"^tel:", "", text, flags=re.IGNORECASE).split("?", 1)[0]
    tel_extension = _TEL_EXTENSION_RE.search(text)
    extension = tel_extension.group(1) if tel_extension else ""
    if tel_extension:
        text = text[:tel_extension.start()]

    match = _PHONE_CANDIDATE_RE.search(text)
    candidate = match.group(0) if match else text
    extension_match = _EXTENSION_RE.search(candidate)
    if extension_match:
        extension = extension_match.group(1)
        candidate = candidate[:extension_match.start()]

    digits = re.sub(r"\D", "", candidate)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) != 10:
        return ""

    formatted = f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return f"{formatted} ext. {extension}" if extension else formatted

_NAME_STOP_WORDS = {
    "about", "admin", "appointments", "billing", "bookings", "business", "call",
    "client", "company", "contact", "customer", "email", "estimate", "frontdesk",
    "hello", "help", "info", "inquiries", "mail", "manager", "message", "no",
    "noreply", "office", "orders", "owner", "privacy", "quote", "reception",
    "sales", "service", "services", "staff", "support", "team", "us", "webmaster",
}

_EMAIL_NAME_SEPARATOR_RE = re.compile(r"[._-]+")


def is_plausible_person_name(value: str) -> bool:
    """Accept two to four title-cased name tokens; reject common page/mailbox labels."""
    words = re.sub(r"\s+", " ", str(value or "")).strip().split()
    if not 2 <= len(words) <= 4:
        return False
    if any(word.casefold() in _NAME_STOP_WORDS for word in words):
        return False
    if any(not word[0].isupper() or not any(char.islower() for char in word) for word in words):
        return False
    return all(all(part and part.isalpha() for part in re.split(r"[-'’]", word)) for word in words)


def resolve_contact_name(direct_name: str | None, email: str | None) -> dict[str, str]:
    """Keep a plausible public name, infer only clear first.last-style emails, else use n/a."""
    direct = re.sub(r"\s+", " ", str(direct_name or "")).strip()
    if direct:
        name = direct.split(",", 1)[0].strip()
        if is_plausible_person_name(name):
            return {"value": direct, "source": "public_site", "confidence": "high"}

    local = str(email or "").strip().rsplit("@", 1)[0].split("+", 1)[0]
    words = _EMAIL_NAME_SEPARATOR_RE.split(local)
    if (2 <= len(words) <= 3 and
            all(word.isalpha() and len(word) >= 2 and word.casefold() not in _NAME_STOP_WORDS
                for word in words)):
        name = " ".join(word[:1].upper() + word[1:].lower() for word in words)
        if is_plausible_person_name(name):
            return {"value": f"{name} (inferred from email)", "source": "email_local_part",
                    "confidence": "low"}
    return {"value": "n/a", "source": "none", "confidence": "none"}
