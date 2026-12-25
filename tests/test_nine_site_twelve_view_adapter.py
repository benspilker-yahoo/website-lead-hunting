from pathlib import Path
import hashlib

from PIL import Image

import nine_site_twelve_view_adapter as adapter
from nine_site_twelve_view_adapter import (
    VIEWS, SCHEMA_VERSION, sha256, safe_http_url,
    PRIMARY_VIEWPORT_VIEWS, BOTTOM_DETAIL_VIEWS, DERIVED_ONLY_VIEWS,
    OCR_INPUT_VIEWS, _prepare_pilot_evidence, _safe_resource_ref, _scroll_positions,
    _scroll_position_for_fraction, _select_visible_navigation_candidate,
    _mobile_layout_geometry,
)


def test_exact_twelve_view_contract():
    assert len(VIEWS) == 12
    assert len(set(VIEWS)) == 12
    assert VIEWS == (
        "desktop_top", "desktop_mid", "desktop_lower", "desktop_bottom",
        "mobile_top", "mobile_mid", "mobile_lower", "mobile_bottom",
        "desktop_scroll_sequence", "mobile_scroll_sequence",
        "desktop_bottom_text_detail", "mobile_bottom_text_detail",
    )


def test_sha256_is_content_addressed(tmp_path: Path):
    path = tmp_path / "capture.jpg"
    path.write_bytes(b"capture-bytes")
    assert sha256(path) == hashlib.sha256(b"capture-bytes").hexdigest()


def test_url_validation_rejects_non_http_credentials_and_private_hosts(monkeypatch):
    monkeypatch.setattr(adapter, "is_public_host", lambda host: True)
    assert safe_http_url("https://example.org/") == "https://example.org/"
    for value in ("file:///etc/passwd", "https://user:pass@example.org/"):
        try:
            safe_http_url(value)
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted unsafe URL: {value}")


def test_schema_version_is_explicit():
    assert SCHEMA_VERSION == "nine-site-twelve-view-capture-v3"


def test_scored_capture_profile_matches_verified_creative_stone_capture():
    from mobile_emulation import mobile_context_options, mobile_emulation_metadata

    assert adapter.VIEWPORTS["desktop"] == {"width": 1440, "height": 1000}
    assert adapter.VIEWPORTS["mobile"] == {"width": 390, "height": 844}
    options = mobile_context_options("132.0.6834.0", ignore_https_errors=False)
    metadata = mobile_emulation_metadata("132.0.6834.0")
    assert options["viewport"] == {"width": 390, "height": 844}
    assert options["screen"] == {"width": 390, "height": 844}
    assert options["device_scale_factor"] == 1
    assert options["is_mobile"] is True
    assert options["has_touch"] is True
    assert "Android 14; SM-S921U" in options["user_agent"]
    assert metadata["model"] == "SM-S921U"
    assert metadata["forced_viewport_meta"] is False


def test_private_ip_literals_are_rejected():
    for value in ("http://127.0.0.1/", "http://10.0.0.5/", "http://169.254.169.254/"):
        try:
            safe_http_url(value)
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted non-public destination: {value}")


def _synthetic_packet():
    views = {}
    for name in OCR_INPUT_VIEWS:
        width, height = (1440, 1000) if name.startswith("desktop") else (390, 844)
        if name in BOTTOM_DETAIL_VIEWS:
            height = round(height * 0.42)
        views[name] = {
            "view": name,
            "dimensions_px": [width, height],
            "ocr_text": "High Noise",
            "ocr_word_count": 2,
            "ocr_mean_confidence": 57.5,
            "ocr_words": [
                {"text": "High", "confidence": 90.0, "box_px": [10, 20, 30, 12], "ocr_pass": "psm11"},
                {"text": "Noise", "confidence": 25.0, "box_px": [50, 40, 35, 12], "ocr_pass": "psm6"},
            ],
            "regional_crops": [
                {"crop_id": f"old_region_{i}", "bounds_px": [0, i * 100, width, 200],
                 "ocr_word_count": 1, "ocr_mean_confidence": 80.0,
                 "ocr_text": "High", "ocr_words": [
                     {"text": "High", "confidence": 80.0, "box_px": [10, 20, 30, 12]}
                 ]}
                for i in range(4)
            ],
            "regional_crop_count": 4,
        }
    return {
        "evidence_mode": "legacy",
        "views": views,
        "browser_dom_ground_truth": {
            "mobile": {
                "viewport": {"width": 390, "height": 844},
                "document": {"width": 390, "height": 1800},
                "links": [
                    {"tag": "A", "text": "Call", "box": {"x": 4, "y": 4, "width": 30, "height": 20}},
                    {"tag": "BUTTON", "text": "Menu", "box": {"x": 5, "y": 30, "width": 48, "height": 48}},
                ],
                "headings": [{"tag": "H1", "text": "Title", "box": {"x": 10, "y": 100, "width": 300, "height": 30}}],
                "text_blocks": [],
                "sections": [],
            }
        },
    }


def _synthetic_manifest():
    desktop = [{"view": f"desktop_{part}", "scroll_y_px": index * 100}
               for index, part in enumerate(("top", "mid", "lower", "bottom"))]
    mobile = [{"view": f"mobile_{part}", "scroll_y_px": index * 120}
              for index, part in enumerate(("top", "mid", "lower", "bottom"))]
    return {"desktop": {"captures": desktop}, "mobile": {"captures": mobile}}


def test_pilot_selects_psm11_and_retains_psm6_as_alternative(tmp_path: Path):
    packet = _synthetic_packet()
    for name in DERIVED_ONLY_VIEWS:
        Image.new("RGB", (100, 100), "white").save(tmp_path / f"{name}.jpg")
    prepared = _prepare_pilot_evidence(packet, {"broken_images": {"state": "assessed"}},
                                      _synthetic_manifest(), tmp_path)
    view = prepared["views"]["desktop_mid"]
    assert [word["text"] for word in view["ocr_words"]] == ["High"]
    assert [word["text"] for word in view["alternate_ocr_words"]] == ["Noise"]
    assert view["ocr_mean_confidence"] == 90.0
    assert view["ocr_pass_selection"]["primary"] == "psm11"
    assert view["regional_crops"][0]["crop_id"] == "viewport_top_band"
    assert view["regional_crops"][0]["region_type"] == "fixed_viewport_band_not_semantic_element"


def test_derived_contact_sheets_are_not_ocr_sources(tmp_path: Path):
    packet = _synthetic_packet()
    for name in DERIVED_ONLY_VIEWS:
        Image.new("RGB", (100, 100), "white").save(tmp_path / f"{name}.jpg")
    prepared = _prepare_pilot_evidence(packet, {}, _synthetic_manifest(), tmp_path)
    for name in DERIVED_ONLY_VIEWS:
        view = prepared["views"][name]
        assert view["ocr_status"] == "excluded_derived_contact_sheet"
        assert view["ocr_word_count"] == 0
        assert view["regional_crops"] == []
    assert prepared["capture_view_inventory"] == list(VIEWS)
    assert prepared["ocr_structural_checks"]["derived_contact_sheets_excluded_from_ocr"] == list(DERIVED_ONLY_VIEWS)


def test_document_coordinates_and_footer_detail_offset_are_preserved(tmp_path: Path):
    packet = _synthetic_packet()
    for name in DERIVED_ONLY_VIEWS:
        Image.new("RGB", (100, 100), "white").save(tmp_path / f"{name}.jpg")
    manifest = _synthetic_manifest()
    prepared = _prepare_pilot_evidence(packet, {}, manifest, tmp_path)
    desktop_mid = prepared["views"]["desktop_mid"]
    assert desktop_mid["ocr_words"][0]["document_box_px"] == [10, 120, 30, 12]
    desktop_detail = prepared["views"]["desktop_bottom_text_detail"]
    expected_offset = 300 + round(desktop_detail["dimensions_px"][1] * (0.58 / 0.42))
    assert desktop_detail["document_offset_y_px"] == expected_offset
    assert desktop_detail["regional_crops"][0]["crop_id"] == "bottom_detail_full_frame"


def test_mobile_geometry_distinguishes_scaled_layout_from_overflow():
    snapshot = {
        "viewport": {"width": 1160, "height": 2511},
        "layout_viewport": {"width": 1160, "height": 2511},
        "capture_viewport": {"width": 390, "height": 844},
        "document": {"width": 1160, "height": 4612},
        "links": [{"tag":"A","text":"Contact","box":{"x":757,"y":0,"width":129,"height":53}}],
        "headings": [{"tag":"H1","text":"Headline","box":{"x":100,"y":300,"width":960,"height":100}}],
        "text_blocks": [], "sections": [],
    }
    geometry = _mobile_layout_geometry(snapshot)
    assert geometry["viewport_px"] == {"width":390,"height":844}
    assert geometry["layout_viewport_px"] == {"width":1160,"height":2511}
    assert geometry["horizontal_overflow_px"] == 0
    assert geometry["desktop_width_scaled_to_mobile"] is True
    assert geometry["layout_to_capture_scale_factor"]["x"] == 0.3362
    assert geometry["interactive_targets"][0]["box_capture_px"] == {"width":43,"height":18}
    assert geometry["interactive_targets_below_44px_width_or_height"] == 1

def test_mobile_geometry_and_derived_signals_are_populated(tmp_path: Path):
    packet = _synthetic_packet()
    for name in DERIVED_ONLY_VIEWS:
        Image.new("RGB", (100, 100), "white").save(tmp_path / f"{name}.jpg")
    audit = {"hero_media": {"status": "present"}, "broken_images": {"state": "assessed"}}
    prepared = _prepare_pilot_evidence(packet, audit, _synthetic_manifest(), tmp_path)
    geometry = prepared["mobile_layout_geometry"]
    assert geometry["horizontal_overflow_px"] == 0
    assert geometry["interactive_target_count"] == 2
    assert geometry["interactive_targets_below_44px_width_or_height"] == 1
    assert prepared["derived_visual_signals"]["hero_media"] == {"status": "present"}
    assert prepared["evidence_mode"] == "text_only_ocr_dom_cv_no_image_payloads"
    assert prepared["screenshots_sent_to_nim"] is False
    assert prepared["transport_policy"]["image_payloads_sent_to_nim"] is False



def test_resource_diagnostics_strip_query_and_fragment():
    assert _safe_resource_ref("https://cdn.example.org/map?token=secret#section") == "https://cdn.example.org/map"
    assert _safe_resource_ref("https://example.org/a.js?v=123") == "https://example.org/a.js"


def test_scroll_positions_cover_top_mid_lower_and_true_bottom():
    assert _scroll_positions(4939, 900) == [0, 1373, 2747, 4039]
    assert _scroll_positions(844, 900) == [0, 0, 0, 0]
    positions = _scroll_positions(3709, 900)
    assert positions[0] == 0
    assert positions[-1] == 2809
    assert positions == sorted(positions)


def test_capture_positions_are_recomputed_from_latest_height():
    assert _scroll_position_for_fraction(4939, 900, 0.34) == 1373
    assert _scroll_position_for_fraction(4854, 900, 0.34) == 1344
    assert _scroll_position_for_fraction(4854, 900, 1.0) == 3954
    assert _scroll_position_for_fraction(844, 900, 0.68) == 0


def test_navigation_selection_uses_visible_measured_geometry_not_accessible_label():
    inventory = [
        {"index": 0, "label": "X", "rect": {"x": 0, "y": 0, "width": 0, "height": 0},
         "visible": True, "enabled": True, "in_viewport": False, "center_in_viewport": False,
         "pointer_events": "auto", "hit_test_is_control_or_child": False},
        {"index": 1, "label": "Toggle navigation", "rect": {"x": 1300, "y": 20, "width": 40, "height": 32},
         "visible": False, "enabled": True, "in_viewport": True, "center_in_viewport": True,
         "pointer_events": "auto", "hit_test_is_control_or_child": True},
        {"index": 2, "label": "Menu", "rect": {"x": 1100, "y": 20, "width": 48, "height": 40},
         "visible": True, "enabled": True, "in_viewport": True, "center_in_viewport": True,
         "pointer_events": "auto", "hit_test_is_control_or_child": True},
    ]
    chosen = _select_visible_navigation_candidate(inventory)
    assert chosen["index"] == 2


def test_navigation_selection_rejects_occluded_or_zero_size_controls():
    inventory = [
        {"index": 0, "rect": {"x": 100, "y": 10, "width": 40, "height": 30},
         "visible": True, "enabled": True, "in_viewport": True, "center_in_viewport": True,
         "pointer_events": "auto", "hit_test_is_control_or_child": False},
        {"index": 1, "rect": {"x": 100, "y": 10, "width": 0, "height": 30},
         "visible": True, "enabled": True, "in_viewport": True, "center_in_viewport": True,
         "pointer_events": "auto", "hit_test_is_control_or_child": True},
    ]
    assert _select_visible_navigation_candidate(inventory) is None
