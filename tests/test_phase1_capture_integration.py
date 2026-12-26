from __future__ import annotations

import asyncio
import json
from pathlib import Path

from phase1_capture_diagnostics import collect_phase1_layout_diagnostics, build_phase1_replicate_artifact
from nim_text_evidence_adapter import compact_evidence_packet
from replicate_quality_gate import aggregate_factor_replicates


class FakePage:
    async def evaluate(self, _script, profile):
        width = profile["expected_viewport"]["width"]
        return {
            "profile": {"name": profile["name"], "actual": {
                "client_width": width, "inner_width": width, "inner_height": 844,
                "visual_width": width, "device_pixel_ratio": 1,
            }},
            "viewport_meta": {"present": True, "content": "width=device-width, initial-scale=1"},
            "document": {"scroll_width": width, "scroll_height": 2200, "horizontal_overflow_px": 0},
            "interactive_target_count": 0, "interactive_targets": [],
            "overlap_count": 0, "overlap_samples": [],
            "close_spacing_count": 0, "close_spacing_samples": [],
            "touch_target_summary": {"inventory_coverage": "partial_known_limitations"},
        }


def test_phase1_capture_collector_marks_measurements_diagnostic_only():
    profile = {"name": "mobile_narrow_360", "form_factor": "mobile",
               "expected_viewport": {"width": 360, "height": 800}}
    result = asyncio.run(collect_phase1_layout_diagnostics(FakePage(), profile))
    assert result["measurement_status"] == "observed"
    assert result["diagnostic_only"] is True
    assert result["scoring_eligibility"] == "diagnostic_only"
    assert result["independent_verification"] == "pending"
    assert result["validation"]["viewport_width_matches"] is True


def test_phase1_capture_collector_marks_missing_viewport_meta_inconclusive():
    class MissingMetaPage(FakePage):
        async def evaluate(self, script, profile):
            result = await super().evaluate(script, profile)
            result["viewport_meta"]["present"] = False
            return result

    profile = {"name": "tablet_touch_768", "form_factor": "tablet",
               "expected_viewport": {"width": 768, "height": 1024}}
    result = asyncio.run(collect_phase1_layout_diagnostics(MissingMetaPage(), profile))
    assert result["measurement_status"] == "inconclusive"
    assert result["diagnostic_only"] is True


def test_phase1_diagnostics_never_enter_compact_provider_packet():
    marker = "DO_NOT_SEND_PHASE1_LAYOUT_DIAGNOSTICS"
    packet = {
        "evidence_mode": "ocr_dom_cv_text_only",
        "candidate_id": "fixture",
        "capture_metadata": {
            "capture_fingerprint": "abc123",
            "phase1_layout_diagnostics": {"secret_marker": marker},
            "desktop": {"metrics": {"phase1_layout_diagnostics": {"secret_marker": marker}, "scrollHeight": 2200}},
            "mobile": {"metrics": {"phase1_layout_diagnostics": {"secret_marker": marker}, "scrollHeight": 1800}},
        },
        "phase1_layout_diagnostics": {"secret_marker": marker},
        "views": {},
        "browser_dom_ground_truth": {},
    }
    compact = compact_evidence_packet(packet)
    serialized = json.dumps(compact)
    assert marker not in serialized
    assert "phase1_layout_diagnostics" not in compact
    assert compact["capture_metadata"]["capture_fingerprint"] == "abc123"
    assert "phase1_layout_diagnostics" not in compact["capture_metadata"]["desktop"]["metrics"]
    assert "phase1_layout_diagnostics" not in compact["capture_metadata"]["mobile"]["metrics"]
    assert compact["capture_metadata"]["desktop"]["metrics"]["scrollHeight"] == 2200


def test_phase1_diagnostics_are_not_forwarded_by_factor_aggregation():
    required = ("hero_imagery", "design_freshness", "readability", "layout_mobile", "broken_images")
    replicates = []
    for number in range(1, 4):
        replicates.append({
            "replicate": number,
            "factors": {name: {"state": "assessed", "severity": "none", "evidence": "fixture"}
                        for name in required},
            "phase1_layout_diagnostics": {"diagnostic_only": True, "marker": "must_not_aggregate"},
        })
    aggregate = aggregate_factor_replicates(replicates, baseline_count=3)
    assert "phase1_layout_diagnostics" not in aggregate
    assert "must_not_aggregate" not in json.dumps(aggregate)


def test_real_capture_workflow_binds_phase1_to_capture_run_and_writes_per_replicate_artifacts():
    root = Path(__file__).resolve().parents[1]
    capture_source = (root / "tools/nine_site_twelve_view_adapter.py").read_text()
    runner_source = (root / "tools/run_website_ocr_assessment.py").read_text()
    assert "collect_phase1_layout_diagnostics(page, phase1_profile)" in capture_source
    assert "collect_intermediate_profiles(browser" in capture_source
    diagnostic_source = (root / "tools/phase1_capture_diagnostics.py").read_text()
    assert "all_rendered_document_controls" in diagnostic_source
    assert "interactive_target_inventory_total" in diagnostic_source
    assert '"offscreen_not_tested"' in diagnostic_source
    assert '"blocked_at_sampled_points"' in diagnostic_source
    assert '"capture_fingerprint":capture_fingerprint' in capture_source
    assert 'phase1-layout-diagnostics/' in runner_source
    assert 'artifact_name=f"replicate-{replicate_id}.json"' in runner_source
    assert '"provider_prompt_inclusion":False' in runner_source
    assert '"score_aggregation_inclusion":False' in runner_source


def test_capture_diagnostics_are_retained_in_three_replicate_scoped_artifacts():
    diagnostics = {
        "capture_fingerprint": "same-capture-sha256",
        "diagnostic_only": True,
        "profiles": [{"profile": {"name": "mobile_narrow_360"}, "measurement_status": "observed"}],
        "capture_binding": "same Playwright capture run",
    }
    artifacts = [build_phase1_replicate_artifact(i, diagnostics) for i in (1, 2, 3)]
    assert [item["replicate_id"] for item in artifacts] == [1, 2, 3]
    assert all(item["capture_fingerprint"] == "same-capture-sha256" for item in artifacts)
    assert all(item["diagnostic_only"] is True for item in artifacts)
    assert all(item["scoring_eligibility"] == "diagnostic_only" for item in artifacts)
    assert all(item["profiles"] == diagnostics["profiles"] for item in artifacts)
