import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "tools" / "run_website_ocr_assessment.py"

class ReusableWebsiteAssessmentTests(unittest.TestCase):
    def test_runner_is_parameterized_and_not_site_hard_coded(self):
        source = RUNNER.read_text(encoding="utf-8")
        tree = ast.parse(source)
        self.assertIn('p.add_argument("--url",required=True', source)
        self.assertIn('p.add_argument("--business",default=""', source)
        self.assertIn('p.add_argument("--location",default=""', source)
        self.assertIn("capture_site(capture_url,capture_dir)", source)
        self.assertNotIn("beechgrovegaragedoorin.com", source)
        self.assertNotIn("Beech Grove Garage Door", source)
        self.assertNotIn('host!="', source)
        self.assertTrue(any(isinstance(node, ast.FunctionDef) and node.name == "main" for node in tree.body))

    def test_runner_integrates_uncalibrated_six_dimension_design_evidence(self):
        source = RUNNER.read_text(encoding="utf-8")
        self.assertIn("collect_design_freshness_evidence", source)
        self.assertIn('packet["design_freshness_evidence"]', source)
        self.assertIn('"design_freshness_evidence":design_freshness_evidence', source)
        self.assertIn("collector is uncalibrated", source)
        scoring = (ROOT / "tools" / "evidence_aware_scoring.py").read_text(encoding="utf-8")
        self.assertIn('"status") == "validated"', scoring)
        self.assertIn("no_affirmative_modern_design_evidence", scoring)

    def test_runner_delivers_complete_factor_bridge_to_each_text_only_nim_request(self):
        source = RUNNER.read_text(encoding="utf-8")
        self.assertIn('adapter.CURRENT_PACKET["factor_evidence_bridge"]=factor_evidence_bridge', source)
        self.assertIn("bridge_serialized in str(prompt)", source)
        self.assertIn("adapter.CURRENT_EVIDENCE_TEXT in str(prompt)", source)
        self.assertIn("NIM request blocked: complete factor_evidence_bridge", source)
        self.assertIn('"evidence_delivery_audit":response.get("evidence_delivery_audit")', source)
        self.assertIn("interaction_behavior_assessment", source)
        self.assertIn("interaction_outcome_classification", source)

    def test_runner_distinguishes_scaled_mobile_layout_and_targets_retry(self):
        source = RUNNER.read_text(encoding="utf-8")
        self.assertIn("desktop_width_scaled_to_mobile", source)
        self.assertIn('cue_answers["modern_layout_responsive"]="no"', source)
        self.assertIn('cue_answers["overall_visual_age_mobile"]="yes"', source)
        self.assertIn("retry_evidence_available", source)
        self.assertIn("conditional_retry_focus_factors", source)
        self.assertIn("CSS layout viewport", source)

    def test_runner_separates_responsive_failure_from_design_age_and_persists_gates(self):
        source = RUNNER.read_text(encoding="utf-8")
        self.assertIn("This responsive-layout failure is a layout_mobile usability finding", source)
        self.assertIn("Do not assign design_freshness minor/moderate/severe solely", source)
        self.assertIn("Persist the evidence-gated factor states", source)
        self.assertIn('write_json(diagnostics_dir/("replicate-"+str(gated_item["replicate"])+".json"),gated_item)', source)

    def test_retry_evidence_uses_main_scope_hero_packet_not_callback_local(self):
        source = RUNNER.read_text(encoding="utf-8")
        self.assertIn('hero_visual_evidence = derived_signals.get("hero_visual_evidence") or {}', source)
        self.assertIn('"hero_imagery":hero_visual_evidence.get("status")', source)
        self.assertNotIn('"hero_imagery":hero_text_packet.get("status")', source)

    def test_runner_uses_local_hero_assessment_and_does_not_score_stock_provenance(self):
        source = RUNNER.read_text(encoding="utf-8")
        self.assertIn("build_hero_factor_assessment", source)
        self.assertIn('cue_answers["generic_stock_photo"]="not_visible"', source)
        self.assertIn('"hero_evidence_validation":response.get("hero_evidence_validation")', source)
        adapter = (ROOT / "tools" / "nim_text_evidence_adapter.py").read_text(encoding="utf-8")
        self.assertNotIn('"hero_imagery": {"generic_stock_photo"}', adapter)

    def test_runner_requires_verbatim_local_hero_caption_for_yes_or_no_relevance(self):
        source = RUNNER.read_text(encoding="utf-8")
        self.assertIn("initial_hero_choice in {\"yes\",\"no\"}", source)
        self.assertIn("hero_imagery_evidence.has_quoted_caption_evidence(hero_text_packet,initial_hero_note)", source)
        self.assertIn('cue_id=="hero_business_relevance_mismatch" and choice in {"yes","no"}', source)
        self.assertIn("hero_imagery_evidence.has_quoted_caption_evidence(hero_text_packet,note)", source)

    def test_runner_preserves_twelve_view_and_text_only_contract(self):
        source = RUNNER.read_text(encoding="utf-8")
        self.assertIn("if crop.size == 0:", source)
        self.assertIn('"status":"not_measurable"', source)
        self.assertIn('measured_style=(derived_signals.get("measured_design_style") or {}).get("by_viewport") or {}', source)
        self.assertIn('"navigation_links": int((measured_style.get(viewport_name) or {}).get("nav_link_count") or 0)', source)
        self.assertIn("Twelve-view evidence coverage failed", source)
        self.assertIn('"image_payloads_sent_to_nim":False', source)
        self.assertIn('"evidence_mode":"ocr_dom_cv_text_only"', source)
        self.assertIn("score_with_v25_nav5_contract", source)
        self.assertIn('"pinned_base_scoring_contract":ASSESSMENT_VERSION', source)
        self.assertIn('"fixed-factors-v25"', source)
        self.assertIn("normalize_and_score", source)
        self.assertIn('"high" if mean_score>=75 else "medium" if mean_score>=50 else "pass"', source)
        self.assertIn('"image_payloads_sent_to_nim":False', source)
        # Retry selection must remain evidence-gated: only a single missing
        # baseline factor with supporting captured evidence may trigger it.
        self.assertIn("replicates,baseline_count=args.replicates,", source)
        self.assertIn("retry_evidence_available=retry_evidence_available", source)
        self.assertIn("aggregate_factor_replicates(", source)
        self.assertIn("conditional_quality_retry_complete", source)
        self.assertIn('"aggregate_factor_scores"', source)
        self.assertIn("apply_evidence_gates([aggregate_record],derived_signals,interaction_evidence)", source)
        self.assertIn("Aggregate score withheld", source)
        self.assertIn("fully valid additional replicate may replace an incomplete baseline attempt", source)
        self.assertIn("selected_baseline_replicate_ids", source)
        self.assertIn("build_factor_review_packet", source)
        self.assertIn('packet["interaction_evidence"]=interaction_evidence', source)
        self.assertIn('write_json(args.output.parent/"factor-review-packet.json"', source)

    def test_nim_credential_is_not_shadowed_by_media_loop_variables(self):
        source = RUNNER.read_text(encoding="utf-8")
        tree = ast.parse(source)
        main = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "main")
        credential_assignments = [
            node for node in ast.walk(main)
            if isinstance(node, ast.Name) and node.id == "nim_api_key" and isinstance(node.ctx, ast.Store)
        ]
        self.assertEqual(len(credential_assignments), 1)
        self.assertIn('nim_api_key=os.environ.get("NVIDIA_NIM_API_KEY","").strip()', source)
        self.assertIn('for media_type,items,box_key in', source)
        self.assertIn('box=item.get(box_key) or {}', source)
        self.assertIn('focused_prompt,max_tokens=4096', source)
        self.assertIn('for focused_attempt in range(3):', source)
        self.assertIn('"retry_errors":focused_errors', source)
        self.assertIn('review.request_nim(nim_api_key,None,None)', source)
        self.assertNotIn('for media_type,items,key in', source)

if __name__ == "__main__":
    unittest.main()
