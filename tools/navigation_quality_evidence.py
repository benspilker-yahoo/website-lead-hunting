#!/usr/bin/env python3
"""Evidence-only navigation diagnostics from DOM geometry/styles and OCR."""
from __future__ import annotations

def _header_ocr(view: dict) -> dict:
    crops = [x for x in (view or {}).get("regional_crops", [])
             if isinstance(x, dict) and x.get("crop_id") == "header_navigation"]
    if not crops:
        return {"status": "not_available", "text": "", "word_count": 0, "mean_confidence": None}
    crop = crops[0]
    return {"status": "observed" if crop.get("ocr_text") else "no_text_detected",
            "text": str(crop.get("ocr_text") or "")[:1800],
            "word_count": int(crop.get("ocr_word_count") or 0),
            "mean_confidence": crop.get("ocr_mean_confidence"),
            "parent_view": crop.get("parent_view"), "bounds_px": crop.get("bounds_px")}

def _summarize_viewport(inventory: list, viewport: dict) -> dict:
    if not inventory:
        return {"status": "not_found", "navigation_root_count": 0,
                "max_menu_depth": None, "nested_menu_item_count": 0,
                "total_menu_items": 0, "disclosure_control_count": 0}
    roots = []
    for root in inventory:
        items = root.get("items") or []
        depths = [int(x.get("menu_depth") or 0) for x in items]
        nested = [x for x in items if int(x.get("menu_depth") or 0) >= 2]
        controls = root.get("disclosure_controls") or []
        styles = root.get("style_signals") or {}
        roots.append({
            "label": root.get("label"), "tag": root.get("tag"),
            "visible": bool(root.get("visible")),
            "bounds": root.get("bounds") or {},
            "items": items[:100], "item_count": len(items),
            "visible_item_count": sum(bool(x.get("visible")) for x in items),
            "max_menu_depth": max(depths, default=0),
            "nested_menu_item_count": len(nested),
            "disclosure_controls": controls[:30],
            "disclosure_control_count": len(controls),
            "style_signals": styles,
        })
    max_depth = max((x["max_menu_depth"] for x in roots), default=0)
    nested_count = sum(x["nested_menu_item_count"] for x in roots)
    total = sum(x["item_count"] for x in roots)
    controls = sum(x["disclosure_control_count"] for x in roots)
    visible_roots = [x for x in roots if x["visible"]]
    width = int((viewport or {}).get("width") or 0)
    height = int((viewport or {}).get("height") or 0)
    max_area_ratio = 0.0
    for root in visible_roots:
        box = root.get("bounds") or {}
        area = max(0, int(box.get("width") or 0)) * max(0, int(box.get("height") or 0))
        max_area_ratio = max(max_area_ratio, area / max(1, width * height))
    style_totals = {}
    for root in roots:
        for key, value in (root.get("style_signals") or {}).items():
            style_totals[key] = style_totals.get(key, 0) + int(value or 0)
    cues = []
    for key, label in (
        ("gradient_item_count", "gradient or image-gradient navigation surfaces"),
        ("shadow_item_count", "navigation items with box shadows"),
        ("image_control_count", "image-based navigation controls"),
        ("beveled_border_count", "raised or beveled border treatment"),
        ("all_caps_item_count", "uppercase navigation labels"),
    ):
        count = style_totals.get(key, 0)
        if count:
            cues.append({"cue": key, "count": count, "description": label,
                         "interpretation": "measured style cue only; not proof of dated design"})
    nested_state = "yes" if max_depth >= 2 or nested_count else "no" if total else "unknown"
    return {
        "status": "observed" if total else "not_found",
        "navigation_root_count": len(roots), "roots": roots,
        "max_menu_depth": max_depth if total else None,
        "nested_menu_item_count": nested_count,
        "has_nested_submenus": nested_state,
        "total_menu_items": total,
        "visible_menu_item_count": sum(x["visible_item_count"] for x in roots),
        "disclosure_control_count": controls,
        "visible_navigation_area_ratio_max": round(max_area_ratio, 3),
        "style_signal_totals": style_totals,
        "dated_style_candidates": cues,
        "viewport": viewport or {},
        "limits": "DOM inventory detects rendered and hidden menu descendants present in the document. Menus created only after interaction may be absent; CSS style cues are descriptive and do not independently establish a dated design."
    }

def collect_navigation_quality_evidence(dom: dict, views: dict) -> dict:
    dom = dom or {}
    views = views or {}
    summaries = {}
    for name in ("desktop", "mobile"):
        snapshot = dom.get(name) or {}
        viewport = snapshot.get("viewport") or {}
        expanded = _summarize_viewport(snapshot.get("navigation_inventory") or [], viewport)
        collapsed_inventory = snapshot.get("navigation_inventory_collapsed")
        collapsed = (_summarize_viewport(collapsed_inventory, viewport)
                     if collapsed_inventory is not None else None)
        expanded["menu_expansion_test"] = snapshot.get("menu_expansion_test") or {
            "status": "not_attempted", "restored": False}
        expanded["collapsed_state"] = collapsed
        summaries[name] = expanded
    desktop = summaries["desktop"]
    mobile = summaries["mobile"]
    desktop_ocr = _header_ocr(views.get("desktop_top") or {})
    mobile_ocr = _header_ocr(views.get("mobile_top") or {})
    return {
        "schema_version": "navigation-quality-evidence-v1",
        "assessment_scope": "diagnostic_only_not_a_new_scored_factor",
        "by_viewport": {"desktop": desktop, "mobile": mobile},
        "mobile_nested_navigation": {
            "state": mobile.get("has_nested_submenus", "unknown"),
            "maximum_depth": mobile.get("max_menu_depth"),
            "nested_menu_item_count": mobile.get("nested_menu_item_count", 0),
            "interpretation": (
                "Nested mobile menu structure is present; assess depth, labeling, hierarchy, and visitor effort."
                if mobile.get("has_nested_submenus") == "yes" else
                "No nested mobile menu structure was found in the captured DOM inventory."
                if mobile.get("has_nested_submenus") == "no" else
                "Mobile navigation structure could not be established from the available DOM inventory."
            )
        },
        "ocr_crosscheck": {"desktop_header_navigation": desktop_ocr,
                           "mobile_header_navigation": mobile_ocr},
        "scoring_policy": "Navigation is diagnostic evidence mapped primarily to existing layout_mobile. A single clear submenu earns no deduction. A confirmed multi-level nested mobile menu that materially increases visitor effort is a distinct proposed nested_mobile_navigation defect with a 5-point additional deduction target within layout_mobile, additive to other independent mobile defects and subject to the existing factor cap. Require evidence of impact, not depth alone; do not double-count the same defect. Dated styling belongs to design_freshness only when multiple independent visual cues support it. This is proposed calibration guidance only until the pinned v25 scorer is explicitly updated and tested.",
        "limits": "A single submenu is not automatically poor UX. Multiple levels, unclear category/destination hierarchy, excessive menu height/density, tiny controls, or difficult dismissal may create usability concerns. OCR confirms visible labels only; DOM establishes hierarchy and measured styles. Expansion is attempted only for an explicit aria-controls/aria-expanded navigation button and must be restored; untested or dynamically generated states remain unknown."
    }
