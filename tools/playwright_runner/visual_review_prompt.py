"""Exact-text deduplication for the experimental chunked ChatGPT review."""
from __future__ import annotations

import json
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


def compact_chatgpt_candidate_context(context: dict, mobile_overflow: dict | None = None) -> dict:
    """Keep rubric-relevant evidence while omitting bulky audit detail."""
    audit = context.get("script_audit") or {}

    def pick(mapping: dict | None, keys: tuple[str, ...]) -> dict:
        if not isinstance(mapping, dict):
            return {}
        return {
            key: mapping[key]
            for key in keys
            if key in mapping and mapping[key] not in (None, "", [], {})
        }

    def records(value, keys: tuple[str, ...]) -> list:
        if not isinstance(value, list):
            return value if value not in (None, "", {}, []) else []
        selected = []
        for item in value:
            if isinstance(item, dict):
                selected.append(pick(item, keys))
            else:
                selected.append(item)
        return selected

    hero = audit.get("hero_media") or {}
    compact_hero = {"status": hero.get("status")} if hero.get("status") else {}
    for viewport in ("desktop", "mobile"):
        view = hero.get(viewport) or {}
        compact_view = pick(view, ("status", "headline", "prominent_media_count"))
        candidates = records(
            view.get("media_candidates"),
            ("type", "document_y", "x", "width", "height", "viewport_area_percent", "loaded", "video_present", "url", "src"),
        )
        if candidates:
            compact_view["media_candidates"] = candidates
        if compact_view:
            compact_hero[viewport] = compact_view

    broken_images = pick(
        audit.get("broken_images"),
        ("status", "failed_image_count", "reported_failed_image_count", "unresolved_image_count", "screenshot_fallback_allowed"),
    )
    for key in ("images", "unresolved_images"):
        items = records(
            (audit.get("broken_images") or {}).get(key),
            ("url", "src", "alt", "status", "reason", "failure_reason", "request_failure", "http_status", "visibility", "evidence"),
        )
        if items:
            broken_images[key] = items

    http_resources = audit.get("http_links_and_resources") or {}
    compact_http = pick(http_resources, ("status", "http_link_count", "insecure_resource_count"))
    for key in ("http_links", "insecure_resources", "failed_image_resources"):
        items = records(
            http_resources.get(key),
            ("kind", "declared_url", "current_url", "final_url", "alt", "status", "redirected", "ends_on_https", "request_failure", "result", "evidence"),
        )
        if items:
            compact_http[key] = items

    responsive_nav = pick(
        audit.get("responsive_navigation_audit"),
        ("status", "viewports_tested", "confirmed_overlap_count", "findings"),
    )
    mobile_nav = pick(
        audit.get("mobile_navigation_audit"),
        ("status", "viewport", "evidence"),
    )
    links = audit.get("broken_links_and_interactions") or {}
    interactions = links.get("interactions") or {}
    compact_links = pick(links, ("status", "broken_internal_links", "broken_same_page_anchors"))
    compact_interactions = pick(interactions, ("status", "available_count", "tested_count", "findings"))
    if compact_interactions:
        compact_links["interactions"] = compact_interactions

    flow = audit.get("visual_page_flow") or {}
    compact_flow = {}
    for viewport in ("desktop", "mobile"):
        view = flow.get(viewport) or {}
        compact_view = pick(view, ("viewport", "meaningful_image_count", "first_content_image"))
        image = compact_view.get("first_content_image")
        if isinstance(image, dict):
            compact_view["first_content_image"] = pick(
                image, ("document_y", "x", "width", "height", "type", "alt", "frame_loaded", "viewport_transitions")
            )
        if compact_view:
            compact_flow[viewport] = compact_view

    compact_audit = {
        "site_availability": pick(audit.get("site_availability"), ("status", "source", "evidence")),
        "signals": pick(audit.get("signals"), ("no_https",)),
        "hero_media": compact_hero,
        "visual_page_flow": compact_flow,
        "http_links_and_resources": compact_http,
        "broken_images": broken_images,
        "copyright_footer_signal": pick(
            audit.get("copyright_footer_signal"), ("status", "displayed_years", "older_years", "current_year")
        ),
        "responsive_navigation_audit": responsive_nav,
        "mobile_navigation_audit": mobile_nav,
        "mobile_layout_overflow": mobile_overflow or {},
        "broken_links_and_interactions": compact_links,
    }
    compact_audit = {key: value for key, value in compact_audit.items() if value not in (None, "", [], {})}

    return {
        "candidate_id": context.get("candidate_id"),
        "business_name": context.get("business_name"),
        "website_url": context.get("website_url"),
        "site_title": context.get("site_title"),
        "script_audit": compact_audit,
        "user_reported_observation": context.get("user_reported_observation"),
        "capture_method": context.get("capture_method"),
        "capture_limitations": context.get("capture_limitations") or [],
        "supplemental_screenshots": [
            pick(item, ("viewport", "view", "source_capture_view", "filename", "capture_status"))
            for item in (context.get("supplemental_screenshots") or [])
            if isinstance(item, dict)
        ],
        "capture_coverage": context.get("capture_coverage") or {},
        "screenshots": [
            pick(item, ("viewport", "view", "source_capture_view", "filename", "capture_status"))
            for item in (context.get("screenshots") or [])
            if isinstance(item, dict)
        ],
        "upload_images": [
            pick(item, ("filename", "covers"))
            for item in (context.get("upload_images") or [])
            if isinstance(item, dict)
        ],
    }


def compact_json_text(value: dict) -> str:
    """Serialize review context compactly without dropping retained fields."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
