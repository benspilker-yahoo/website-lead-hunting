"""Evidence collector for six-dimension website design-freshness review.

This module measures observable DOM/CSS and viewport facts. It deliberately
produces evidence inventories, not an age prediction, severity, or score.
"""
from __future__ import annotations

import re
from collections import Counter
from statistics import median


DIMENSIONS = (
    "visual_hierarchy_composition",
    "typography",
    "component_consistency",
    "layout_conventions",
    "color_visual_consistency",
    "contemporary_presentation_patterns",
)


def _number(value):
    match = re.search(r"-?\d+(?:\.\d+)?", str(value or ""))
    return float(match.group(0)) if match else None


def _style(item):
    return item.get("computedStyle") or item.get("style") or item.get("parentStyle") or item


def _box(item):
    return item.get("box") or item.get("rendered") or {}


def _viewport(snapshot):
    return snapshot.get("viewport") or {}



STYLE_PROFILE_FIELDS = (
    "fontFamily", "fontSize", "fontWeight", "lineHeight", "letterSpacing",
    "textTransform", "textAlign", "display", "position", "width", "maxWidth",
    "margin", "padding", "gap", "background", "backgroundColor",
    "backgroundImage", "border", "borderRadius", "boxShadow",
)

def _distribution(items, key):
    values = [str(_style(item).get(key) or "").strip() for item in items]
    values = [value for value in values if value and value.lower() not in {"none", "normal", "auto"}]
    counts = Counter(values)
    return {"sample_count": len(values), "distinct_value_count": len(counts),
            "most_common": [{"value": value, "count": count} for value, count in counts.most_common(8)]}

def _measured_style_profile(headings, blocks, sections, controls, images):
    groups = {"headings": headings, "text_blocks": blocks, "sections": sections,
              "controls": controls, "images": images}
    profile = {group: {field: _distribution(items, field) for field in STYLE_PROFILE_FIELDS
                       if any(_style(item).get(field) not in (None, "") for item in items)}
               for group, items in groups.items()}
    all_items = headings + blocks + sections + controls + images
    displays = [str(_style(item).get("display") or "").lower() for item in all_items]
    positions = [str(_style(item).get("position") or "").lower() for item in all_items]
    backgrounds = [str(_style(item).get("backgroundImage") or "").lower() for item in all_items]
    spacing = []
    for item in all_items:
        style = _style(item)
        for field in ("margin", "padding", "gap"):
            value = str(style.get(field) or "").strip()
            if value and value not in {"0px", "0px 0px 0px 0px"}:
                spacing.append({"property": field, "value": value})
    spacing_counts = Counter((x["property"], x["value"]) for x in spacing)
    return {
        "groups": profile,
        "layout_technique_counts": {
            "css_grid_elements": sum("grid" in value for value in displays),
            "flex_elements": sum("flex" in value for value in displays),
            "fixed_positioned_elements": positions.count("fixed"),
            "sticky_positioned_elements": positions.count("sticky"),
            "absolute_positioned_elements": positions.count("absolute"),
        },
        "background_treatment_counts": {
            "gradient_backgrounds": sum("gradient(" in value for value in backgrounds),
            "image_backgrounds": sum(bool(value) and value != "none" and "gradient(" not in value for value in backgrounds),
        },
        "spacing_value_sample_count": len(spacing),
        "spacing_value_distinct_count": len(spacing_counts),
        "most_repeated_spacing_values": [
            {"property": key[0], "value": key[1], "count": count}
            for key, count in spacing_counts.most_common(12)
        ],
        "interpretation_guard": (
            "These are descriptive measurements only. Grid/flex use, serif fonts, gradients, "
            "simple controls, low style diversity, or any single CSS choice are not inherently "
            "modern or dated. Interpret combinations in their named page context."
        ),
    }

def collect_design_freshness_evidence(dom_snapshots: dict, capture_metadata: dict | None = None) -> dict:
    """Return six independent evidence areas with explicit coverage and limits."""
    dom_snapshots = dom_snapshots or {}
    by_viewport = {}
    observations = {name: [] for name in DIMENSIONS}

    for viewport_name in ("desktop", "mobile"):
        snapshot = dom_snapshots.get(viewport_name) or {}
        headings = snapshot.get("headings") or []
        blocks = snapshot.get("text_blocks") or []
        links = snapshot.get("links") or []
        navs = snapshot.get("navs") or []
        sections = snapshot.get("sections") or []
        images = snapshot.get("images") or []
        controls = [item for item in links
                    if str(item.get("tag") or "").upper() in
                    {"A", "BUTTON", "INPUT", "TEXTAREA", "SELECT"}]
        # A mobile screenshot can be physically 390px wide while a missing
        # viewport meta tag leaves the CSS layout viewport at a desktop width.
        # Keep those coordinate systems separate; never call the latter a
        # responsive mobile viewport.
        fallback_viewport = _viewport(snapshot)
        capture_viewport = snapshot.get("capture_viewport") or fallback_viewport
        layout_viewport = snapshot.get("layout_viewport") or fallback_viewport
        visual_viewport = snapshot.get("visual_viewport") or {}
        capture_width = _number(capture_viewport.get("width"))
        capture_height = _number(capture_viewport.get("height"))
        layout_width = _number(layout_viewport.get("width"))
        layout_height = _number(layout_viewport.get("height"))
        width = capture_width if capture_width is not None else layout_width
        doc_width = _number((snapshot.get("document") or {}).get("width"))
        doc_height = _number((snapshot.get("document") or {}).get("height"))
        scale = _number(visual_viewport.get("scale"))
        if scale is None and capture_width and layout_width:
            scale = capture_width / layout_width
        scale = scale if scale and scale > 0 else 1.0
        scaled_desktop_layout = bool(
            viewport_name == "mobile" and capture_width and layout_width
            and layout_width > capture_width * 1.2 and scale < 0.85
        )

        font_sizes = [_number(_style(item).get("fontSize")) for item in headings + blocks]
        font_sizes = [value for value in font_sizes if value and value > 0]
        line_ratios = []
        for item in blocks:
            style = _style(item)
            size, line = _number(style.get("fontSize")), _number(style.get("lineHeight"))
            if size and line and size > 0:
                line_ratios.append(round(line / size, 3))
        families = Counter(
            re.sub(r"""["']""", "", str(_style(item).get("fontFamily") or "").split(",")[0]).strip().casefold()
            for item in headings + blocks if _style(item).get("fontFamily")
        )
        color_values = []
        for item in headings + blocks + sections + controls:
            style = _style(item)
            for key in ("color", "backgroundColor", "background", "borderColor"):
                value = str(style.get(key) or "").strip().lower()
                if value and value not in {"transparent", "rgba(0, 0, 0, 0)", "none"}:
                    color_values.append((key, value))
        color_distribution = Counter(color_values)
        contrast = [_number(item.get("contrastRatio")) for item in blocks]
        contrast = [value for value in contrast if value is not None]
        nav_links = [link for nav in navs for link in (nav.get("links") or [])]
        if not nav_links:
            # Preserve evidence from non-semantic navigation rows.
            rows = {}
            for item in links:
                box = _box(item)
                if str(item.get("tag") or "").upper() == "A" and _number(box.get("y")) is not None:
                    y = _number(box.get("y"))
                    if y <= (width or 0) * 0.45:
                        rows.setdefault(round(y / 20), []).append(item)
            nav_links = max(rows.values(), key=len, default=[])
        container_widths = [_number(_box(item).get("width")) for item in sections]
        container_widths = [value for value in container_widths if value and value > 0]
        control_styles = []
        for item in controls:
            style = _style(item)
            control_styles.append({
                "background": str(style.get("background") or style.get("backgroundColor") or "").strip().lower(),
                "border": str(style.get("border") or "").strip().lower(),
                "radius": str(style.get("borderRadius") or "").strip().lower(),
                "shadow": str(style.get("boxShadow") or "").strip().lower(),
                "padding": str(style.get("padding") or "").strip().lower(),
            })
        style_signatures = Counter(tuple(sorted(item.items())) for item in control_styles)
        repeated_control_styles = max(style_signatures.values(), default=0)
        image_boxes = [_box(item) for item in images]
        rendered_images = sum(1 for box in image_boxes
                              if (_number(box.get("width")) or 0) > 0 and (_number(box.get("height")) or 0) > 0)

        viewport_data = {
            "viewport_width": width,
            "capture_viewport_width": capture_width,
            "capture_viewport_height": capture_height,
            "layout_viewport_width": layout_width,
            "layout_viewport_height": layout_height,
            "visual_viewport_scale": round(scale, 4),
            "desktop_width_scaled_to_mobile": scaled_desktop_layout,
            "effective_font_size_median_px": round(median(font_sizes) * scale, 2) if font_sizes else None,
            "effective_font_size_min_px": round(min(font_sizes) * scale, 2) if font_sizes else None,
            "effective_font_size_max_px": round(max(font_sizes) * scale, 2) if font_sizes else None,
            "document_width": doc_width,
            "document_height": doc_height,
            "heading_count": len(headings),
            "text_block_count": len(blocks),
            "section_count": len(sections),
            "navigation_link_count": len(nav_links),
            "control_count": len(controls),
            "rendered_image_count": rendered_images,
            "font_size_sample_count": len(font_sizes),
            "font_size_min_px": min(font_sizes) if font_sizes else None,
            "font_size_median_px": round(median(font_sizes), 2) if font_sizes else None,
            "font_size_max_px": max(font_sizes) if font_sizes else None,
            "font_family_distribution": dict(families.most_common(8)),
            "line_height_ratio_median": round(median(line_ratios), 3) if line_ratios else None,
            "contrast_sample_count": len(contrast),
            "contrast_below_4_5_count": sum(1 for value in contrast if value < 4.5),
            "computed_color_sample_count": len(color_values),
            "computed_color_value_count": len(set(color_values)),
            "computed_color_distribution": {key + ":" + value: count for (key, value), count in color_distribution.most_common(16)},
            "section_container_width_sample_count": len(container_widths),
            "section_container_width_median_px": round(median(container_widths), 1) if container_widths else None,
            "control_style_signature_count": len(style_signatures),
            "most_common_control_style_share": round(repeated_control_styles / len(control_styles), 3) if control_styles else None,
            "horizontal_overflow_px": round(max(0, (doc_width or 0) - (layout_width or width or 0)) * scale)
                if (layout_width or width) and doc_width else None,
            "horizontal_overflow_css_px": max(0, (doc_width or 0) - (layout_width or width or 0))
                if (layout_width or width) and doc_width else None,
        }
        viewport_data["measured_style_profile"] = _measured_style_profile(headings, blocks, sections, controls, images)
        by_viewport[viewport_name] = viewport_data

        # Pair heading and body geometry/styles; one-heading sites still
        # provide a useful hierarchy inventory without implying quality.
        heading_sizes = [_number(_style(item).get("fontSize")) for item in headings]
        heading_sizes = [value for value in heading_sizes if value and value > 0]
        heading_body_ratio = (median(heading_sizes) / median(font_sizes)
                              if heading_sizes and font_sizes else None)
        positioned = [item for item in headings + blocks if _box(item)]
        if headings and len(blocks) >= 4 and heading_body_ratio is not None:
            observations["visual_hierarchy_composition"].append({
                "viewport": viewport_name,
                "finding": "heading_body_hierarchy_and_composition_sample",
                "evidence": (f"{len(headings)} heading elements and {len(blocks)} body text elements; "
                             f"median heading/body font-size ratio {heading_body_ratio:.2f}; "
                             f"{len(positioned)} elements expose layout boxes."),
                "measurements": {"heading_count": len(headings), "body_text_count": len(blocks),
                                 "heading_body_font_size_ratio": round(heading_body_ratio, 3),
                                 "positioned_element_count": len(positioned),
                                 "heading_tags": dict(Counter(str(x.get("tag") or "").upper() for x in headings))},
            })
        if len(font_sizes) >= 6:
            observations["typography"].append({
                "viewport": viewport_name,
                "finding": "computed_typography_sample",
                "evidence": f"{len(font_sizes)} elements; median font size {median(font_sizes):.1f}px; {len(families)} first-choice font families.",
                "measurements": {"font_sizes_px": font_sizes[:100], "font_families": dict(families)},
            })
        if len(control_styles) >= 3:
            observations["component_consistency"].append({
                "viewport": viewport_name,
                "finding": "interactive_control_style_sample",
                "evidence": f"{len(control_styles)} controls expose computed style signatures; most common signature covers {repeated_control_styles / len(control_styles):.0%}.",
                "measurements": {"control_count": len(control_styles), "style_signature_count": len(style_signatures),
                                 "most_common_style_share": round(repeated_control_styles / len(control_styles), 3)},
            })
        if width and doc_width:
            observations["layout_conventions"].append({
                "viewport": viewport_name,
                "finding": "viewport_and_document_geometry",
                "evidence": (
                    f"Physical capture viewport {width:g}px; CSS layout viewport "
                    f"{(layout_width or width):g}px; document width {doc_width:g}px; "
                    f"physical horizontal overflow {viewport_data['horizontal_overflow_px']:g}px."
                ),
                "measurements": {
                    "capture_viewport_width": width,
                    "layout_viewport_width": layout_width or width,
                    "document_width": doc_width,
                    "horizontal_overflow_px": viewport_data["horizontal_overflow_px"],
                    "visual_viewport_scale": round(scale, 4),
                    "desktop_width_scaled_to_mobile": scaled_desktop_layout,
                },
            })
        if scaled_desktop_layout:
            observations["layout_conventions"].append({
                "viewport": viewport_name,
                "finding": "desktop_layout_scaled_to_physical_mobile_viewport",
                "evidence": (
                    f"Physical mobile capture is {capture_width:g}px wide, but the CSS layout "
                    f"viewport is {layout_width:g}px and visual viewport scale is {scale:.4f}; "
                    f"the desktop-width page is scaled down rather than reflowed for mobile. "
                    f"Median computed text size {median(font_sizes):.1f}px renders at approximately "
                    f"{median(font_sizes) * scale:.1f}px."
                ) if font_sizes else (
                    f"Physical mobile capture is {capture_width:g}px wide, CSS layout viewport "
                    f"is {layout_width:g}px, and visual viewport scale is {scale:.4f}; "
                    "desktop-width content is scaled down rather than reflowed."
                ),
                "measurements": {
                    "capture_viewport_width": capture_width,
                    "layout_viewport_width": layout_width,
                    "visual_viewport_scale": round(scale, 4),
                    "desktop_width_scaled_to_mobile": True,
                    "effective_font_size_median_px": round(median(font_sizes) * scale, 2) if font_sizes else None,
                },
            })
        if contrast or len(color_values) >= 5:
            observations["color_visual_consistency"].append({
                "viewport": viewport_name,
                "finding": "computed_color_and_contrast_sample",
                "evidence": (f"{len(color_values)} computed foreground/background/border color samples across "
                             f"{len(set(color_values))} distinct values; {len(contrast)} text contrast samples, "
                             f"{sum(1 for value in contrast if value < 4.5)} below 4.5:1."),
                "measurements": {"color_sample_count": len(color_values),
                                 "distinct_color_values": len(set(color_values)),
                                 "color_distribution": {key + ":" + value: count for (key, value), count in color_distribution.most_common(16)},
                                 "contrast_sample_count": len(contrast),
                                 "below_4_5_count": sum(1 for value in contrast if value < 4.5),
                                 "minimum_contrast": min(contrast) if contrast else None},
            })
        # Semantic section tags are often absent. Keep their count honest,
        # and separately expose vertical content-region proxies.
        y_values = [_number(_box(item).get("y")) for item in headings + blocks + images]
        y_values = [value for value in y_values if value is not None]
        region_proxy_count = len({int(value // 700) for value in y_values})
        if headings or nav_links or sections or rendered_images or blocks:
            observations["contemporary_presentation_patterns"].append({
                "viewport": viewport_name,
                "finding": "page_presentation_inventory",
                "evidence": (f"Captured {len(headings)} headings, {len(nav_links)} navigation links, "
                             f"{len(sections)} semantic section elements, {region_proxy_count} "
                             f"vertical content-region proxies, and {rendered_images} rendered images."),
                "measurements": {"headings": len(headings), "navigation_links": len(nav_links),
                                 "semantic_sections": len(sections),
                                 "content_region_proxies": region_proxy_count,
                                 "rendered_images": rendered_images},
            })

    dimensions = {}
    for name in DIMENSIONS:
        items = observations[name]
        dimensions[name] = {
            "status": "evidence_available" if items else "insufficient_evidence",
            "observation_count": len(items),
            "observations": items,
        }
    available = [name for name, value in dimensions.items() if value["status"] == "evidence_available"]
    return {
        "schema_version": "design_freshness_evidence_v1",
        "status": "evidence_collected" if available else "insufficient_evidence",
        "assessment": "not_scored",
        "calibration": {"status": "not_calibrated", "human_labeled_reference_count": 0},
        "dimension_count": len(DIMENSIONS),
        "dimensions_with_evidence": len(available),
        "dimensions": dimensions,
        "by_viewport": by_viewport,
        "capture_view_count": len((capture_metadata or {}).get("views") or []),
        "evidence_sources": ["browser_dom", "computed_css", "desktop_mobile_geometry"],
        "evaluation_dimensions": {
            "visual_hierarchy_composition": "heading/body scale, text hierarchy, section and image geometry",
            "typography": "font families, sizes, weights, line heights, letter spacing and text transforms",
            "component_consistency": "repeated control and section style signatures",
            "layout_conventions": "grid/flex/positioning patterns, widths, spacing and responsive overflow",
            "color_visual_consistency": "computed foreground/background/border palette and gradient/image surfaces",
            "contemporary_presentation_patterns": "combined responsive behavior, composition and component treatment; no single technology is a freshness proxy",
        },
        "limits": (
            "This collector inventories six independent dimensions of measurable design evidence for a text-only contextual evaluator. "
            "It does not infer design age or assign severity by itself. Unsupported or incomplete patterns remain uncertain; "
            "individual CSS choices are not inherently dated."
        ),
    }
