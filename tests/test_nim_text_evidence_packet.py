import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from nim_text_evidence_adapter import compact_evidence_packet


def test_compact_packet_keeps_factor_evidence_bridge_as_top_level_prompt_evidence():
    bridge = {
        "schema_version": "factor-evidence-bridge-v1",
        "hero_imagery": {"by_viewport": {"desktop": {"service_relevance_evidence": {"state": "service_context_alignment_detected"}}}},
        "image_quality": {"review_eligible_asset_count": 1, "content_asset_evidence": [{"asset_id": "asset-1", "review_eligible": True}]},
        "interactions": {"outcome_classification": {"verified_success_count": 2, "verified_failure_count": 1, "inconclusive_timeout_count": 3}},
    }
    packet = compact_evidence_packet({
        "evidence_mode": "ocr_dom_cv_text_only",
        "views": {},
        "browser_dom_ground_truth": {},
        "factor_evidence_bridge": bridge,
        "interaction_functional_audit": {"outcome_classification": bridge["interactions"]["outcome_classification"]},
        "derived_visual_signals": {"factor_evidence_bridge": bridge},
    })
    assert packet["factor_evidence_bridge"] == bridge
    assert packet["factor_evidence_bridge"]["hero_imagery"]["by_viewport"]["desktop"]["service_relevance_evidence"]["state"] == "service_context_alignment_detected"
    assert packet["factor_evidence_bridge"]["image_quality"]["content_asset_evidence"][0]["review_eligible"] is True
    assert packet["factor_evidence_bridge"]["interactions"]["outcome_classification"]["inconclusive_timeout_count"] == 3
    assert packet["interaction_functional_audit"]["outcome_classification"]["verified_failure_count"] == 1
    assert packet["image_payloads_sent_to_nim"] is False
