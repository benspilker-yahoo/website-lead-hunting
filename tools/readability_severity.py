"""Evidence-scoped readability severity reconciliation for OCR/DOM assessments."""
from __future__ import annotations

READABILITY_CUES = (
    "small_body_text",
    "low_contrast_text",
    "dense_paragraphs",
    "recurring_readability_problem",
    "bottom_dark_text_legibility",
    "mobile_headline_clipping",
    "accessibility_widget_obstruction",
    "primary_content_substantially_unreadable",
    "prominent_content_readability_problem",
)

def classify_readability_severity(cue_answers: dict) -> str:
    """Map observable readability findings to severity by scope and impact.

    A single footer/utility contrast issue is minor. Moderate requires explicit
    corroboration that important content is affected or that issues recur
    across prominent sections. Severe is reserved for primary content that is
    substantially unreadable. Unknown-only evidence remains uncertain.
    """
    answers = {key: str((cue_answers or {}).get(key, "not_visible")).strip().casefold()
               for key in READABILITY_CUES}
    positive = {key for key, value in answers.items() if value == "yes"}
    if "primary_content_substantially_unreadable" in positive:
        return "severe"
    if positive.intersection({"recurring_readability_problem",
                              "prominent_content_readability_problem"}):
        return "moderate"
    if positive:
        return "minor"
    if any(value in {"not_visible", "uncertain", ""} for value in answers.values()):
        return "uncertain"
    return "none"
