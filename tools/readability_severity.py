"""Evidence-scoped readability severity reconciliation for OCR/DOM assessments."""
from __future__ import annotations
import re

READABILITY_CUES = (
    "small_body_text", "low_contrast_text", "dense_paragraphs",
    "recurring_readability_problem", "bottom_dark_text_legibility",
    "mobile_headline_clipping", "accessibility_widget_obstruction",
    "primary_content_substantially_unreadable",
    "prominent_content_readability_problem",
)
PROMINENT_SECTIONS = {"hero", "primary_navigation", "services", "main_content",
                      "main_contact", "primary_contact", "primary_action"}

def _tagged_sections(note: str) -> set[str]:
    """Read only explicit section tags; do not infer recurrence from duplicate screenshots."""
    match = re.search(r"affected sections?:\s*([^\n]+)", str(note or ""), re.IGNORECASE)
    if not match:
        return set()
    raw = match.group(1).split("Impact:", 1)[0].split("Primary content:", 1)[0]
    values = {re.sub(r"[^a-z_]+", "", part.strip().casefold())
              for part in raw.split(";") if part.strip()}
    return values.intersection(PROMINENT_SECTIONS)

def classify_readability_severity(cue_answers: dict, cue_evidence: dict | None = None) -> str:
    """Map readability findings to severity by explicit scope and user impact."""
    answers = {key: str((cue_answers or {}).get(key, "not_visible")).strip().casefold()
               for key in READABILITY_CUES}
    evidence = cue_evidence or {}
    positive = {key for key, value in answers.items() if value == "yes"}
    primary_note = str(evidence.get("primary_content_substantially_unreadable") or "")
    if ("primary_content_substantially_unreadable" in positive
        and "primary content:" in primary_note.casefold()
        and "impact:" in primary_note.casefold()):
        return "severe"
    recurring_note = str(evidence.get("recurring_readability_problem") or "")
    prominent_note = str(evidence.get("prominent_content_readability_problem") or "")
    if ("recurring_readability_problem" in positive
        and len(_tagged_sections(recurring_note)) >= 2):
        return "moderate"
    if ("prominent_content_readability_problem" in positive
        and len(_tagged_sections(prominent_note)) >= 1):
        return "moderate"
    if positive:
        return "minor"
    if any(value in {"not_visible", "uncertain", ""} for value in answers.values()):
        return "uncertain"
    return "none"
