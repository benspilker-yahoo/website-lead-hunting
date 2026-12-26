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

def collect_navigation_quality_evidence(dom: dict, views: dict, mobile_interaction: dict | None = None) -> dict:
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
    mobile_interaction = mobile_interaction if isinstance(mobile_interaction, dict) else {}
    def _verified_panel_state(item: dict) -> bool:
        panel = item.get("controlled_panel") or {}
        transition = item.get("expansion_evidence") or {}
        return bool(
            item.get("status") == "expanded"
            and panel.get("id")
            and panel.get("visible") is True
            and isinstance(panel.get("labels"), list)
            and panel.get("labels")
            and transition.get("url_unchanged") is True
            and (transition.get("aria_expanded_transition") is True
                 or transition.get("controlled_panel_visibility_transition") is True)
            and transition.get("page_wide_link_delta_used_as_proof") is False
        )

    # Deduplicate the same control/panel/path observed more than once in one capture.
    unique_states = {}
    rejected_expanded_count = 0
    for item in (mobile_interaction.get("submenu_states") or []):
        if not isinstance(item, dict):
            continue
        if item.get("status") != "expanded":
            continue
        if not _verified_panel_state(item):
            rejected_expanded_count += 1
            continue
        panel = item.get("controlled_panel") or {}
        key = (item.get("replicate_id"),
               tuple(item.get("parent_path") or []),
               str(item.get("label") or "").casefold(),
               str(panel.get("id") or ""))
        unique_states.setdefault(key, item)
    expanded_states = list(unique_states.values())
    crosscheck = mobile_interaction.get("ocr_dom_crosscheck") or {}
    ocr_records = {(x.get("screenshot_directory") or "", x.get("screenshot")): x
                   for x in (crosscheck.get("screenshots") or [])
                   if isinstance(x, dict) and x.get("screenshot")}
    capture_fingerprint = mobile_interaction.get("capture_fingerprint")
    crosscheck_bound = bool(capture_fingerprint and crosscheck.get("capture_fingerprint") == capture_fingerprint)
    reconciled_states = []
    ocr_rejected_state_count = 0
    for item in expanded_states:
        ocr = ocr_records.get((item.get("screenshot_directory") or "", item.get("screenshot"))) or {}
        ocr_matches = (crosscheck_bound and ocr.get("status") == "matching"
                       and ocr.get("parent_path") == (item.get("parent_path") or []))
        if ocr_matches:
            item = dict(item)
            item["panel_ocr_reconciliation"] = {
                "status": "reconciled", "screenshot": item.get("screenshot"),
                "matching_label_count": ocr.get("matching_label_count"),
                "dom_only_label_count": ocr.get("dom_only_label_count"),
                "ocr_word_count": ocr.get("ocr_word_count"),
                "ocr_mean_confidence": ocr.get("ocr_mean_confidence"),
            }
            reconciled_states.append(item)
        else:
            ocr_rejected_state_count += 1
    expanded_states = reconciled_states
    replicate_observations = mobile_interaction.get("replicate_observations") or []
    replicate_ids = [x.get("replicate_id") for x in replicate_observations
                     if isinstance(x, dict) and x.get("replicate_id") is not None]
    replicate_fingerprints = [x.get("capture_fingerprint") for x in replicate_observations
                              if isinstance(x, dict) and x.get("capture_fingerprint")]
    three_independent_replicates = bool(
        len(replicate_observations) == 3
        and len(set(replicate_ids)) == 3
        and len(set(replicate_fingerprints)) == 3
        and all(x.get("independent_capture") is True for x in replicate_observations)
        and all(x.get("status") in {"completed", "partial"} for x in replicate_observations)
        and all(x.get("main_menu_opened") is True for x in replicate_observations)
        and all(x.get("panel_ocr_reconciled") is True for x in replicate_observations)
    )
    path_sets = []
    for observation in replicate_observations:
        path_sets.append({
            (tuple(x.get("parent_path") or []),
             str(x.get("label") or "").casefold(),
             str(x.get("controlled_panel_id") or ""))
            for x in observation.get("verified_nested_paths") or []
        })
    common_paths = set.intersection(*path_sets) if len(path_sets) == 3 else set()
    any_paths = set.union(*path_sets) if path_sets else set()
    if three_independent_replicates and common_paths:
        replicate_status = "consistent"
    elif three_independent_replicates and not any_paths:
        replicate_status = "no_nested_path_observed"
    elif len(replicate_observations) == 3:
        replicate_status = "inconsistent"
    else:
        replicate_status = "pending"
    common_path_states = [
        x for x in expanded_states
        if (tuple(x.get("parent_path") or []),
            str(x.get("label") or "").casefold(),
            str((x.get("controlled_panel") or {}).get("id") or "")) in common_paths
        and int(x.get("depth") or 0) >= 2
    ]
    nested_states = common_path_states
    touch_method = mobile_interaction.get("activation_method") == "playwright_touchscreen_tap"
    main_menu_verified = bool(three_independent_replicates and
                              all(x.get("main_menu_opened") is True for x in replicate_observations))
    nested_interaction = {
        "status": "verified" if nested_states and touch_method and replicate_status == "consistent" else
                  "single_level_only" if main_menu_verified and touch_method and replicate_status == "no_nested_path_observed" else
                  "inconclusive" if mobile_interaction else "not_available",
        "activation_method": mobile_interaction.get("activation_method"),
        "menu_control": mobile_interaction.get("menu_control") or {},
        "touch_activation_verified": bool(main_menu_verified and touch_method),
        "nested_expansion_verified": bool(nested_states and touch_method),
        "navigation_depth": mobile_interaction.get("navigation_depth"),
        "expanded_disclosure_count": len(expanded_states),
        "rejected_unverified_expanded_state_count": rejected_expanded_count,
        "rejected_unreconciled_panel_ocr_count": ocr_rejected_state_count,
        "verified_nested_paths": [
            {"label": x.get("label"), "depth": x.get("depth"),
             "parent_path": x.get("parent_path") or [],
             "controlled_panel_id": (x.get("controlled_panel") or {}).get("id"),
             "panel_bounds": (x.get("controlled_panel") or {}).get("bounds"),
             "panel_dom_labels": ((x.get("controlled_panel") or {}).get("labels") or [])[:40],
             "visible_navigation_labels": (x.get("visible_navigation_labels") or [])[:40],
             "expansion_evidence": x.get("expansion_evidence") or {},
             "panel_ocr_reconciliation": x.get("panel_ocr_reconciliation") or {},
             "touch_target_geometry": x.get("touch_target_geometry") or {},
             "screenshot": x.get("screenshot")}
            for x in nested_states[:20]
        ],
        "replicate_consistency": {
            "status": replicate_status,
            "required_independent_replicates": 3,
            "observed_replicates": len(replicate_observations),
            "consistent_nested_path_count": len(common_paths),
            "independent_capture_fingerprints": len(set(replicate_fingerprints)),
            "note": "A nested path is verified only when the same parent path, control label, and controlled panel ID are independently observed and panel-OCR-reconciled in all three browser reload captures."
        },
        "ocr_dom_crosscheck": mobile_interaction.get("ocr_dom_crosscheck") or {},
        "capture_fingerprint": mobile_interaction.get("capture_fingerprint"),
        "capture_binding": mobile_interaction.get("capture_binding"),
        "screenshots": (mobile_interaction.get("screenshots") or [])[:20],
        "diagnostic_only": True,
        "scoring_eligibility": "diagnostic_only",
        "provider_prompt_inclusion": True,
        "score_aggregation_inclusion": False,
    }
    return {
        "schema_version": "navigation-quality-evidence-v1",
        "assessment_scope": "diagnostic_only_not_a_new_scored_factor",
        "by_viewport": {"desktop": desktop, "mobile": mobile},
        "mobile_nested_navigation": {
            "state": mobile.get("has_nested_submenus", "unknown"),
            "maximum_depth": mobile.get("max_menu_depth"),
            "nested_menu_item_count": mobile.get("nested_menu_item_count", 0),
            "interaction_verification": nested_interaction,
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
        "limits": "A single submenu is not automatically poor UX. Multiple levels, unclear category/destination hierarchy, excessive menu height/density, tiny controls, or difficult dismissal may create usability concerns. OCR confirms visible labels only; DOM establishes hierarchy and measured styles. Touch-expanded states are accepted only when the same mobile capture session records Playwright touchscreen taps, a verified expansion transition, panel-specific screenshot/OCR reconciliation, and capture fingerprint binding. Failed, ambiguous, or untested states remain inconclusive."
    }
