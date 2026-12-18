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


DUCKAI_V26_RUBRIC = """Website opportunity assessment rubric: fixed-factors-v26.

Use only supplied screenshots and audit evidence; do not browse or infer unseen facts. Contact sheets map to filenames in context. Separate visual and audit findings; cite source and user impact. If a cue is not shown, call it not visible; missing evidence is not a clean finding.

Rate seven factors as assessed, not_applicable, or uncertain. Assessed factors need severity none/minor/moderate/severe and specific evidence. Python point maps (in that order): hero imagery, image quality, readability, layout/mobile, broken images = 0/5/25/50; design freshness = 0/5/50/60; interactions = 0/1/5/10. Do not total or choose a verdict.

Factor guidance:
- Hero imagery: meaningful first-view image/video and composition. Isolated weakness is minor; substantial absence or unusable hero severe. Python treats prominent first-view video as present and neutral for hero imagery/image quality. Confirmed absence of prominent first-view image/video/background gets a 45-point Python floor; do not double-count. When the top screenshot shows the hero, assess it even if automated hero_media is uncertain; that status describes the detector.
- Image quality: assess visible blur, pixelation, stretching, or poor crops; never infer from filenames/dimensions. One isolated weak image is minor, several prominent ones moderate, and poor imagery dominating hero/portfolio severe. Do not duplicate hero composition or dated styling.
- Design freshness: use concrete dated patterns in typography, effects, controls, spacing, icons, or repeated visual language; trend preference alone is not evidence. One limited detail is minor. Moderate/severe thresholds are below; areas are header/navigation, hero, main content, gallery/portfolio, services, footer/contact. Families include saturated color blocking, decorative type, dated navigation/controls, rigid layout, graphics/effects, gallery framing, and dense content. Copyright age alone is not dated styling.
- Readability: assess legibility, contrast, and text over images from shown user impact.
- Layout and mobile use: assess screenshot-visible hierarchy, content organization, responsiveness, clipping, and navigation. Confirmed header hitbox overlap is at least moderate; large content-image clipping across multiple mobile areas triggers Python High floor.
- Broken images: use the audit for confirmed customer-facing failures. One visible failure is moderate; two or more or one prominent failure is severe. Transient cancellations, unattributed requests, and unresolved evidence are not confirmed failures. A complete lazy-image scan or sufficient sample with none supports none. With screenshot_fallback_allowed=true, inspect supplied images: if no broken placeholder or clearly empty image slot appears, assess none from shown views and state coverage limits. Ambiguous/unattributed requests or a nonzero count alone do not mean uncertain. Never use not_applicable.
- Interactions: use tested script-audit controls only. Rate a failed customer-facing control; with no safe controls use not_applicable; discovered but untested controls are uncertain. Do not infer success when none were tested.

Python additions: displayed copyright 1–2 years old adds 5; older than 2 years adds 15; neither adds dated-style corroboration. Moderate dated styling needs two distinct pattern families across two major areas plus concrete user impact; severe needs three families across two areas plus impact. Confirmed final-page HTTP-only adds 55. Confirmed pervasive mobile content-image clipping can floor the total at 75; confirmed responsive header hitbox overlap at 50. Require supplied audit evidence. Probe errors are inconclusive, not defects. Hero media is present if any viewport confirms it, absent only if all confirm absence, otherwise uncertain.

Python sums factor/audit points (cap 100) and assigns Pass 0–49, Medium 50–74, High 75–100. Any required uncertain factor means uncertain. Return factor evidence only; Python alone scores and assigns verdict."""

DUCKAI_FINAL_INSTRUCTIONS = """Use the fixed-factors-v26 rubric and all candidate context fragments with the attached screenshots. Combine repeated context fragments without dropping evidence. Return concise plain text under 3000 characters; preserve all seven factor decisions and the four viewport observations.

First put exactly `Confidence: low|medium|high` on its own line. Then return exactly one line for each factor, before other descriptive sections: Hero imagery, Image quality, Design freshness, Readability, Layout and mobile use, Broken images, Interactions. Format: `Factor: assessed (none|minor|moderate|severe) — specific evidence. Source=screenshots|script_audit|screenshots_and_script_audit` or `Factor: uncertain — reason. Source=...`. Use not_applicable only where allowed. Rate a visible hero from the screenshot even if automated hero_media status is uncertain. If screenshot_fallback_allowed=true for broken images, classify only visible screenshot evidence; ambiguous request failures alone do not require uncertain.

After the seven factors, add one compact `Cue audit:` line using yes/no/not visible for dated-pattern clusters, recurring readability, mobile navigation/layout, hero composition, image quality/placeholders, visible broken images, and tested interaction failures. Add a brief screenshot/audit reference for each yes; these checks inform the seven factors and do not add points by themselves. Then give one concise observation each for Desktop top observations, Desktop mid observations, Mobile top observations, and Mobile mid observations, followed by concise Major issues, Moderate issue clusters, Severe issue clusters, Positive signals, Recommended redesign focus, and Limitations sections. Keep every claim tied to supplied evidence. Do not provide a score or overall verdict."""

DUCKAI_NIM_CUE_GUIDE = """Apply this NIM v9 inspired cue checklist to the supplied evidence before choosing the seven factor severities. Check desktop and mobile separately where applicable; use only named screenshot/audit evidence. A `yes` requires the concrete condition and citation; missing views mean not visible, not no.

Freshness: Check for promotional overlay boxes, unmistakably dated graphics/controls, rigid or constrained layouts, and default typography without hierarchy. Moderate requires at least two distinct cues. Severe requires at least three distinct dated-pattern families across at least two major areas; cite `Dated patterns: ...; Major areas: ...`. Do not count synonyms, routine shadows/cards, bold headlines, strong colors, or personal style preference.
Readability: Check small body text, dark text crossing dark illustrated backgrounds in the bottom-detail crops, and dense copy. Call it recurring only when a concrete problem affects at least two prominent sections.
Mobile: Check edge clipping and horizontal scrolling; whether primary navigation links are reachable even without a menu toggle; opened-menu clipping, obstruction, or unreadable links; responsive header/control overlap using the supplied audit; and scroll-sequence jumps, duplicate controls, or blocked links across at least two ordered panels. A stable sticky header or one minor alignment flaw is not a failure. Severe needs repeated unusability; cite the elements and views.
Hero and imagery: Check for no meaningful first-view image/video, generic unrelated stock imagery, hero copy plus a separate form with visible fields obscuring the same photo, blur/poor crops, conspicuous empty logo/content slots, and large blank media modules. Ordinary headline plus CTA buttons are not a form; whitespace alone is not a placeholder.
Broken images and interactions: Count only confirmed customer-facing failed images in supplied screenshots or the source-backed audit; distinguish one visible failure from multiple and cite each. For interactions, use tested audit controls only; untested controls are not failures.

Use these cue findings to make the factor evidence specific and repeatable. Do not apply a cue twice or change the Python point map."""

# Duck.ai accepts up to 4,500 characters per message; retain a small margin.
DUCKAI_MAX_MESSAGE_CHARS = 4480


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

    total = len(context_parts) + 2
    rubric_message = (
        f"Assessment message 1/{total}. Read and retain this complete v26 rubric for the following context and scoring messages. "
        f"Do not assess a site yet. Reply exactly: ACK 1/{total}\n\n"
        + DUCKAI_V26_RUBRIC
    )
    cue_message = (
        f"Assessment message 2/{total}. Retain and apply this cue checklist with the rubric. Do not assess a site yet. "
        f"Reply exactly: ACK 2/{total}\n\n"
        + DUCKAI_NIM_CUE_GUIDE
    )
    messages = [("rubric", rubric_message), ("NIM inspired cue checklist", cue_message)]
    for index, (label, fragment) in enumerate(context_parts, start=3):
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

    compact_context = {}
    if context_file is not None and context_file.exists():
        context_data = json.loads(context_file.read_text(encoding="utf-8"))
        compact_context = compact_candidate_context(context_data)
    assessment_messages = build_duckai_assessment_messages(compact_context)
    evidence_message = assessment_messages[-1][1]
    prompt_text = "\n\n".join((DUCKAI_V26_RUBRIC, evidence_message)).strip()
    instructions_text = DUCKAI_FINAL_INSTRUCTIONS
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
                acknowledgements = []
                response_text = ""
                run_metadata = {}
                for index, (label, message) in enumerate(assessment_messages, start=1):
                    is_final = index == len(assessment_messages)
                    chunk_response, chunk_metadata = run_stage_once(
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
                        image_files=image_files if is_final else [],
                        expect_review_score=bool((args.expect_factor_scorecard or args.expect_review_score) and is_final),
                        provider="Duck.ai",
                        allow_new_chat_fallback=False,
                        allow_response_followup=False,
                    )
                    if is_final:
                        response_text, run_metadata = chunk_response, chunk_metadata
                    else:
                        expected_ack = f"ACK {index}/{len(assessment_messages)}"
                        if expected_ack not in chunk_response.upper():
                            raise RuntimeError(
                                f"Duck.ai did not acknowledge {label} in the same chat; "
                                "remaining candidate context and screenshots were not sent."
                            )
                        acknowledgements.append(expected_ack)
                run_metadata.update({
                    "chunk_mode": args.chunk_mode,
                    "chunks": len(assessment_messages),
                    "rubric_version": ASSESSMENT_VERSION,
                    "chunk_payload_chars": [len(message) for _, message in assessment_messages],
                    "total_chunked_payload_chars": sum(len(message) for _, message in assessment_messages),
                    "rubric_acknowledged": "ACK 1/" + str(len(assessment_messages)) in acknowledgements,
                    "context_acknowledgements": acknowledgements[1:],
                    "evidence_image_count": len(image_files),
                    "page_refreshed": bool(args.refresh_before_send),
                    "thread_reused": True,
                    "new_chat_started": False,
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
