#!/usr/bin/env python3
"""Build a compact, evidence-preserving ChatGPT visual-review input."""
from __future__ import annotations

import argparse
import json
from pathlib import Path



def _compact_context(source: dict) -> dict:
    audit = source.get("script_audit") or {}
    flow = audit.get("visual_page_flow") or {}
    screenshots = source.get("screenshots") or []
    uploads = source.get("upload_images") or []
    upload_by_covered_view = {
        view: {
            "file": item.get("filename"),
            "size": item.get("dimensions"),
        }
        for item in uploads
        for view in (item.get("covers") or [])
    }
    screenshot_map = []
    for item in screenshots:
        filename = item.get("filename")
        screenshot_map.append(
            {
                "source_view": f"{item.get('viewport')} {item.get('view')}",
                "panel_file": upload_by_covered_view.get(filename, {}).get("file"),
                "panel_label": f"{item.get('viewport', '').upper()} {item.get('view', '').upper()} VIEW",
                "source_top_px": item.get("source_top_px"),
                "page_content_height_px": item.get("scrollable_height_px"),
            }
        )

    flow_summary = {}
    for viewport, data in flow.items():
        first_image = data.get("first_content_image") or {}
        flow_summary[viewport] = {
            "viewport": data.get("viewport"),
            "meaningful_image_count": data.get("meaningful_image_count"),
            "first_content_image_document_y_px": first_image.get("document_y"),
        }

    broken = audit.get("broken_images") or {}
    lazy = broken.get("lazy_loading") or {}
    responsive = audit.get("responsive_navigation_audit") or {}
    mobile = audit.get("mobile_navigation_audit") or {}
    link_audit = audit.get("broken_links_and_interactions") or {}
    interaction = link_audit.get("interactions") or {}
    copyright = audit.get("copyright_footer_signal") or {}
    hero = audit.get("hero_media") or {}

    return {
        "candidate_id": source.get("candidate_id"),
        "business_name": source.get("business_name"),
        "website_url": source.get("website_url"),
        "site_title": source.get("site_title"),
        "uploaded_screenshots": [
            {
                "file": item.get("filename"),
                "source_views": item.get("covers"),
                "size": item.get("dimensions"),
            }
            for item in uploads
        ],
        "source_view_map": screenshot_map,
        "measured_page_flow": flow_summary,
        "audit_evidence": {
            "hero_media_status": hero.get("status"),
            "broken_images": {
                "status": broken.get("status"),
                "failed": broken.get("failed_image_count"),
                "unresolved": broken.get("unresolved_image_count"),
                "lazy_images_found": lazy.get("lazy_images_found"),
                "lazy_images_attempted": lazy.get("attempted"),
            },
            "copyright": {
                "displayed_years": copyright.get("displayed_years"),
                "current_year": copyright.get("current_year"),
            },
            "responsive_navigation": {
                "status": responsive.get("status"),
                "tested_widths_px": responsive.get("viewports_tested"),
                "confirmed_overlaps": responsive.get("confirmed_overlap_count"),
                "findings": responsive.get("findings"),
            },
            "mobile_menu": {
                "status": mobile.get("status"),
                "viewport": mobile.get("viewport"),
                "evidence": mobile.get("evidence"),
            },
            "broken_same_page_anchors": [
                {"text": item.get("text"), "url": item.get("url")}
                for item in link_audit.get("broken_same_page_anchors", [])
            ],
            "tested_interactions": {
                "status": interaction.get("status"),
                "findings": interaction.get("findings"),
            },
        },
        "additional_pages_reviewed": (audit.get("additional_page_reviews") or {}).get("pages_reviewed"),
        "user_reported_observation": source.get("user_reported_observation"),
        "context_limitations": [
            "Only the listed screenshots are attached; the footer is not visible in these captures.",
            "The image audit reports zero lazy images attempted; no claim is made about unseen lazy images.",
            "capture_coverage is omitted because its zero-scroll values conflict with the recorded page heights and mid-view positions.",
        ],
    }


def compact_instructions(source: str) -> str:
    """Remove score math and duplicated summary/output prose, retaining the full rubric."""
    paragraphs = [part.strip() for part in source.split("\n\n") if part.strip()]
    kept = []
    for paragraph in paragraphs:
        if paragraph.startswith("SHARED CUE CHECKLIST:"):
            continue
        if paragraph.startswith("SCORING (Python applies):"):
            continue
        if paragraph.startswith("Return concise plain text, not JSON"):
            kept.append(
                """Return concise plain text, not JSON, with no preamble, numeric score, or overall verdict. Use these labels:
Confidence: <low|medium|high>
View observations:
- Desktop top (desktop_top.jpg): <visible evidence>
- Desktop mid (desktop_review_sheet.jpg, DESKTOP MID VIEW): <visible evidence>
- Mobile top (mobile_top.jpg): <visible evidence>
- Mobile mid (mobile_review_sheet.jpg, MOBILE MID VIEW): <visible evidence>
Limitations:
- <unseen or unverified evidence, or None noted>
Factor assessments:
Hero imagery: <assessed (none|minor|moderate|severe) | not_applicable | uncertain> — <evidence; source=screenshots or screenshots_and_script_audit>
Image quality: <assessed (none|minor|moderate|severe) | not_applicable | uncertain> — <evidence; source=screenshots>
Design freshness: <assessed (none|minor|moderate|severe) | not_applicable | uncertain> — <evidence; source=screenshots>
Readability: <assessed (none|minor|moderate|severe) | not_applicable | uncertain> — <evidence; source=screenshots>
Layout and mobile use: <assessed (none|minor|moderate|severe) | not_applicable | uncertain> — <evidence; source=screenshots, user_observation, or screenshots_and_user_observation when user evidence exists>
Broken images: <assessed (none|minor|moderate|severe) | uncertain> — <evidence; source=script_audit, screenshots, or screenshots_and_script_audit>
Interactions: <assessed (none|minor|moderate|severe) | not_applicable | uncertain> — <evidence; source=script_audit>
Each view needs one concise, screenshot-tied bullet. Each factor needs its allowed state, severity only when assessed, concrete reason, and allowed source label. Use only these seven factor names. Python validates and calculates the score and outcome."""
            )
            continue
        kept.append(paragraph)
    return "\n\n".join(kept).strip()


_compact_instructions = compact_instructions


def compact_review(source_dir: Path, output_dir: Path) -> dict:
    context_path = source_dir / "candidate-context.json"
    instructions_path = source_dir / "instructions.txt"
    if not context_path.is_file():
        raise FileNotFoundError(f"Missing candidate context: {context_path}")
    if not instructions_path.is_file():
        raise FileNotFoundError(f"Missing review instructions: {instructions_path}")
    source_context = json.loads(context_path.read_text(encoding="utf-8"))
    compact_context = _compact_context(source_context)
    compact_instruction_text = compact_instructions(instructions_path.read_text(encoding="utf-8"))

    output_dir.mkdir(parents=True, exist_ok=True)
    compact_context_text = json.dumps(compact_context, ensure_ascii=False, separators=(",", ":"))
    (output_dir / "candidate-context.json").write_text(
        compact_context_text + "\n",
        encoding="utf-8",
    )
    (output_dir / "instructions.txt").write_text(compact_instruction_text + "\n", encoding="utf-8")
    task = (
        "Assess this candidate website for redesign opportunity. Review every supplied screenshot panel, "
        "use the compact candidate context and seven-factor rubric, and return the required assessment format."
    )
    (output_dir / "prompt.txt").write_text(task + "\n", encoding="utf-8")
    stats = {
        "context_chars": len(compact_context_text),
        "source_instructions_chars": len(instructions_path.read_text(encoding="utf-8").strip()),
        "instructions_chars": len(compact_instruction_text),
        "task_chars": len(task),
        "source_context_chars": len(json.dumps(source_context, ensure_ascii=False, separators=(",", ":"))),
        "total_core_chars": len(compact_context_text) + len(compact_instruction_text) + len(task),
        "expected_sent_user_message_chars": len(compact_context_text) + len(compact_instruction_text) + len(task) + len("Structured context:\n") + 4,
    }
    (output_dir / "compact-prompt-manifest.json").write_text(
        json.dumps({"diagnostic_only": True, **stats}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(compact_review(args.source_dir, args.output_dir), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
