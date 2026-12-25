"""Map DOM image rectangles to the best matching viewport screenshot without duplicate counting."""
from __future__ import annotations

STANDARD_VIEWS = {
    "desktop_top", "desktop_mid", "desktop_lower", "desktop_bottom",
    "mobile_top", "mobile_mid", "mobile_lower", "mobile_bottom",
}

def map_image_regions(capture_metadata, browser_dom_ground_truth, min_visible_px=24):
    """Return one best-visible crop per DOM image instance and viewport.

    DOM rendered y coordinates are document coordinates. Capture view scroll_y_px
    converts them to screenshot coordinates. Repeated appearances across captures
    are deduplicated by viewport + DOM index + src, retaining the largest visible crop.
    """
    captures = capture_metadata.get("views") or []
    selected = {}
    diagnostics = {"capture_view_count": 0, "candidate_intersections": 0,
                   "deduplicated_reappearances": 0, "unmapped_reason": None}
    for capture in captures:
        view = str(capture.get("view") or "")
        if view not in STANDARD_VIEWS:
            continue
        viewport = "desktop" if view.startswith("desktop_") else "mobile"
        viewport_box = capture.get("viewport") or {}
        frame_w, frame_h = int(viewport_box.get("width") or 0), int(viewport_box.get("height") or 0)
        if frame_w <= 0 or frame_h <= 0:
            continue
        diagnostics["capture_view_count"] += 1
        snapshot = browser_dom_ground_truth.get(viewport) or {}
        layout_viewport = snapshot.get("layout_viewport") or snapshot.get("viewport") or viewport_box
        layout_w = max(1, int(layout_viewport.get("width") or frame_w))
        layout_h = max(1, int(layout_viewport.get("height") or frame_h))
        scale_x, scale_y = frame_w / layout_w, frame_h / layout_h
        scroll_y_css = int(capture.get("scroll_y_px") or capture.get("actual_scroll_y_px") or 0)
        scroll_y = int(round(scroll_y_css * scale_y))
        for index, item in enumerate(snapshot.get("images") or []):
            # Exclude brand marks and floating utility widgets from photographic
            # quality evidence. They remain represented in the DOM audit.
            alt = str(item.get("alt") or "").strip().casefold()
            src = str(item.get("src") or "").casefold()
            if ("logo" in alt or "accessibility" in src or "chat_icon" in src
                    or "accessibility_icon" in src):
                continue
            box = item.get("rendered") or {}
            layout_x, layout_y = int(box.get("x") or 0), int(box.get("y") or 0)
            layout_w_px, layout_h_px = int(box.get("width") or 0), int(box.get("height") or 0)
            x, y = int(round(layout_x * scale_x)), int(round(layout_y * scale_y))
            w, h = int(round(layout_w_px * scale_x)), int(round(layout_h_px * scale_y))
            left, right = max(0, x), min(frame_w, x + w)
            top, bottom = max(0, y - scroll_y), min(frame_h, y - scroll_y + h)
            crop_w, crop_h = right - left, bottom - top
            if crop_w < min_visible_px or crop_h < min_visible_px:
                continue
            diagnostics["candidate_intersections"] += 1
            key = (viewport, index, str(item.get("src") or ""))
            record = {"view": view, "viewport": viewport, "image_index": index,
                      "image": item, "screenshot_file": str(capture.get("file") or (view + ".jpg")),
                      "source_top_px": scroll_y,
                      "visible_crop_px": {"x": left, "y": top, "width": crop_w, "height": crop_h},
                      "rendered_box_document_px": {"x": x, "y": y, "width": w, "height": h},
                      "rendered_box_layout_css_px": {"x": layout_x, "y": layout_y,
                          "width": layout_w_px, "height": layout_h_px},
                      "coordinate_scale": {"x": round(scale_x, 6), "y": round(scale_y, 6)},
                      "visible_area_px": crop_w * crop_h,
                      "visible_coverage_ratio": round((crop_w * crop_h) / max(1, w * h), 4)}
            previous = selected.get(key)
            if previous is None or record["visible_area_px"] > previous["visible_area_px"]:
                if previous is not None:
                    diagnostics["deduplicated_reappearances"] += 1
                selected[key] = record
            else:
                diagnostics["deduplicated_reappearances"] += 1
    records = list(selected.values())
    diagnostics["unmapped_reason"] = None if records else (
        "No standard capture views or no DOM image rectangles intersected a screenshot viewport.")
    return records, diagnostics
