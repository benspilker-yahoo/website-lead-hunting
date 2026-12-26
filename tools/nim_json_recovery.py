"""Conservative JSON recovery for structured NIM responses.

Only formatting-level changes are made locally. Incomplete/truncated content is
never synthetically closed; it may be sent to the separate model-repair path.
"""
from __future__ import annotations

import json
import re
from typing import Callable, Any


def _candidate_objects(text: str):
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            value, end = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            yield value, text[index:end]


def extract_valid_json(text: str, predicate: Callable[[dict], bool]) -> dict | None:
    """Return a single unambiguous complete JSON object matching predicate."""
    matches = []
    for value, _raw in _candidate_objects(text):
        try:
            if predicate(value):
                matches.append(value)
        except Exception:
            continue
    if len(matches) == 1:
        return matches[0]
    return None


def sanitize_json_response(text: str, predicate: Callable[[dict], bool]) -> dict:
    """Strip wrappers and repair harmless punctuation; never fabricate missing data."""
    if not isinstance(text, str) or not text.strip():
        return {"status": "failed", "method": "empty_response", "text": ""}
    candidate = text.lstrip("\ufeff").strip()
    candidate = re.sub(r"^\s*```(?:json)?\s*", "", candidate, flags=re.I)
    candidate = re.sub(r"\s*```\s*$", "", candidate)

    direct = extract_valid_json(candidate, predicate)
    if direct is not None:
        # If the raw response contains exactly one valid object, extraction is
        # safe even when harmless prose or a Markdown fence surrounds it.
        raw_matches = list(_candidate_objects(candidate))
        if len(raw_matches) == 1:
            return {"status": "recovered" if candidate != text.strip() else "valid",
                    "method": "wrapper_or_fence_removal" if candidate != text.strip() else "none",
                    "text": json.dumps(direct, ensure_ascii=False), "value": direct}

    # A trailing comma immediately before a closing delimiter is a syntax-only fix.
    punctuation_fixed = re.sub(r",\s*([}\]])", r"\1", candidate)
    value = extract_valid_json(punctuation_fixed, predicate)
    if value is not None and len(list(_candidate_objects(punctuation_fixed))) == 1:
        return {"status": "recovered", "method": "trailing_comma_removal",
                "text": json.dumps(value, ensure_ascii=False), "value": value}

    return {"status": "failed", "method": "requires_model_repair", "text": candidate}
