"""Compact evidence and rubric used by the experimental chunked ChatGPT review."""
from __future__ import annotations

import json


COMPACT_REVIEW_RUBRIC = """Assess the local-business redesign opportunity using only attached screenshots and this audit context. Do not browse or infer unseen facts. Match filenames to views; report only what each capture shows. If a viewport is short_page_no_mid_view, its top image is the only visual evidence. Treat user_reported_observation as user-reported support for layout/mobile only. A validated blank capture is visible evidence, not automatically uncertain. A substantial first-view video counts as working media even if no frame appears.

Inspect these cues: dated visual identity; dated/inconsistent imagery; broken images; navigation usability; readability; copyright age; and measured mobile overflow. For each issue, name the exact screenshot/audit evidence, major area, and concrete user impact. Do not call unseen areas clean. Do not count one cause twice. Whitespace, dark palettes, age, or taste alone are not defects.

Return concise text under these exact headings: Confidence; Desktop top observations; Desktop mid observations; Mobile top observations; Mobile mid observations; Desktop observations; Mobile observations; Major issues; Moderate issue clusters; Severe issue clusters; Positive signals; Recommended redesign focus; Limitations; Factor assessments. Include at least one bullet per descriptive section; use “None observed” where appropriate. For missing views, say no separate mid view was captured and cite the top filename. In Limitations, say “not visible in these captures” for relevant unseen evidence.

Assess exactly these factors using these names: Hero imagery; Image quality; Design freshness; Readability; Layout and mobile use; Broken images; Interactions. Format each line as `Name: assessed (severity) — evidence; Source=tag`, or `Name: not_applicable|uncertain — reason; Source=tag`. Assessed needs severity; other states have none. Any claim that a required factor cannot be assessed means uncertain. No numeric score or overall verdict; Python scores.
Hero imagery: first-view relevance/quality; cite screenshots, or screenshots_and_script_audit for verified failed hero assets. A blank/weak hero is assessed from the validated capture; only deterministic audit-confirmed absence gets the Python absence floor.
Image quality: visible blur, pixelation, stretching, poor crops, or inconsistent treatment; never infer from dimensions or age. If only failed slots exist, use not_applicable and leave failures to Broken images.
Design freshness: judge composition, not taste. Minor=one dated cue; moderate=at least two distinct visible cues across at least two major areas with impact; severe=multiple pervasive cues harming use/credibility. Evidence must include `Dated patterns: ...; Major areas: ...` before Source. Allowed areas: header/navigation, hero, main content, gallery/portfolio, services, footer/contact; use `none` if no dated identity. For pervasive identity, name three distinct pattern families across two areas (e.g. dated graphics, legacy color blocking, decorative typography, old controls/dividers, rigid layout); Python applies the High floor only when at least two of three replicates confirm it. Copyright age alone is not a dated-style finding.
Readability: assess actual contrast, size, density, line length, and text over images at the shown viewport; name content and impact.
Layout and mobile use: assess hierarchy, viewport use, density, control size, clipping/overlap. Whitespace alone is not a defect. A confirmed responsive_navigation_audit overlap requires naming viewport, link, and overlapping control and at least moderate severity. User report may support this factor only, labeled user-reported.
Broken images: always assessed or uncertain, never not_applicable. Use Source=script_audit or screenshots_and_script_audit. Count only visible customer images or failures matched to image elements. Ignore missing/deferred/hidden sources, ERR_ABORTED, uncorrelated cross-origin errors, tracking pixels, and third-party icons. A screenshot fallback may report a clearly image-bearing blank slot, not arbitrary whitespace; limit scope to captured views. One small confirmed failure is at least moderate; two visible failures or one prominent logo/hero/service image is severe. Use uncertain if neither audit nor screenshots support a judgment.
Interactions: use Source=script_audit. A completed mobile-menu probe is authoritative; working tested menu is none, observed unusable menu is a defect. Untested controls are uncertain, never assumed working.

Sources: Hero imagery= screenshots or screenshots_and_script_audit; Image quality, Design freshness, Readability= screenshots; Layout and mobile use= screenshots (or user_observation/screenshots_and_user_observation only when user input exists); Broken images= script_audit or screenshots_and_script_audit; Interactions= script_audit. Put the source tag at the end of each factor line. Python alone applies points: visual/broken factors none=0, minor=5, moderate=25, severe=50; design freshness moderate=50/severe=60; interactions none=0/minor=1/moderate=5/severe=10. HTTP-only final page, copyright age, verified hero absence/video, responsive overlap, and replicate thresholds are scored from source-backed evidence by Python. Return no preamble, score, or verdict."""

FINAL_CHUNK_DIRECTIVE = """Now assess the site using all four messages in this thread and the attached screenshots. Follow the rubric, cite exact evidence, and return only the requested concise scorecard. Do not output a score or verdict."""


def compact_candidate_context(context: dict) -> dict:
    """Retain only review evidence required by the visual scorecard."""
    audit = context.get("script_audit") or {}

    def pick(mapping, keys):
        if not isinstance(mapping, dict):
            return {}
        return {key: mapping[key] for key in keys
                if key in mapping and mapping[key] not in (None, "", [], {})}

    compact_audit = {
        "site_availability": pick(audit.get("site_availability"), ("status", "source", "evidence")),
        "signals": pick(audit.get("signals"), ("no_https",)),
        "hero_media": {
            "status": (audit.get("hero_media") or {}).get("status"),
            "desktop": pick((audit.get("hero_media") or {}).get("desktop"),
                            ("status", "headline", "prominent_media_count", "media_candidates")),
            "mobile": pick((audit.get("hero_media") or {}).get("mobile"),
                           ("status", "headline", "prominent_media_count", "media_candidates")),
        },
        "broken_images": pick(audit.get("broken_images"),
                              ("status", "failed_image_count", "reported_failed_image_count",
                               "unresolved_image_count", "images", "unresolved_images",
                               "screenshot_fallback_allowed", "evidence", "lazy_loading")),
        "copyright_footer_signal": pick(audit.get("copyright_footer_signal"),
                                        ("status", "displayed_years", "older_years", "current_year")),
        "responsive_navigation_audit": pick(audit.get("responsive_navigation_audit"),
                                             ("status", "viewports_tested", "confirmed_overlap_count", "findings")),
        "mobile_navigation_audit": pick(audit.get("mobile_navigation_audit"),
                                        ("status", "viewport", "evidence")),
    }
    page_flow = audit.get("visual_page_flow") or {}
    compact_flow = {}
    for viewport in ("desktop", "mobile"):
        view = page_flow.get(viewport) or {}
        first_image = view.get("first_content_image") or {}
        compact_flow[viewport] = {
            "viewport": pick(view.get("viewport"), ("width", "height")),
            "meaningful_image_count": view.get("meaningful_image_count"),
            "first_content_image": pick(first_image, ("document_y", "width", "height", "type", "alt")),
        }
    if page_flow:
        compact_audit["visual_page_flow"] = compact_flow
    links = audit.get("broken_links_and_interactions") or {}
    interaction = links.get("interactions") or {}
    compact_audit["interactions"] = {
        **pick(links, ("status", "broken_internal_links", "broken_same_page_anchors")),
        "probe": pick(interaction, ("status", "available_count", "tested_count", "findings")),
    }
    return {
        "candidate_id": context.get("candidate_id"),
        "business_name": context.get("business_name"),
        "website_url": context.get("website_url"),
        "site_title": context.get("site_title"),
        "screenshots": [pick(item, ("viewport", "view", "filename", "capture_status"))
                        for item in context.get("screenshots", []) if isinstance(item, dict)],
        "capture_coverage": context.get("capture_coverage") or {},
        "capture_method": context.get("capture_method"),
        "capture_limitations": context.get("capture_limitations") or [],
        "supplemental_screenshots": context.get("supplemental_screenshots") or [],
        "user_reported_observation": context.get("user_reported_observation"),
        "script_audit": compact_audit,
    }


def build_chunked_review_payload(context: dict) -> str:
    compact = compact_candidate_context(context)
    return "\n\n".join((
        COMPACT_REVIEW_RUBRIC,
        "CANDIDATE CONTEXT (automated findings are evidence, not visually verified):\n"
        + json.dumps(compact, ensure_ascii=False, separators=(",", ":")),
        f"Task: assess {compact.get('business_name') or 'this website'} from the attached screenshots.",
    ))
