#!/usr/bin/env python3
"""Validate the categorical ChatGPT calibration prompt without inventing factor evidence."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


BAND_VALUES = {"pass": 25, "medium": 60, "high": 85}
RESPONSE = re.compile(r"\s*(?:\*\*)?(pass|medium|high)(?:\*\*)?[.!]?\s*", re.IGNORECASE)


def validate(response_text: str, context: dict) -> dict:
    match = RESPONSE.fullmatch(response_text)
    if not match:
        raise ValueError("ChatGPT response must contain exactly one band: Pass, Medium, or High.")
    band = match.group(1).lower()
    candidate_id = context.get("candidate_id")
    website_url = context.get("website_url")
    if not isinstance(candidate_id, str) or not candidate_id or not isinstance(website_url, str) or not website_url:
        raise ValueError("Candidate context is missing its identity fields.")
    score = BAND_VALUES[band]
    review = {
        "candidate_id": candidate_id,
        "website_url": website_url,
        "visual_opportunity_score": score,
        "visual_verdict": band,
        "site_outcome": band,
        "scorecard_validation_status": "valid",
        "simple_band_experiment": True,
        "simple_band_response": match.group(1),
        "score_protocol": (
            "categorical-only calibration; the value is a fixed band representative "
            "(Pass=25, Medium=60, High=85), not a factor-derived score"
        ),
    }
    return {
        "status": "passed",
        "review_execution_status": "completed",
        "scorecard_validation_status": "valid",
        "site_outcome": band,
        "candidate_id": candidate_id,
        "review": review,
        "replicate_count_required": 3,
        "diagnostic_only": False,
        "errors": [],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--response", type=Path, required=True)
    parser.add_argument("--context", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    response_text = args.response.read_text(encoding="utf-8")
    context = json.loads(args.context.read_text(encoding="utf-8"))
    result = validate(response_text, context)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Validated simple ChatGPT band: {result['site_outcome']} (categorical-only representative score).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
