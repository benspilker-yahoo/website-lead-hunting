"""Exact-text deduplication for the experimental chunked ChatGPT review."""
from __future__ import annotations

import re


FINAL_CHUNK_DIRECTIVE = (
    "Now assess the site using all messages in this thread and the attached screenshots. "
    "Follow the supplied rubric and return its required scorecard only; do not provide a score or verdict."
)

SINGLE_MESSAGE_REVIEW_DIRECTIVE = (
    "Assess the site using the supplied context, rubric, and attached screenshots. "
    "Return the required labeled assessment only, with evidence and no score or verdict."
)

# These shorter statements repeat rules stated in more detail later in the
# same rubric. Keep the detailed factor-specific rule and drop only this
# summary copy when it is present.
REDUNDANT_RULE_SUMMARIES = (
    "A broken-image factor must be assessed or uncertain; it is never not_applicable. "
    "Two or more confirmed visible customer-image failures, or one prominent failed image, are severe.",
    "If script_audit.responsive_navigation_audit.status is confirmed_overlap, report the exact viewport, link, "
    "and overlapping control, assess layout_mobile as at least moderate, and Python enforces a 50-point Medium floor.",
    "A substantial first-view video is assumed to play: Python forces hero_imagery and image_quality to assessed/none (0), "
    "even if no frame decoded. Never call detected video absent or image_quality uncertain merely because still photos are not visible.",
    "A copyright date alone never determines design-freshness severity.",
    "After three independent reviews, Python applies a score floor of 75 when at least two reviews each confirm "
    "three distinct dated pattern families across at least two major page areas.",
)


def _normalized_sentence(sentence: str) -> str:
    return " ".join(sentence.split()).casefold()


def deduplicate_exact_sentences(text: str, seen: set[str] | None = None) -> tuple[str, int]:
    """Remove only repeated, complete sentences; preserve every unique character."""
    seen = seen if seen is not None else set()
    parts = re.split(r"(?<=[.!?])(\s+)", text)
    output: list[str] = []
    removed = 0
    index = 0
    while index < len(parts):
        sentence = parts[index]
        separator = parts[index + 1] if index + 1 < len(parts) else ""
        normalized = _normalized_sentence(sentence)
        is_complete = bool(sentence.strip()) and sentence.rstrip().endswith((".", "!", "?"))
        if is_complete and normalized in seen:
            removed += 1
        else:
            output.append(sentence)
            if is_complete:
                seen.add(normalized)
        output.append(separator)
        index += 2
    return "".join(output), removed


def build_chunked_review_payload(
    instructions_text: str,
    context_text: str,
    task_text: str,
) -> tuple[str, dict]:
    """Keep all evidence and unique rubric details; remove only repeated rules."""
    seen: set[str] = set()
    instructions, removed_instructions = deduplicate_exact_sentences(instructions_text, seen)
    removed_rule_summaries = []
    for repeated_rule in REDUNDANT_RULE_SUMMARIES:
        if repeated_rule in instructions:
            instructions = instructions.replace(repeated_rule, "", 1)
            removed_rule_summaries.append(repeated_rule)
    task, removed_task = deduplicate_exact_sentences(task_text, seen)
    # candidate-context.json is intentionally carried through verbatim: audit fields
    # can repeat for different checks while still representing distinct evidence.
    payload = "\n\n".join((
        instructions.strip(),
        "Structured context:\n" + context_text.strip(),
        task.strip(),
    ))
    return payload, {
        "deduplication_method": "exact_repeated_sentences_and_known_repeated_rule_summaries",
        "duplicate_sentences_removed": removed_instructions + removed_task,
        "duplicate_rule_summaries_removed": removed_rule_summaries,
        "instruction_chars_before_deduplication": len(instructions_text.strip()),
        "instruction_chars_after_deduplication": len(instructions.strip()),
        "context_chars_preserved": len(context_text.strip()),
        "task_chars_before_deduplication": len(task_text.strip()),
        "task_chars_after_deduplication": len(task.strip()),
    }
