"""Conservative JSON recovery for structured NIM responses.

Only formatting-level changes are made locally. Incomplete/truncated content is
never synthetically closed; it may be sent to the separate model-repair path.
"""
from __future__ import annotations

import json
import re
from typing import Callable


def _candidate_objects(text: str):
    decoder = json.JSONDecoder()
    starts = []
    depth = 0
    in_string = False
    escaped = False
    for index, char in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            if depth == 0:
                starts.append(index)
            depth += 1
        elif char == "}" and depth:
            depth -= 1
    for index in starts:
        try:
            value, end = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            yield value, text[index:end]


def extract_valid_json(text: str, predicate: Callable[[dict], bool]) -> dict | None:
    """Return a single unambiguous complete top-level JSON object matching predicate."""
    matches = []
    for value, _raw in _candidate_objects(text):
        try:
            if predicate(value):
                matches.append(value)
        except Exception:
            continue
    return matches[0] if len(matches) == 1 else None


def sanitize_json_response(text: str, predicate: Callable[[dict], bool]) -> dict:
    """Strip wrappers and repair harmless punctuation; never fabricate missing data."""
    if not isinstance(text, str) or not text.strip():
        return {"status": "failed", "method": "empty_response", "text": ""}
    candidate = text.lstrip("\\ufeff").strip()
    candidate = re.sub(r"^\\s*```(?:json)?\\s*", "", candidate, flags=re.I)
    candidate = re.sub(r"\\s*```\\s*$", "", candidate)

    direct = extract_valid_json(candidate, predicate)
    if direct is not None:
        raw_matches = list(_candidate_objects(candidate))
        if len(raw_matches) == 1:
            return {"status": "recovered" if candidate != text.strip() else "valid",
                    "method": "wrapper_or_fence_removal" if candidate != text.strip() else "none",
                    "text": json.dumps(direct, ensure_ascii=False), "value": direct}

    punctuation_fixed = re.sub(r",\\s*([}\\]])", r"\\1", candidate)
    value = extract_valid_json(punctuation_fixed, predicate)
    if value is not None and len(list(_candidate_objects(punctuation_fixed))) == 1:
        return {"status": "recovered", "method": "trailing_comma_removal",
                "text": json.dumps(value, ensure_ascii=False), "value": value}

    return {"status": "failed", "method": "requires_model_repair", "text": candidate}
