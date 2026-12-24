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
                                 local_image_asset_evidence: dict) -> dict:
    hero_visual_evidence = hero_visual_evidence or {}
    local_image_asset_evidence = local_image_asset_evidence or {}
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
            "status": "observed" if item.get("capture_status") == "complete" else "capture_incomplete",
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
            "ocr_status": (item.get("ocr") or {}).get("status", "unavailable"),
            "ocr_text": (item.get("ocr") or {}).get("text", ""),
            "ocr_word_box_area_percent": (item.get("ocr") or {}).get("word_box_area_percent"),
            "crop_file": item.get("crop_file"),
            "semantic_interpretation": "caption_evidence_for_review_only",
            "evidence_limit": "Local image captions are fallible observations; they do not independently establish relevance, stock-photo status, or aesthetic quality.",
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
        upscale = asset.get("upscale_ratio") or {}
        max_upscale = _ratio(upscale)
        is_utility = w < 80 or h < 80 or bool(re.search(r"logo|icon|badge|social", alt, re.I))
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
        quality_assets.append({
            "asset_id": asset.get("asset_id"),
            "local_file": asset.get("local_file"),
            "source_url": asset.get("source_url"),
            "alt_text": alt or None,
            "role": "utility_or_decorative_candidate" if is_utility else "content_image_candidate",
            "review_eligible": not is_utility,
            "natural_dimensions_px": dims,
            "rendered_dimensions_px": rendered,
            "upscale_ratio": upscale,
            "technical_measurements": cv,
            "technical_review_flags": flags,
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
            "by_viewport": hero_by_viewport,
            "cross_viewport": hero_cross_viewport,
            "interpretation": "Presence, rendered geometry, local captions and OCR are reported separately. Relevance and composition remain review questions unless the evidence is explicit.",
        },
        "image_quality": {
            "asset_count": len(quality_assets),
            "content_image_candidate_count": len(content_assets),
            "utility_or_decorative_candidate_count": len(quality_assets) - len(content_assets),
            "technical_measurement_coverage": round(sum(bool(x["technical_measurements"]) for x in content_assets) / max(1, len(content_assets)), 3),
            "site_median_sharpness_proxy": round(site_median, 2) if site_median is not None else None,
            "assets": quality_assets,
            "calibration_status": "not_calibrated",
            "interpretation": "Resolution, upscaling and CV metrics are traceable technical observations. Flags are not factor severities and do not establish aesthetic quality or semantic relevance.",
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
