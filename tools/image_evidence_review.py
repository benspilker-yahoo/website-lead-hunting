"""Build traceable hero-image and image-quality evidence without assigning scores.

All pixel work is completed locally. This module emits observations and review flags,
not factor severities, calibrated quality labels, or score adjustments.
"""
from __future__ import annotations

import re
from statistics import median


def _tokens(value: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", str(value or "").casefold()))


def _ratio(value: dict) -> float:
    values = [v for v in (value or {}).values() if isinstance(v, (int, float))]
    return max(values, default=1.0)


def build_image_evidence_review(hero_visual_evidence: dict,
                                 local_image_asset_evidence: dict,
                                 business_context: dict | None = None) -> dict:
    hero_visual_evidence = hero_visual_evidence or {}
    local_image_asset_evidence = local_image_asset_evidence or {}
    business_context = business_context or {}
    service_terms = [str(x).strip() for x in business_context.get("service_terms") or [] if str(x).strip()]
    context_tokens = _tokens(" ".join(service_terms)) - {"home","about","us","services","service","portfolio","reviews","review","contact","free","estimate","privacy","policy","legal","notice","site","map","more","in","and","the"}
    hero_by_viewport = {}
    hero_items = hero_visual_evidence.get("images") or []
    for viewport in ("desktop", "mobile"):
        item = next((x for x in hero_items if x.get("viewport") == viewport), None)
        if not item:
            hero_by_viewport[viewport] = {
                "status": "not_observed",
                "evidence_gap": "No first-viewport hero candidate was captured for this viewport.",
            }
            continue
        captions = [x for x in item.get("captions") or []
                    if x.get("status") == "complete" and str(x.get("caption") or "").strip()]
        caption_text = [str(x.get("caption") or "").strip() for x in captions]
        hero_by_viewport[viewport] = {
            "status": "source_not_loaded" if item.get("capture_status") == "source_not_loaded" else "observed" if item.get("capture_status") == "complete" else "capture_incomplete",
            "source_load_state": item.get("source_load_state"),
            "candidate_kind": item.get("kind"),
            "candidate_index": item.get("index"),
            "rendered_area_percent_of_viewport": item.get("area_percent"),
            "rendered_box_px": item.get("box"),
            "source_url": item.get("src") or None,
            "alt_text": item.get("alt") or None,
            "natural_dimensions_px": item.get("natural_dimensions_px"),
            "rendered_crop_dimensions_px": item.get("rendered_crop_dimensions_px"),
            "caption_status": item.get("caption_status", "unavailable"),
            "local_captions": caption_text,
            "captions_by_region": [{"region": x.get("region", "unknown"), "caption": str(x.get("caption") or "").strip()} for x in captions],
            "ocr_status": (item.get("ocr") or {}).get("status", "unavailable"),
            "ocr_text": (item.get("ocr") or {}).get("text", ""),
            "ocr_word_box_area_percent": (item.get("ocr") or {}).get("word_box_area_percent"),
            "crop_file": item.get("crop_file"),
            "semantic_interpretation": "caption_evidence_for_review_only",
            "evidence_limit": "Local image captions are fallible observations; they do not independently establish relevance, stock-photo status, or aesthetic quality.",
        }
        caption_tokens = _tokens(" ".join(caption_text))
        matched = sorted(caption_tokens & context_tokens)
        concrete_caption = any(len(_tokens(x)) >= 3 for x in caption_text)
        if matched:
            relevance_state = "service_context_alignment_detected"
        elif concrete_caption and context_tokens:
            relevance_state = "no_direct_service_term_match_requires_review"
        else:
            relevance_state = "insufficient_semantic_evidence"
        hero_by_viewport[viewport]["service_relevance_evidence"] = {
            "state": relevance_state, "matched_context_terms": matched,
            "service_context_terms": service_terms[:40],
            "caption_tokens": sorted(caption_tokens)[:60],
            "interpretation_limit": "Lexical alignment is a traceable relevance cue, not a semantic classifier or factor severity."}
        region_captions = {str(x.get("region")): str(x.get("caption") or "") for x in captions}
        left_tokens, right_tokens = _tokens(region_captions.get("left_panel", "")), _tokens(region_captions.get("right_panel", ""))
        panel_union = left_tokens | right_tokens
        panel_overlap = len(left_tokens & right_tokens) / max(1, len(panel_union))
        if left_tokens and right_tokens:
            composition_state = "panel_subject_cues_overlap" if panel_overlap >= 0.15 else "panels_describe_different_subject_cues_review_required"
        else:
            composition_state = "insufficient_panel_comparison"
        hero_by_viewport[viewport]["composition_evidence"] = {
            "state": composition_state,
            "left_panel_caption": region_captions.get("left_panel"),
            "right_panel_caption": region_captions.get("right_panel"),
            "panel_caption_token_overlap": round(panel_overlap, 3) if left_tokens and right_tokens else None,
            "interpretation_limit": "Panel caption differences trigger review only; caption-model variance and responsive art direction prevent automatic fragmentation conclusions."
        }


    desktop_tokens = _tokens(" ".join(hero_by_viewport["desktop"].get("local_captions") or []))
    mobile_tokens = _tokens(" ".join(hero_by_viewport["mobile"].get("local_captions") or []))
    union = desktop_tokens | mobile_tokens
    agreement = len(desktop_tokens & mobile_tokens) / max(1, len(union))
    hero_cross_viewport = {
        "desktop_mobile_caption_token_overlap": round(agreement, 3) if desktop_tokens and mobile_tokens else None,
        "comparison_status": "comparable" if desktop_tokens and mobile_tokens else "insufficient_caption_evidence",
        "interpretation": "Caption overlap is a consistency diagnostic only; disagreement may reflect responsive art direction or caption-model variance.",
    }

    assets = local_image_asset_evidence.get("assets") or []
    eligible = []
    sharpness = []
    for asset in assets:
        dims = asset.get("natural_dimensions_px") or {}
        rendered = asset.get("rendered_dimensions_px") or {}
        w, h = int(rendered.get("width") or 0), int(rendered.get("height") or 0)
        nw, nh = int(dims.get("width") or 0), int(dims.get("height") or 0)
        cv = asset.get("technical_quality_screening") or {}
        value = cv.get("laplacian_variance_sharpness_proxy")
        if w >= 80 and h >= 80 and isinstance(value, (int, float)):
            sharpness.append(float(value))
        eligible.append((asset, w, h, nw, nh, cv))
    site_median = median(sharpness) if sharpness else None
    quality_assets = []
    for asset, w, h, nw, nh, cv in eligible:
        alt = str(asset.get("alt") or "")
        semantic_caption = str((asset.get("semantic_subject_evidence") or {}).get("caption") or "")
        upscale = asset.get("upscale_ratio") or {}
        max_upscale = _ratio(upscale)
        source_url = str(asset.get("source_url") or asset.get("src") or "")
        source_path = source_url.split("?", 1)[0].rsplit("/", 1)[-1].casefold()
        source_is_icon = bool(re.match(r"^icons?[_-]", source_path))
        # Brand marks are frequently named for their placement (e.g. slideshow_logo)
        # and have no useful alt/caption. Exclude the source filename itself as well
        # as semantic evidence so these cannot be misclassified as portfolio photos.
        source_is_brand_utility = bool(re.search(
            r"(?:^|[_-])(logo|brand|badge|social|map|rating)(?:[_-]|\.)", source_path, re.I))
        is_utility = (asset.get("asset_role") == "logo_or_branding" or w < 80 or h < 80
            or source_is_icon or source_is_brand_utility
            or bool(re.search(r"logo|icon|badge|social|map|rating", alt, re.I))
            or bool(re.search(r"logo|icon|badge|social|map|rating", semantic_caption, re.I)))
        sharp = cv.get("laplacian_variance_sharpness_proxy")
        flags = []
        if nw and nh and w and h and max_upscale > 1.25:
            flags.append("rendered_upscale_over_1_25x")
        if nw and nh and w and h and max_upscale > 1.8:
            flags.append("rendered_upscale_over_1_8x")
        if site_median is not None and isinstance(sharp, (int, float)) and sharp < max(8.0, site_median * 0.30):
            flags.append("relative_sharpness_outlier")
        if not nw or not nh:
            flags.append("natural_dimensions_unavailable")
        reconciliation = asset.get("dimension_reconciliation") or {}
        if reconciliation.get("dom_dimension_discrepancy"):
            flags.append("dom_vs_downloaded_file_dimensions_mismatch")
        grayscale_std = cv.get("grayscale_standard_deviation")
        dominant_share = cv.get("dominant_quantized_color_share")
        if (isinstance(grayscale_std, (int, float)) and grayscale_std <= 2.0 and
                isinstance(dominant_share, (int, float)) and dominant_share >= 0.995):
            flags.append("near_blank_or_placeholder_candidate")
        resolution_state = ("dimensions_unavailable" if not (nw and nh and w and h) else
            "source_meets_rendered_pixel_dimensions" if max_upscale <= 1.0 else
            "minor_upscale_1_00_to_1_25x" if max_upscale <= 1.25 else
            "material_upscale_1_25_to_1_80x" if max_upscale <= 1.8 else "large_upscale_over_1_80x")
        rendered_ratio = (w / h) if w and h else None
        source_ratio = (nw / nh) if nw and nh else None
        aspect_delta = abs(rendered_ratio - source_ratio) / max(0.01, source_ratio) if rendered_ratio and source_ratio else None
        object_fit = str(asset.get("object_fit") or "unknown").casefold()
        aspect_state = ("ratio_consistent" if aspect_delta is not None and aspect_delta <= 0.12 else
            "cropping_expected_not_distortion" if aspect_delta is not None and object_fit == "cover" else
            "possible_geometric_distortion" if aspect_delta is not None and object_fit == "fill" else
            "ratio_mismatch_needs_object_fit_context" if aspect_delta is not None else "dimensions_unavailable")
        quality_assets.append({
            "asset_id": asset.get("asset_id"),
            "local_file": asset.get("local_file"),
            "source_url": asset.get("source_url"),
            "alt_text": alt or None,
            "role": "utility_or_decorative_candidate" if is_utility else "content_image_candidate",
            "review_eligible": not is_utility,
            "exclusion_reason": ("brand_or_utility_filename_or_semantics" if is_utility else None),
            "evidence_readiness": {
                "technical": ("measured" if nw and nh and w and h and cv else "partial"),
                "semantic": ("caption_available" if (asset.get("semantic_subject_evidence") or {}).get("caption_status") == "complete" and semantic_caption else "not_available"),
                "aesthetic": "not_assessed_by_technical_proxies",
                "interpretation": "Technical flags are review prompts, not aesthetic judgments or factor severities."
            },
            "natural_dimensions_px": dims,
            "file_dimensions_px": asset.get("file_dimensions_px") or cv.get("file_dimensions_px") or dims,
            "dom_natural_dimensions_px": asset.get("dom_natural_dimensions_px"),
            "dimension_reconciliation": reconciliation,
            "rendered_dimensions_px": rendered,
            "upscale_ratio": upscale,
            "technical_measurements": cv,
            "technical_review_flags": flags,
            "technical_criteria": {
                "source_resolution_state": resolution_state,
                "source_to_rendered_aspect_ratio_delta": round(aspect_delta, 4) if aspect_delta is not None else None,
                "aspect_ratio_assessment": aspect_state,
                "object_fit": object_fit,
                "sharpness_state": "relative_outlier_candidate" if "relative_sharpness_outlier" in flags else "not_flagged_by_relative_screen",
                "measurement_completeness": "complete" if nw and nh and w and h and cv else "partial",
                "severity_assigned": False},
            "semantic_subject_evidence": asset.get("semantic_subject_evidence") or {},
            "aesthetic_screening": asset.get("aesthetic_screening") or {},
            "factor_severity": None,
        })
    content_assets = [x for x in quality_assets if x["review_eligible"]]
    return {
        "schema_version": "hero-image-and-image-quality-evidence-v1",
        "hero_imagery": {
            "status": hero_visual_evidence.get("status", "unavailable"),
            "candidate_count": hero_visual_evidence.get("candidate_count", 0),
            "broken_media": hero_visual_evidence.get("broken_hero_media") or [],
            "by_viewport": hero_by_viewport,
            "cross_viewport": hero_cross_viewport,
            "interpretation": "Presence, rendered geometry, local captions and OCR are reported separately. Relevance and composition remain review questions unless the evidence is explicit.",
        },
        "image_quality": {
            "asset_count": len(quality_assets),
            "failed_asset_sources": local_image_asset_evidence.get("retrieval_errors") or [],
            "content_image_candidate_count": len(content_assets),
            "utility_or_decorative_candidate_count": len(quality_assets) - len(content_assets),
            "technical_evidence_ready_asset_count": sum(1 for x in content_assets if x["evidence_readiness"]["technical"] == "measured"),
            "semantic_caption_ready_asset_count": sum(1 for x in content_assets if x["evidence_readiness"]["semantic"] == "caption_available"),
            "aesthetic_assessment_status": "not_assessed_requires_explicit_visual_or_human_reference_evidence",
            "technical_measurement_coverage": round(sum(bool(x["technical_measurements"]) for x in content_assets) / max(1, len(content_assets)), 3),
            "site_median_sharpness_proxy": round(site_median, 2) if site_median is not None else None,
            "assets": quality_assets,
            "technical_criteria_version": "image-technical-screen-v2",
            "technical_criteria": {
                "dimension_source_of_truth": "decoded downloaded file dimensions; DOM natural dimensions are retained as a cross-check",
                "near_blank_placeholder_screen": "grayscale standard deviation <=2.0 and dominant quantized color share >=0.995 is a review flag only, never a quality severity",
                "source_resolution": {"adequate": "source dimensions meet or exceed rendered CSS pixel dimensions", "minor_upscale": "greater than 1.00x and at most 1.25x", "material_upscale": "greater than 1.25x and at most 1.80x", "large_upscale": "greater than 1.80x"},
                "aspect_ratio": "flag only when source-to-rendered aspect-ratio delta exceeds 12%; object-fit cover/cropping is not automatically distortion",
                "sharpness": "relative outlier is a review prompt only; no universal Laplacian cutoff and no blur conclusion from one proxy",
                "aesthetics": "not inferred from brightness, saturation, edge density, or resolution"},
            "calibration_status": "technical_screen_v1_provisional_requires_human_reference_validation",
            "human_reference_labels_required": True,
            "interpretation": "The versioned criteria classify measurable technical conditions only. They are not v25 severity levels or score thresholds. Aesthetics and semantic relevance remain separate; human-labeled reference assets are required before calling this calibrated for overall image quality.",
        },
        "privacy": {
            "image_processing": "local_only",
            "image_bytes_sent_to_nim": False,
            "text_descriptors_sent_to_nim_only": True,
        },
        "scoring": {
            "factor_severities_assigned": False,
            "weights_or_thresholds_changed": False,
        },
    }
