"""Build factor-specific evidence summaries for text-only website assessment.

This module organizes already-collected local evidence for the NIM text rubric.
It does not assign severities, infer visual facts from filenames, or change v25.
"""
from __future__ import annotations


def build_factor_evidence_bridge(hero_review: dict, local_assets: dict,
                                 image_region_metrics: dict,
                                 interaction_audit: dict | None = None) -> dict:
    hero_review = hero_review or {}
    local_assets = local_assets or {}
    image_region_metrics = image_region_metrics or {}
    hero = hero_review.get("hero_imagery") or {}
    by_viewport = {}
    for viewport in ("desktop", "mobile"):
        item = (hero.get("by_viewport") or {}).get(viewport) or {}
        captions = [str(x).strip() for x in item.get("local_captions") or [] if str(x).strip()]
        by_viewport[viewport] = {
            "status": item.get("status", "unavailable"),
            "candidate_kind": item.get("candidate_kind"),
            "rendered_area_percent_of_viewport": item.get("rendered_area_percent_of_viewport"),
            "rendered_box_px": item.get("rendered_box_px"),
            "natural_dimensions_px": item.get("natural_dimensions_px"),
            "rendered_crop_dimensions_px": item.get("rendered_crop_dimensions_px"),
            "captions": captions,
            "captions_by_region": item.get("captions_by_region") or [],
            "service_relevance_evidence": item.get("service_relevance_evidence") or {},
            "composition_evidence": item.get("composition_evidence") or {},
            "ocr_status": item.get("ocr_status"),
            "ocr_text": str(item.get("ocr_text") or "")[:1200],
            "ocr_word_box_area_percent": item.get("ocr_word_box_area_percent"),
            "crop_file": item.get("crop_file"),
            "source_url": item.get("source_url"),
            "alt_text": item.get("alt_text"),
        }

    reviewed_assets = (hero_review.get("image_quality") or {}).get("assets") or []
    assets = reviewed_assets or (local_assets.get("assets") or [])
    quality_assets = []
    for asset in assets:
        dims = asset.get("natural_dimensions_px") or {}
        rendered = asset.get("rendered_dimensions_px") or {}
        cv = asset.get("technical_measurements") or asset.get("technical_quality_screening") or {}
        semantic = asset.get("semantic_subject_evidence") or {}
        quality_assets.append({
            "asset_id": asset.get("asset_id"),
            "source_url": asset.get("source_url"),
            "alt_text": asset.get("alt_text") or asset.get("alt") or None,
            "natural_dimensions_px": dims,
            "rendered_dimensions_px": rendered,
            "upscale_ratio": asset.get("upscale_ratio") or {},
            "technical_measurements": cv,
            "technical_review_flags": asset.get("technical_review_flags") or [],
            "technical_criteria": asset.get("technical_criteria") or {},
            "role": asset.get("role"),
            "review_eligible": asset.get("review_eligible", True),
            "semantic_caption": semantic.get("caption"),
            "caption_status": semantic.get("caption_status"),
            "aesthetic_screening": asset.get("aesthetic_screening") or {},
            "evidence_readiness": asset.get("evidence_readiness") or {
                "technical": "partial", "semantic": "not_available",
                "aesthetic": "not_assessed_by_technical_proxies"},
            "exclusion_reason": asset.get("exclusion_reason"),
            "retrieval_status": asset.get("retrieval_status", "retrieved"),
        })

    metrics = image_region_metrics
    interaction = interaction_audit or {}
    interaction_summary = interaction.get("summary") or {}
    return {
        "schema_version": "factor-evidence-bridge-v1",
        "hero_imagery": {
            "status": hero.get("status", "unavailable"),
            "candidate_count": hero.get("candidate_count", 0),
            "broken_media": hero.get("broken_media") or [],
            "by_viewport": by_viewport,
            "cross_viewport": hero.get("cross_viewport") or {},
            "assessment_rules": [
                "Assess business relevance from concrete local captions plus the supplied business and service context; do not use filenames or alt text as proof.",
                "Assess composition from whole-image and panel captions only when the panels are comparable; complementary views of one service are not fragmentation.",
                "Use NOT_VISIBLE only when the relevant caption/OCR/geometry evidence is absent, vague, or contradictory.",
                "A hero's presence, relevance, composition, and embedded text are separate questions.",
            ],
        },
        "image_quality": {
            "asset_count": len(quality_assets),
            "review_eligible_asset_count": sum(1 for item in quality_assets if item.get("review_eligible") is True),
            "excluded_asset_count": sum(1 for item in quality_assets if item.get("review_eligible") is False),
            "asset_candidate_count": local_assets.get("candidate_count", 0),
            "asset_duplicate_content_count": local_assets.get("duplicate_content_count", 0),
            "asset_retrieval_error_count": local_assets.get("retrieval_error_count", 0),
            "asset_terminal_missing_count": sum(
                1 for item in (local_assets.get("retrieval_errors") or [])
                if "HTTPError:HTTP Error 404" in str(item.get("reason") or "")
            ),
            "asset_unresolved_retrieval_error_count": max(
                0, int(local_assets.get("retrieval_error_count") or 0) - sum(
                    1 for item in (local_assets.get("retrieval_errors") or [])
                    if "HTTPError:HTTP Error 404" in str(item.get("reason") or "")
                )
            ),
            "failed_asset_sources": local_assets.get("retrieval_errors") or [],
            "content_asset_evidence": quality_assets,
            "rendered_region_count": metrics.get("region_count", 0),
            "rendered_regions": [
                {
                    "view": x.get("view"), "alt": x.get("alt"), "src": x.get("src"),
                    "natural_dimensions_px": x.get("natural_dimensions_px"),
                    "rendered_box_document_px": x.get("rendered_box_document_px"),
                    "visible_coverage_ratio": x.get("visible_coverage_ratio"),
                    "upscale_ratio": x.get("upscale_ratio"),
                    "aspect_ratio_delta": x.get("aspect_ratio_delta"),
                    "cv": x.get("cv"),
                    "limits": x.get("limits"),
                } for x in metrics.get("regions") or []
            ],
            "quality_validation": metrics.get("quality_validation") or {},
            "technical_criteria_version": "image-technical-screen-v1",
            "technical_criteria_status": "provisional_requires_human_reference_validation",
            "technical_evidence_ready_asset_count": (hero_review.get("image_quality") or {}).get("technical_evidence_ready_asset_count", 0),
            "semantic_caption_ready_asset_count": (hero_review.get("image_quality") or {}).get("semantic_caption_ready_asset_count", 0),
            "aesthetic_assessment_status": (hero_review.get("image_quality") or {}).get("aesthetic_assessment_status", "not_assessed"),
            "assessment_rules": [
                "Separate technical rendering defects (insufficient source resolution, measurable upscaling, blur evidence) from semantic relevance and aesthetics.",
                "Use full-resolution asset measurements and visible rendered-region measurements; do not treat utility icons or logos as portfolio photography.",
                "Do not infer blur, low quality, stock status, or aesthetic weakness from brightness, saturation, edge density, or one sharpness proxy alone.",
                "A clean finding requires affirmative evidence that the relevant assets were observable; missing captions or measurements are NOT_VISIBLE, not NO.",
            ],
        },
        "interactions": {
            "audit_status": interaction.get("schema_version", "not_run"),
            "summary": interaction_summary,
            "outcome_classification": interaction.get("outcome_classification") or {},
            "viewports": [
                {
                    "viewport": (x.get("viewport") or {}).get("name"),
                    "control_inventory_count": x.get("control_inventory_count"),
                    "route_probe_count": x.get("route_probe_count"),
                    "route_probe_success_count": x.get("route_probe_success_count"),
                    "same_origin_click_tests": x.get("same_origin_click_tests") or [],
                    "same_origin_click_test_count": x.get("same_origin_click_test_count", 0),
                    "same_origin_click_success_count": x.get("same_origin_click_success_count", 0),
                    "disclosure_toggle_test_count": x.get("disclosure_toggle_test_count"),
                    "disclosure_toggle_tests": x.get("disclosure_toggle_tests") or [],
                    "forms_submitted": x.get("forms_submitted", False),
                    "request_failures": x.get("request_failures") or [],
                } for x in interaction.get("viewports") or []
            ],
            "interpretation_limit": interaction.get("interpretation_limit",
                "No functional interaction audit was supplied; control presence alone does not establish behavior."),
            "assessment_rules": [
                "A successful GET destination probe is not proof that the visible control's click behavior works; use the recorded same-origin browser click results for the tested anchors.",
                "Only explicitly activated and observed controls may be called behaviorally verified.",
                "Never claim forms, payment, destructive, external, or ambiguous actions were tested unless the artifact explicitly records a safe test.",
                "Unverified controls must remain explicitly unverified; do not convert absence of a failure into a clean finding.",
            ],
        },
        "privacy": {
            "image_processing": "local_only",
            "image_bytes_sent_to_nim": False,
            "text_descriptors_sent_to_nim_only": True,
        },
        "scoring": {
            "factor_severities_assigned": False,
            "weights_or_thresholds_changed": False,
            "v25_evaluator_unchanged": True,
        },
    }
