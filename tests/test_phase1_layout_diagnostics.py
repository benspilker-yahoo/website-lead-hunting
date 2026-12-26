"""Browser contracts for the production Phase 1 DOM diagnostics.

All cases use synthetic local HTML. Findings remain diagnostic-only and are not
passed into NIM or the active scorer.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from nim_text_evidence_adapter import _phase1_layout_measurements, compact_evidence_packet
from mobile_emulation import mobile_user_agent
from playwright.sync_api import sync_playwright


def _measure(browser, html, width=390, height=844, *, mobile=True, profile_name="fixture",
             form_factor=None, has_touch=None):
    form_factor = form_factor or ("mobile" if mobile else "desktop")
    touch_enabled = mobile if has_touch is None else has_touch
    options = {
        "viewport": {"width": width, "height": height},
        "is_mobile": mobile,
        "has_touch": touch_enabled,
    }
    if mobile or form_factor == "tablet":
        options["screen"] = {"width": width, "height": height}
    if mobile:
        options["user_agent"] = mobile_user_agent(browser.version)
    context = browser.new_context(**options)
    page = context.new_page()
    # Viewport metadata must be in the document head to affect mobile layout width.
    meta_match = re.search(r'<meta\s+name=["\']viewport["\'][^>]*>', html, re.I)
    viewport_meta = meta_match.group(0) if meta_match else ""
    if meta_match:
        html = html[:meta_match.start()] + html[meta_match.end():]
    page.set_content(f"<!doctype html><html><head>{viewport_meta}</head><body>{html}</body></html>")
    result = _phase1_layout_measurements(page, {
        "name": profile_name,
        "form_factor": form_factor,
        "expected_viewport": {"width": width, "height": height},
        "has_touch": touch_enabled,
    })
    return context, page, result


def test_phase1_breakpoint_positive_overflow_is_measured_at_valid_mobile_width():
    html = """<meta name="viewport" content="width=device-width, initial-scale=1">
    <style>body{margin:0}.fixed{width:900px;height:80px}</style><main class="fixed">wide</main>"""
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context, page, result = _measure(browser, html, 390, 844)
        assert result["measurement_status"] == "observed", json.dumps({"metadata": result["viewport_metadata"], "actual": result["profile"]["actual"]}, sort_keys=True)
        assert result["viewport_metadata"]["valid"] is True
        assert result["breakpoint"]["hasHorizontalOverflow"] is True
        assert result["breakpoint"]["horizontalOverflowPx"] >= 500
        # Chromium may expand window.innerWidth to the overflowing content width;
        # CSS layout clientWidth and visualViewport remain the correct profile checks.
        assert result["viewport_metadata"]["windowInnerWidthMatches"] is False
        assert result["diagnostic_only"] is True
        assert result["scoring_eligibility"] == "diagnostic_only"
        context.close()
        browser.close()


def test_phase1_breakpoint_negative_fluid_layout_has_no_overflow():
    html = """<meta name="viewport" content="width=device-width, initial-scale=1">
    <style>*{box-sizing:border-box}body{margin:0}.grid{display:grid;grid-template-columns:
    repeat(auto-fit,minmax(min(220px,100%),1fr));width:100%}.card{min-width:0;height:60px}</style>
    <main class="grid"><div class="card"></div><div class="card"></div></main>"""
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context, page, result = _measure(browser, html, 390, 844)
        assert result["measurement_status"] == "observed"
        assert result["breakpoint"]["hasHorizontalOverflow"] is False
        context.close()
        browser.close()


def test_phase1_intermediate_mobile_and_tablet_profiles_validate_css_viewports():
    html = """<meta name="viewport" content="width=device-width, initial-scale=1">
    <main><h1>Responsive fixture</h1><button style="width:48px;height:48px">Action</button></main>"""
    with sync_playwright() as p:
        browser = p.chromium.launch()
        profiles = [
            (360, 800, True, "mobile", True),
            (430, 932, True, "mobile", True),
            (768, 1024, False, "tablet", True),
        ]
        for width, height, mobile, form_factor, touch in profiles:
            context, page, result = _measure(
                browser, html, width, height, mobile=mobile,
                form_factor=form_factor, has_touch=touch,
            )
            assert result["measurement_status"] == "observed", {
                "profile": result["profile"], "metadata": result["viewport_metadata"]
            }
            assert result["profile"]["actual"]["layoutClientWidth"] == width
            assert result["viewport_metadata"]["metaMatches"] is True
            assert result["touch_targets"]["status"] == "observed"
            context.close()
        browser.close()


def test_phase1_breakpoint_inconclusive_without_required_viewport_metadata():
    html = "<main style='width:1000px'>No viewport meta</main>"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context, page, result = _measure(browser, html, 390, 844)
        assert result["measurement_status"] == "unassessable"
        assert result["viewport_metadata"]["valid"] is False
        assert result["viewport_metadata"]["metaMatches"] is False
        assert result["overlap_clipping"]["status"] == "unassessable"
        assert result["touch_targets"]["status"] == "unassessable"
        context.close()
        browser.close()


def test_phase1_overlap_positive_center_hit_is_blocked_by_overlay():
    html = """<meta name="viewport" content="width=device-width, initial-scale=1">
    <style>body{margin:0}#target{position:absolute;left:10px;top:10px;width:100px;height:44px}
    #overlay{position:absolute;left:40px;top:0;width:60px;height:60px;z-index:9}</style>
    <button id="target">Target</button><div id="overlay"></div>"""
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context, page, result = _measure(browser, html)
        assert result["overlap_clipping"]["status"] == "observed"
        assert result["overlap_clipping"]["centerHitBlockedTargetCount"] == 1
        assert result["overlap_clipping"]["blockedTargets"][0]["id"].startswith("button#target")
        context.close()
        browser.close()


def test_phase1_overlap_negative_pointer_transparent_visual_overlap_is_not_blocking():
    html = """<meta name="viewport" content="width=device-width, initial-scale=1">
    <style>body{margin:0}#target{position:absolute;left:10px;top:10px;width:100px;height:44px}
    #overlay{position:absolute;left:40px;top:0;width:60px;height:60px;z-index:9;pointer-events:none}</style>
    <button id="target">Target</button><div id="overlay"></div>"""
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context, page, result = _measure(browser, html)
        assert result["overlap_clipping"]["centerHitBlockedTargetCount"] == 0
        assert result["touch_targets"]["targets"][0]["centerHitReachable"] is True
        context.close()
        browser.close()


def test_phase1_overlap_inconclusive_when_emulation_metadata_is_invalid():
    html = "<button style='width:100px;height:44px'>Target</button>"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context, page, result = _measure(browser, html)
        assert result["overlap_clipping"]["status"] == "unassessable"
        assert result["touch_targets"]["status"] == "unassessable"
        context.close()
        browser.close()


def test_phase1_touch_positive_measures_full_anchor_hitbox_not_small_icon():
    html = """<meta name="viewport" content="width=device-width, initial-scale=1">
    <a id="large-target" href="#" style="display:inline-flex;width:52px;height:52px;
    align-items:center;justify-content:center"><span style="width:12px;height:12px">x</span></a>
    <button id="small" style="width:24px;height:24px;padding:0">x</button>"""
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context, page, result = _measure(browser, html)
        targets = {x["id"].split("@")[0]: x for x in result["touch_targets"]["targets"]}
        assert result["touch_targets"]["status"] == "observed"
        assert any("large-target" in key for key in targets), list(targets)
        large = next(value for key, value in targets.items() if "large-target" in key)
        assert large["meets44pxDiagnosticSize"] is True
        assert targets["button#small"]["meets44pxDiagnosticSize"] is False
        assert result["touch_targets"]["undersizedTargetCount"] == 1
        context.close()
        browser.close()


def test_phase1_touch_negative_sized_targets_and_spacing_are_measured():
    html = """<meta name="viewport" content="width=device-width, initial-scale=1">
    <button id="one" style="width:48px;height:48px">One</button>
    <button id="two" style="width:48px;height:48px;margin-left:12px">Two</button>"""
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context, page, result = _measure(browser, html)
        assert result["touch_targets"]["undersizedTargetCount"] == 0
        assert result["overlap_clipping"]["targetToTargetOverlapPairCount"] == 0
        assert result["overlap_clipping"]["targetToTargetClosePairCountUnder8px"] == 0
        context.close()
        browser.close()


def test_phase1_touch_positive_target_collision_and_close_spacing_are_counted():
    html = """<meta name="viewport" content="width=device-width, initial-scale=1">
    <style>button{position:absolute;width:48px;height:48px}#one{left:10px;top:10px}
    #two{left:40px;top:10px}</style><button id="one">One</button><button id="two">Two</button>"""
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context, page, result = _measure(browser, html)
        assert result["overlap_clipping"]["targetToTargetOverlapPairCount"] == 1
        assert result["overlap_clipping"]["overlapPairs"][0]["intersectionArea"] > 0
        context.close()
        browser.close()


def test_phase1_touch_inventory_includes_common_custom_semantics_and_reports_listener_gap():
    html = """<meta name="viewport" content="width=device-width, initial-scale=1">
    <div role="button" id="role" tabindex="0">Role</div>
    <div id="inline" onclick="void(0)">Inline</div>
    <div id="pointer" style="cursor:pointer">Pointer</div>
    <div id="listener" style="width:30px;height:30px">Listener only</div>
    <script>document.querySelector('#listener').addEventListener('click',()=>{});</script>"""
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context, page, result = _measure(browser, html)
        ids = [x["id"] for x in result["touch_targets"]["targets"]]
        assert any("div#role" in x for x in ids)
        assert any("div#inline" in x for x in ids)
        assert any("div#pointer" in x for x in ids)
        assert not any("div#listener" in x for x in ids)
        assert "cannot be reliably enumerated" in result["touch_targets"]["inventoryCoverageNote"]
        context.close()
        browser.close()


def test_phase1_compact_nim_projection_does_not_forward_new_diagnostic_signals():
    packet = {
        "evidence_mode": "text_only",
        "phase1_layout_diagnostics": {"diagnostic_only": True, "secret_new_signal": "must_not_be_sent"},
        "browser_dom_ground_truth": {},
        "views": {},
    }
    compact = compact_evidence_packet(packet)
    assert "phase1_layout_diagnostics" not in compact
    assert "secret_new_signal" not in str(compact)
