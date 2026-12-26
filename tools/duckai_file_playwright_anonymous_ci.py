#!/usr/bin/env python3
"""Stage-capable Playwright runner for Duck.ai guest browser execution."""

from __future__ import annotations

import argparse
import importlib
import json
import subprocess
import sys
from pathlib import Path

from playwright_runner.chunk_orchestrator import run_chunk_plan
from playwright_runner.diagnostics import enable_network_logging, save_failure_diagnostics
from playwright_runner.prompt_contracts import build_prompt_text, extract_json_payload
from playwright_runner.recovery import refresh_chat, start_new_chat_if_available
from playwright_runner.stage_runner import run_stage_once, write_stage_outputs
from visual_factor_scoring import ASSESSMENT_VERSION, mobile_content_overflow_audit


DUCKAI_V28_RUBRIC = """Website opportunity rubric v28. Assess only supplied screenshots and source-backed audit. Cite screenshot filename or audit field, page area, and concrete user effect. Unseen evidence is unknown, not a clean finding; keep visual and audit evidence distinct.

Assess seven factors: Hero imagery, Image quality, Design freshness, Readability, Layout and mobile use, Broken images, Interactions. For each choose assessed (none/minor/moderate/severe), not_applicable where allowed, or uncertain. Python calculates points and bands; do not estimate or report a score.

Severity: none = no meaningful problem in shown evidence; minor = isolated/cosmetic or low impact; moderate = clear weakness in a prominent area or repeated weakness with meaningful user impact; severe = pervasive problem substantially harming trust, readability, navigation, mobile use, or a key task. Judge each issue once; count separate causes only when they have distinct effects.

Cues: freshness—dated typography, controls/graphics, rigid layout, promotional treatment, dense composition, or dated gallery framing; one isolated detail or palette preference is not enough. Readability—judge actual legibility. Minor: text remains readable but needs modest extra effort in a limited area. Moderate: important text is materially difficult to read across at least two distinct substantial page areas; name them as `Affected areas: <area>; <area>; Impact: <concrete effect>`. The same text block appearing in desktop and mobile views is one area. Small/gray text or long paragraphs that remain readable are minor. Severe: named key text or control labels are practically unreadable or obscured; cite them as `Affected text: <text>; Impact: <concrete effect>`. Mobile/layout—clipped or overlapped content, horizontal overflow, obstructed navigation/CTA, or blocked tasks; sticky headers and minor alignment alone are not failures. Hero/images—whether a meaningful image leads the page and whether imagery is relevant, clear, and well cropped; empty space alone is not a media failure. Broken images—only visible customer-facing failures or source-backed failed assets, not transient/unattributed requests or raw counts alone. Interactions—tested customer-facing controls only; probe errors are inconclusive.

Do not infer problems from filenames, dates alone, or taste. A prominent video counts as hero media. A flat-color text banner is not image-led. A visible hero can be assessed even if an automated detector is uncertain. If screenshot_fallback_allowed is true, judge broken images only from visible evidence and state the coverage limit. Use not_applicable for interactions when no safe control is available; use uncertain only when required evidence is genuinely insufficient."""

DUCKAI_FINAL_INSTRUCTIONS = """Use rubric v28 and every context fragment with the attached screenshots. Combine fragments without dropping evidence; concatenate repeated JSON arrays in order. This is a diagnostic gap analysis only: do not calculate or report numeric points, a score, a band, or an overall verdict.

First line: `Confidence: low|medium|high`. Then one line for each factor in this exact order: Design freshness, Readability, Layout and mobile use, Hero imagery, Image quality, Broken images, Interactions. For each factor include: state/severity; specific observation and user impact; exact screenshot filename(s) and page area or exact audit field; factor-level confidence; and what evidence is still missing. Use this format: `Factor: assessed (none|minor|moderate|severe) — Observation: ...; Impact: ...; Screenshot refs: ...; Confidence: low|medium|high; Missing evidence: ...; Source=screenshots|script_audit|screenshots_and_script_audit`. For uncertain or not_applicable factors, explain why and name the missing evidence. Never claim interactions were tested; screenshots alone do not prove functionality.

Finish with one concise observation each for Desktop top observations, Desktop full-page observations, Mobile top observations, and Mobile full-page observations; then Major issues, Positive signals, and Limitations. Tie every claim to supplied evidence and cite exact filenames. Distinguish visual observations from supplied automated audit facts. Do not adopt the prior score or reviewer conclusions automatically."""

# Duck.ai accepts up to 4,500 characters per message; retain a small margin.
DUCKAI_MAX_MESSAGE_CHARS = 4480

DUCKAI_SINGLE_MESSAGE_RUBRIC = """Review the attached screenshots and candidate audit for redesign opportunity. Use visible or source-backed evidence only. Cite screenshot filename or audit field, page area, and user effect; separate visual and audit evidence. Unseen is unknown. Do not infer issues from filenames, dates alone, or taste.

Assess these factors in order: Hero imagery, Image quality, Design freshness, Readability, Layout and mobile use, Broken images, Interactions. Choose assessed (none|minor|moderate|severe), uncertain only when evidence is genuinely insufficient, or not_applicable where allowed. Count each issue once; separate causes only for distinct effects. Severity: none=no meaningful issue; minor=isolated/cosmetic/low impact; moderate=clear prominent or repeated weakness with meaningful impact; severe=pervasive harm to trust, readability, navigation, mobile use, or a key task.

Cues: Hero imagery—meaningful lead image/video, relevance, clarity, crop; whitespace alone is not failure and a flat-color banner is not image-led. Image quality—relevance, clarity, crop. Freshness—dated typography, controls/graphics, rigid layout, promotional treatment, dense composition, dated gallery framing; one detail or palette preference alone is insufficient. Readability—judge legibility: minor text stays readable with modest effort in a limited area; moderate important text is materially hard across two distinct substantial areas (name both and impact); the same block across desktop/mobile is one area; small/gray text and long readable paragraphs are minor; severe names key text/control labels practically unreadable or obscured. Layout/mobile—clipping, overlap, horizontal overflow, obstructed navigation/CTA, or blocked tasks; sticky headers/minor alignment alone are not failures. Broken images—visible customer-facing or source-backed failures, not transient/unattributed requests or raw counts alone. With screenshot fallback, use visible evidence and state coverage limits. Interactions—tested customer controls only; probe errors are inconclusive; not_applicable if no safe control exists.

Use sources by factor: Hero imagery=screenshots or screenshots_and_script_audit; Image quality, Design freshness, Readability, Layout and mobile use=screenshots (user_observation also allowed when supplied); Broken images and Interactions=script_audit or screenshots_and_script_audit when screenshot fallback supports an image finding.

Return concise evidence only; no numeric score, band, or verdict. First line `Confidence: low|medium|high`. Then Desktop top observations, Desktop mid observations, Mobile top observations, Mobile mid observations, Major issues, Positive signals, Limitations. End with one line per factor in the listed order: `Factor: assessed (none|minor|moderate|severe) — evidence and impact. Source=screenshots|script_audit|screenshots_and_script_audit`, or `Factor: uncertain — reason. Source=...`, or allowed `not_applicable`. Tie claims to evidence."""


def compact_single_message_context(context: dict) -> str:
    """Serialize concise site and audit evidence without duplicate screenshot maps."""
    compact = compact_candidate_context(context)
    images = []
    for item in compact.get("images") or []:
        filename = item.get("filename")
        covers = item.get("covers") or []
        if filename:
            if covers and covers != [filename]:
                images.append(f"{filename} covers {', '.join(covers)}")
            else:
                images.append(filename)
    audit = compact.get("audit") or {}
    single_audit = []
    availability = audit.get("availability") or {}
    if availability:
        single_audit.append(
            "availability=" + "; ".join(str(availability[key]) for key in ("status", "evidence") if availability.get(key))
        )
    hero = audit.get("hero") or {}
    if hero:
        hero_views = []
        for viewport in ("desktop", "mobile"):
            view = hero.get(viewport) or {}
            if view:
                details = [view.get("status"), view.get("headline"), view.get("prominent_media_count")]
                hero_views.append(f"{viewport}=" + "/".join(str(item) for item in details if item is not None))
        single_audit.append("hero=" + ";".join([str(hero.get("status"))] + hero_views))
    broken = audit.get("broken_images") or {}
    if broken:
        values = [f"status={broken.get('status')}"]
        for key, label in (("failed_image_count", "failed"), ("reported_failed_image_count", "reported_failed"), ("unresolved_image_count", "unresolved")):
            if broken.get(key) is not None:
                values.append(f"{label}={broken[key]}")
        single_audit.append("broken_images " + ",".join(values))
    copyright = audit.get("copyright") or {}
    if copyright:
        values = [f"status={copyright.get('status')}"] if copyright.get("status") else []
        if copyright.get("displayed_years") is not None:
            values.append(f"years={copyright['displayed_years']}")
        if copyright.get("current_year") is not None:
            values.append(f"current={copyright['current_year']}")
        single_audit.append("copyright " + ",".join(values))
    responsive = audit.get("responsive_nav") or {}
    if responsive:
        values = [f"status={responsive.get('status')}"] if responsive.get("status") else []
        if responsive.get("viewports_tested") is not None:
            values.append(f"widths={responsive['viewports_tested']}")
        if responsive.get("confirmed_overlap_count") is not None:
            values.append(f"overlaps={responsive['confirmed_overlap_count']}")
        if responsive.get("findings"):
            values.append(f"findings={responsive['findings']}")
        single_audit.append("responsive_nav " + ",".join(values))
    mobile_nav = audit.get("mobile_nav") or {}
    if mobile_nav:
        viewport = mobile_nav.get("viewport") or {}
        viewport_text = f"{viewport['width']}x{viewport['height']}" if viewport.get("width") and viewport.get("height") else viewport
        single_audit.append(
            f"mobile_nav status={mobile_nav.get('status')}; viewport={viewport_text}; evidence={mobile_nav.get('evidence')}"
        )
    overflow = audit.get("mobile_overflow") or {}
    if overflow:
        values = [f"status={overflow.get('status')}"] if overflow.get("status") else []
        if overflow.get("high_floor_qualified") is not None:
            values.append(f"high_floor={str(overflow['high_floor_qualified']).lower()}")
        if overflow.get("viewport_width") is not None:
            values.append(f"width={overflow['viewport_width']}")
        if overflow.get("evidence"):
            values.append(f"evidence={overflow['evidence']}")
        single_audit.append("mobile_overflow " + "; ".join(values))
    interactions = audit.get("interactions") or {}
    if interactions:
        probe = interactions.get("probe") or {}
        anchors = interactions.get("broken_same_page_anchors") or []
        values = [f"status={interactions.get('status')}"] if interactions.get("status") else []
        if anchors:
            values.append(f"broken_anchors={anchors}")
        if probe:
            values.append(
                "probe=" + "/".join(str(probe[key]) for key in ("status", "available_count", "tested_count") if probe.get(key) is not None)
            )
        single_audit.append("interactions " + "; ".join(values))
    fields = {
        "site": compact.get("business"),
        "url": compact.get("url"),
        "title": compact.get("title") if compact.get("title") != compact.get("business") else None,
        "screenshots": images,
        "capture_limits": compact.get("limitations"),
        "user_observation": compact.get("user_note"),
        "audit": single_audit,
    }
    fields = {key: value for key, value in fields.items() if value not in (None, "", [], {})}
    return json.dumps(fields, ensure_ascii=False, separators=(",", ":"))


def build_duckai_single_message_prompt(context: dict, max_chars: int = DUCKAI_MAX_MESSAGE_CHARS) -> str:
    """Build the Duck.ai v28 evidence/rubric in one message and enforce its cap."""
    context_text = compact_single_message_context(context)
    prompt = f"{DUCKAI_SINGLE_MESSAGE_RUBRIC}\n\nCandidate evidence (automated fields are not visually verified):\n{context_text}"
    if len(prompt) > max_chars:
        raise ValueError(
            f"Condensed single-message prompt is {len(prompt)} characters; limit is {max_chars}. "
            "Reduce optional candidate audit context before sending."
        )
    return prompt


def _wrapped_fragment(path: tuple[str, ...], value) -> dict:
    fragment = value
    for key in reversed(path):
        fragment = {key: fragment}
    return fragment


def _pack_context_mapping(mapping: dict, path: tuple[str, ...], max_chars: int) -> list[dict]:
    """Split a mapping into lossless JSON fragments that fit one Duck.ai message."""
    fragments = []
    current = {}

    def flush():
        nonlocal current
        if current:
            fragments.append(_wrapped_fragment(path, current))
            current = {}

    def size(value_path: tuple[str, ...], value) -> int:
        return len(json.dumps(_wrapped_fragment(value_path, value), ensure_ascii=False, separators=(",", ":")))

    for key, value in mapping.items():
        candidate = {**current, key: value}
        if size(path, candidate) <= max_chars:
            current = candidate
            continue

        flush()
        if size(path + (key,), value) <= max_chars:
            current = {key: value}
            continue

        if isinstance(value, dict):
            fragments.extend(_pack_context_mapping(value, path + (key,), max_chars))
            continue

        if isinstance(value, list):
            batch = []
            for item in value:
                if size(path + (key,), batch + [item]) <= max_chars:
                    batch.append(item)
                    continue
                if not batch:
                    raise ValueError(f"Duck.ai context item at {'.'.join(path + (key,))} exceeds the per-message limit.")
                fragments.append(_wrapped_fragment(path + (key,), batch))
                batch = [item]
                if size(path + (key,), batch) > max_chars:
                    raise ValueError(f"Duck.ai context item at {'.'.join(path + (key,))} exceeds the per-message limit.")
            if batch:
                fragments.append(_wrapped_fragment(path + (key,), batch))
            continue

        raise ValueError(f"Duck.ai context field at {'.'.join(path + (key,))} exceeds the per-message limit.")

    flush()
    return fragments


def build_duckai_assessment_messages(context: dict) -> list[tuple[str, str]]:
    """Build a rubric turn, bounded context turns, and a final scoring turn."""
    final_reserve = len(DUCKAI_FINAL_INSTRUCTIONS) + 180
    context_limit = DUCKAI_MAX_MESSAGE_CHARS - final_reserve
    if context_limit <= 0:
        raise ValueError("Duck.ai final scorecard instructions leave no room for candidate context.")

    context_parts = []
    candidate_fields = {key: value for key, value in context.items() if key != "audit"}
    if candidate_fields:
        context_parts.extend(
            ("candidate details", fragment)
            for fragment in _pack_context_mapping(candidate_fields, ("candidate",), context_limit)
        )
    audit = context.get("audit")
    if isinstance(audit, dict) and audit:
        context_parts.extend(
            ("script audit", fragment)
            for fragment in _pack_context_mapping(audit, ("audit",), context_limit)
        )
    if not context_parts:
        context_parts.append(("candidate context", {"candidate": {}}))

    total = len(context_parts) + 1
    rubric_message = (
        f"Assessment message 1/{total}. Read and retain this rubric for the following context and scoring messages. "
        f"Do not assess a site yet. Reply exactly: ACK 1/{total}\n\n"
        + DUCKAI_V28_RUBRIC
    )
    messages = [("rubric", rubric_message)]
    for index, (label, fragment) in enumerate(context_parts, start=2):
        context_body = (
            f"Candidate {label} fragment (automated fields are not visually verified):\n"
            + json.dumps(fragment, ensure_ascii=False, separators=(",", ":"))
        )
        if index == total:
            message = "\n\n".join((DUCKAI_FINAL_INSTRUCTIONS, context_body)).strip()
        else:
            message = (
                f"Assessment message {index}/{total}. Retain this context fragment and combine it with every other fragment. "
                f"If a JSON array appears in multiple fragments, concatenate its items in order. Reply exactly: ACK {index}/{total}\n\n"
                + context_body
            )
        messages.append((label, message))
    return messages


def compact_candidate_context(context: dict) -> dict:
    """Keep only evidence the reviewer needs for the bounded Duck.ai payload."""
    audit = context.get("script_audit") or {}

    def pick(mapping, keys):
        if not isinstance(mapping, dict):
            return {}
        return {key: mapping[key] for key in keys if key in mapping and mapping[key] not in (None, "", [], {})}

    compact_audit = {
        "availability": pick(audit.get("site_availability"), ("status", "source", "evidence")),
        "signals": pick(audit.get("signals"), ("no_https",)),
        "hero": {
            "status": (audit.get("hero_media") or {}).get("status"),
            "desktop": pick((audit.get("hero_media") or {}).get("desktop"), ("status", "headline", "prominent_media_count")),
            "mobile": pick((audit.get("hero_media") or {}).get("mobile"), ("status", "headline", "prominent_media_count")),
        },
        "broken_images": pick(audit.get("broken_images"),
                              ("status", "failed_image_count", "reported_failed_image_count", "unresolved_image_count", "images", "unresolved_images")),
        "copyright": pick(audit.get("copyright_footer_signal"),
                           ("status", "displayed_years", "older_years", "current_year")),
        "responsive_nav": pick(audit.get("responsive_navigation_audit"),
                                ("status", "viewports_tested", "confirmed_overlap_count", "findings")),
        "mobile_nav": pick(audit.get("mobile_navigation_audit"),
                            ("status", "viewport", "evidence")),
        "mobile_overflow": mobile_content_overflow_audit(audit),
    }
    links = audit.get("broken_links_and_interactions") or {}
    interactions = links.get("interactions") or {}
    compact_audit["interactions"] = {
        **pick(links, ("status", "broken_internal_links", "broken_same_page_anchors")),
        "probe": pick(interactions, ("status", "available_count", "tested_count", "findings")),
    }
    images = context.get("upload_images") or []
    compact_images = [pick(item, ("filename", "covers")) for item in images]
    compact_screenshots = [
        pick(item, ("viewport", "view", "filename", "source_capture_view", "capture_status"))
        for item in (context.get("screenshots") or [])
    ]
    return {
        "id": context.get("candidate_id"),
        "business": context.get("business_name"),
        "url": context.get("website_url"),
        "title": context.get("site_title"),
        "images": compact_images,
        "screenshots": compact_screenshots,
        "limitations": context.get("capture_limitations") or [],
        "user_note": context.get("user_reported_observation"),
        "audit": compact_audit,
    }


def ensure_package(module_name: str, pip_name: str | None = None):
    target = pip_name or module_name.split(".")[0]
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", target])
        return importlib.import_module(module_name)


def ensure_browser_installed() -> None:
    subprocess.check_call([sys.executable, "-m", "playwright", "install", "chromium"])


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a named Playwright stage against Duck.ai as guest.")
    parser.add_argument("--stage-name", default="generic")
    parser.add_argument("--input-file", required=True)
    parser.add_argument("--instructions-file")
    parser.add_argument("--context-file")
    parser.add_argument("--output-file", required=True)
    parser.add_argument("--parsed-output-file")
    parser.add_argument("--metadata-output-file")
    parser.add_argument("--expect-json", action="store_true")
    parser.add_argument("--expect-factor-scorecard", action="store_true")
    parser.add_argument("--expect-review-score", action="store_true")
    parser.add_argument("--fail-if-invalid-json", action="store_true")
    parser.add_argument("--response-mode", default="text", choices=["text", "markdown", "json"])
    parser.add_argument("--url", default="https://duck.ai/")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--timeout-ms", type=int, default=60000)
    parser.add_argument("--wait-seconds", type=int, default=60)
    parser.add_argument("--post-response-wait-seconds", type=int, default=10)
    parser.add_argument("--response-settle-seconds", type=int, default=8)
    parser.add_argument("--max-settle-wait-seconds", type=int, default=180)
    parser.add_argument("--user-data-dir", default=".playwright-duckai-profile")
    parser.add_argument("--omit-sections", default="")
    parser.add_argument("--start-new-chat", action="store_true")
    parser.add_argument("--refresh-before-send", action="store_true")
    parser.add_argument("--allow-retry", action="store_true")
    parser.add_argument("--refresh-before-retry", action="store_true")
    parser.add_argument("--no-response-followup", action="store_true",
                        help="Do not send a corrective follow-up after an empty or incomplete response")
    parser.add_argument("--network-log", action="store_true")
    parser.add_argument("--network-log-file", default="duckai_network.log")
    parser.add_argument("--error-screenshot", default="duckai_playwright_error.png")
    parser.add_argument("--success-screenshot", help="Save a full-page screenshot after a valid response")
    parser.add_argument("--image-file", action="append", help="Optional local image to attach to this one Duck.ai message; may be repeated")
    parser.add_argument("--chunks", type=int, default=3)
    parser.add_argument("--chunk-mode", choices=["none", "map_reduce", "finalize_on_last_chunk", "rubric_then_evidence", "legacy"], default="rubric_then_evidence")
    return parser.parse_args()


def run() -> int:
    args = parse_args()
    playwright_sync_api = ensure_package("playwright.sync_api")
    sync_playwright = playwright_sync_api.sync_playwright

    input_file = Path(args.input_file).expanduser().resolve()
    instructions_file = Path(args.instructions_file).expanduser().resolve() if args.instructions_file else None
    context_file = Path(args.context_file).expanduser().resolve() if args.context_file else None
    output_file = Path(args.output_file).expanduser().resolve()
    parsed_output_file = Path(args.parsed_output_file).expanduser().resolve() if args.parsed_output_file else None
    metadata_output_file = Path(args.metadata_output_file).expanduser().resolve() if args.metadata_output_file else None
    user_data_dir = Path(args.user_data_dir).expanduser().resolve()
    network_log_file = Path(args.network_log_file).expanduser().resolve()
    error_screenshot = Path(args.error_screenshot).expanduser().resolve() if args.error_screenshot else None
    success_screenshot = Path(args.success_screenshot).expanduser().resolve() if args.success_screenshot else None
    image_files = [Path(path).expanduser().resolve() for path in (args.image_file or [])]

    omit_sections = [s.strip() for s in args.omit_sections.split(",") if s.strip()]
    input_text, instructions_text = build_prompt_text(input_file, instructions_file=instructions_file, omit_sections=omit_sections)

    context_data = {}
    compact_context = {}
    if context_file is not None and context_file.exists():
        context_data = json.loads(context_file.read_text(encoding="utf-8"))
        compact_context = compact_candidate_context(context_data)
    assessment_messages = build_duckai_assessment_messages(compact_context)
    evidence_message = assessment_messages[-1][1]
    prompt_text = "\n\n".join((DUCKAI_V28_RUBRIC, evidence_message)).strip()
    instructions_text = DUCKAI_FINAL_INSTRUCTIONS
    image_manifest = [
        {"filename": path.name, "bytes": path.stat().st_size}
        for path in image_files
        if path.is_file()
    ]
    message_chars = [len(message) for _, message in assessment_messages]
    request_manifest = {
        "provider": "Duck.ai",
        "chunk_mode": args.chunk_mode,
        "message_count": len(assessment_messages),
        "message_chars": message_chars,
        "total_sent_user_chars": sum(message_chars),
        "max_sent_user_message_chars": max(message_chars, default=0),
        "source_context_chars": len(json.dumps(context_data, ensure_ascii=False, separators=(",", ":"))),
        "compact_context_chars": len(json.dumps(compact_context, ensure_ascii=False, separators=(",", ":"))),
        "context_chars_removed": max(
            0,
            len(json.dumps(context_data, ensure_ascii=False, separators=(",", ":")))
            - len(json.dumps(compact_context, ensure_ascii=False, separators=(",", ":"))),
        ),
        "image_count": len(image_manifest),
        "images": image_manifest,
    }
    manifest_path = output_file.parent / "request-manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(request_manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        "Duck.ai request size: "
        f"messages={len(assessment_messages)}, message_chars={message_chars}, "
        f"total_text_chars={sum(message_chars)}, images={len(image_manifest)}"
    )
    if args.chunk_mode == "rubric_then_evidence":
        for label, message in assessment_messages:
            if len(message) > DUCKAI_MAX_MESSAGE_CHARS:
                raise ValueError(
                    f"Duck.ai {label} message is {len(message)} characters; limit each message to "
                    f"{DUCKAI_MAX_MESSAGE_CHARS} characters."
                )
    elif len(prompt_text) > DUCKAI_MAX_MESSAGE_CHARS:
        raise ValueError(
            f"Duck.ai assessment prompt is {len(prompt_text)} characters; limit it to "
            f"{DUCKAI_MAX_MESSAGE_CHARS} to stay below Duck.ai's 4,500-character maximum."
        )

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(user_data_dir),
            headless=args.headless,
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = context.pages[0] if context.pages else context.new_page()
        try:
            enable_network_logging(page, network_log_file, enabled=args.network_log)
            page.goto(args.url, wait_until="domcontentloaded", timeout=args.timeout_ms)

            if args.refresh_before_send:
                refresh_chat(page, args.timeout_ms)

            started_new_chat = False
            if args.start_new_chat:
                started_new_chat = start_new_chat_if_available(page, args.timeout_ms)

            if args.chunk_mode == "rubric_then_evidence":
                if args.chunks < 3:
                    raise ValueError("rubric_then_evidence requires at least --chunks 3 for bounded context delivery.")
                if not image_files:
                    raise ValueError("rubric_then_evidence requires screenshot files.")
                acknowledgements = []
                response_text = ""
                run_metadata = {}
                # First establish the rubric and compact audit context in one
                # conversation. The final context fragment is held until the
                # final evidence turn so its instructions accompany the review.
                for index, (label, message) in enumerate(assessment_messages[:-1], start=1):
                    chunk_response, _ = run_stage_once(
                        page=page,
                        timeout_ms=args.timeout_ms,
                        prompt_text=message,
                        wait_seconds=args.wait_seconds,
                        post_response_wait_seconds=args.post_response_wait_seconds,
                        response_settle_seconds=args.response_settle_seconds,
                        max_settle_wait_seconds=args.max_settle_wait_seconds,
                        allow_retry=False,
                        stage_name=f"{args.stage_name}_{label.replace(' ', '_')}",
                        error_screenshot=error_screenshot,
                        image_files=[],
                        expect_review_score=False,
                        provider="Duck.ai",
                        allow_new_chat_fallback=False,
                        allow_response_followup=False,
                    )
                    expected_ack = f"ACK {index}/{len(assessment_messages)}"
                    if expected_ack not in chunk_response.upper():
                        raise RuntimeError(
                            f"Duck.ai did not acknowledge {label} in the same chat; "
                            "remaining context and screenshots were not sent."
                        )
                    acknowledgements.append(expected_ack)

                image_batches = [image_files[i:i + 3] for i in range(0, len(image_files), 3)]
                if any(len(batch) > 3 for batch in image_batches):
                    raise RuntimeError("Duck.ai image batch exceeded its three-image limit.")
                all_attachments = []
                for batch_index, batch in enumerate(image_batches, start=1):
                    is_final_batch = batch_index == len(image_batches)
                    if is_final_batch:
                        message = assessment_messages[-1][1]
                    else:
                        message = (
                            f"Evidence image batch {batch_index}/{len(image_batches)}. "
                            "Inspect and retain these screenshots as visual evidence for the Creative Stone review. "
                            "Do not provide findings yet. Reply exactly: "
                            f"ACK IMAGE {batch_index}/{len(image_batches)}."
                        )
                    batch_response, batch_metadata = run_stage_once(
                        page=page,
                        timeout_ms=args.timeout_ms,
                        prompt_text=message,
                        wait_seconds=args.wait_seconds,
                        post_response_wait_seconds=args.post_response_wait_seconds,
                        response_settle_seconds=args.response_settle_seconds,
                        max_settle_wait_seconds=args.max_settle_wait_seconds,
                        allow_retry=False,
                        stage_name=f"{args.stage_name}_evidence_batch_{batch_index}",
                        error_screenshot=error_screenshot,
                        image_files=batch,
                        expect_review_score=bool((args.expect_factor_scorecard or args.expect_review_score) and is_final_batch),
                        provider="Duck.ai",
                        allow_new_chat_fallback=False,
                        allow_response_followup=False,
                    )
                    all_attachments.extend(batch_metadata.get("image_attachments") or [])
                    if is_final_batch:
                        response_text, run_metadata = batch_response, batch_metadata
                    else:
                        expected_ack = f"ACK IMAGE {batch_index}/{len(image_batches)}"
                        if expected_ack not in batch_response.upper():
                            raise RuntimeError(
                                f"Duck.ai did not acknowledge screenshot batch {batch_index}; "
                                "the remaining screenshots were not sent."
                            )
                        acknowledgements.append(expected_ack)
                run_metadata["image_attachments"] = all_attachments
                run_metadata.update({
                    "chunk_mode": args.chunk_mode,
                    "context_chunks": len(assessment_messages),
                    "evidence_batches": len(image_batches),
                    "images_per_evidence_batch": 3,
                    "rubric_version": ASSESSMENT_VERSION,
                    "chunk_payload_chars": [len(message) for _, message in assessment_messages],
                    "total_chunked_payload_chars": sum(len(message) for _, message in assessment_messages),
                    "rubric_acknowledged": "ACK 1/" + str(len(assessment_messages)) in acknowledgements,
                    "context_acknowledgements": acknowledgements,
                    "evidence_image_count": len(image_files),
                    "page_refreshed": bool(args.refresh_before_send),
                    "thread_reused": True,
                    "new_chat_started": False,
                    **request_manifest,
                })
            elif args.chunk_mode != "none" and args.chunks > 1:
                response_text = run_chunk_plan(
                    page=page,
                    prompt_text=prompt_text,
                    instructions_text=instructions_text,
                    chunks=args.chunks,
                    mode=args.chunk_mode,
                    timeout_ms=args.timeout_ms,
                    wait_seconds=args.wait_seconds,
                    post_response_wait_seconds=args.post_response_wait_seconds,
                    response_settle_seconds=args.response_settle_seconds,
                    max_settle_wait_seconds=args.max_settle_wait_seconds,
                    image_files=image_files,
                    expect_review_score=bool(args.expect_factor_scorecard or args.expect_review_score),
                )
                run_metadata = {
                    "attempt": 1,
                    "retry_count": 0,
                    "used_retry": False,
                    "page_refreshed": bool(args.refresh_before_send),
                    "thread_reused": not started_new_chat,
                    "new_chat_started": started_new_chat,
                    "chunk_mode": args.chunk_mode,
                    "chunks": args.chunks,
                }
            else:
                response_text, run_metadata = run_stage_once(
                    page=page,
                    timeout_ms=args.timeout_ms,
                    prompt_text=prompt_text,
                    wait_seconds=args.wait_seconds,
                    post_response_wait_seconds=args.post_response_wait_seconds,
                    response_settle_seconds=args.response_settle_seconds,
                    max_settle_wait_seconds=args.max_settle_wait_seconds,
                    allow_retry=args.allow_retry,
                    refresh_before_retry=args.refresh_before_retry,
                    stage_name=args.stage_name,
                    error_screenshot=error_screenshot,
                    image_files=image_files,
                    expect_review_score=bool(args.expect_factor_scorecard or args.expect_review_score),
                    provider="Duck.ai",
                    allow_response_followup=not args.no_response_followup,
                )
                run_metadata["page_refreshed"] = bool(run_metadata.get("page_refreshed")) or bool(args.refresh_before_send)
                run_metadata["thread_reused"] = not started_new_chat
                run_metadata["new_chat_started"] = started_new_chat
            run_metadata["final_url"] = page.url

            if args.expect_json and args.fail_if_invalid_json and extract_json_payload(response_text) is None:
                raise RuntimeError(f"Stage {args.stage_name} expected valid JSON but did not receive it.")

            if success_screenshot is not None:
                success_screenshot.parent.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(success_screenshot), full_page=True, timeout=args.timeout_ms)
                try:
                    run_metadata["success_screenshot"] = success_screenshot.relative_to(Path.cwd()).as_posix()
                except ValueError:
                    run_metadata["success_screenshot"] = str(success_screenshot)

            write_stage_outputs(
                response_text=response_text,
                output_file=output_file,
                metadata_output_file=metadata_output_file,
                parsed_output_file=parsed_output_file,
                stage_name=args.stage_name,
                expect_json=bool(args.expect_json),
                run_metadata=run_metadata,
                response_mode=args.response_mode,
            )
        except Exception:
            save_failure_diagnostics(page, error_screenshot)
            raise
        finally:
            context.close()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except Exception as exc:
        msg = str(exc).lower()
        if "executable doesn't exist" in msg or "please run the following command to download new browsers" in msg:
            ensure_browser_installed()
            raise SystemExit(run())
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1)
