import unittest
from evidence_aware_scoring import apply_evidence_gates, score_replicate, REQUIRED_FACTORS, OPTIONAL_FACTORS
from readability_severity import READABILITY_CUES

class EvidenceAwareScoringTests(unittest.TestCase):
    # Regression coverage: mobile viewport scaling is not a visual-age cue.
    def factors(self):
        return {name: {"state": "assessed", "severity": "none", "evidence": "No issues found."}
                for name in (*REQUIRED_FACTORS, *OPTIONAL_FACTORS)}

    def test_functional_audit_enriches_but_does_not_overwrite_nim_interaction_severity(self):
        replicate = {"replicate": 1, "factors": self.factors()}
        replicate["factors"]["interactions"] = {
            "state": "assessed", "severity": "minor",
            "evidence": "One isolated low-impact navigation failure."
        }
        functional = {
            "state": "uncertain", "severity": None,
            "evidence": "Observed: 3 successes, 1 verified failure, 2 inconclusive timeouts.",
            "functional_outcomes": {"verified_success_count": 3, "verified_failure_count": 1,
                                    "inconclusive_timeout_count": 2}
        }
        apply_evidence_gates([replicate], {}, functional)
        interaction = replicate["factors"]["interactions"]
        self.assertEqual(interaction["state"], "assessed")
        self.assertEqual(interaction["severity"], "minor")
        self.assertEqual(interaction["functional_evidence"]["verified_failure_count"], 1)
        self.assertIn("One isolated low-impact", interaction["evidence"])
        self.assertIn("3 successes", interaction["evidence"])

    def test_clean_design_is_uncertain_without_affirmative_calibrated_evidence(self):
        replicate = {"replicate": 1, "factors": self.factors(), "cue_answers": {},
                     "cue_evidence": {}}
        apply_evidence_gates([replicate], {"measured_design_style": {"by_viewport": {}}})
        design = replicate["factors"]["design_freshness"]
        self.assertEqual(design["state"], "uncertain")
        self.assertEqual(design["evidence_gate"]["reason"],
                         "no_affirmative_modern_design_evidence")

    def test_clean_design_can_pass_with_six_dimension_modern_evidence(self):
        cues = {
            "modern_hierarchy_coherent": "yes",
            "modern_typography_coherent": "yes",
            "modern_component_system_consistent": "yes",
        }
        evidence = {
            "modern_hierarchy_coherent": "Area: homepage hero; Measurement: heading/body ratio 2.4 and 32px section gap.",
            "modern_typography_coherent": "Area: services section; Measurement: Inter 700/400, 1.5 line-height, 42px/16px hierarchy.",
            "modern_component_system_consistent": "Area: navigation and service cards; Measurement: repeated 8px radius and 16px padding.",
        }
        dimensions = {
            "visual_hierarchy_composition": {"status": "evidence_available", "observations": [{"measurements": {"heading_body_ratio": 2.4}}]},
            "typography": {"status": "evidence_available", "observations": [{"measurements": {"font_size_px": 42}}]},
            "component_consistency": {"status": "evidence_available", "observations": [{"measurements": {"radius_px": 8}}]},
            "layout_conventions": {"status": "evidence_available", "observations": [{"measurements": {"overflow_px": 0}}]},
            "color_visual_consistency": {"status": "evidence_available", "observations": [{"measurements": {"contrast_ratio": 7.1}}]},
        }
        replicate = {"replicate": 1, "factors": self.factors(),
                     "cue_answers": cues, "cue_evidence": evidence}
        apply_evidence_gates([replicate], {
            "design_freshness_evidence": {"dimensions": dimensions},
            "image_informed_visual_validation": {
                "status": "paired_visual_reference_validated",
                "image_payloads_sent": True,
                "reference_id": "test-paired-visual-reference",
            },
        })
        design = replicate["factors"]["design_freshness"]
        self.assertEqual(design["state"], "assessed")
        self.assertEqual(design["evidence_gate"]["basis"], "six_dimension_modern_evidence")

    def test_text_only_modern_evidence_accepts_measured_multi_area_viewport_notes(self):
        cues = {
            "modern_hierarchy_coherent": "yes",
            "modern_typography_coherent": "yes",
            "modern_component_system_consistent": "yes",
        }
        evidence = {
            "modern_hierarchy_coherent": (
                "yes — Area: desktop hero; Measurement: H1 37px, line-height 38px, "
                "1100px width vs body 16px/26px. Area: desktop footer; Measurement: "
                "sectioned contact, logo, areas and links with measured spacing."
            ),
            "modern_typography_coherent": (
                "yes — font families Mulish (headings) and Arial (body); sizes 37px "
                "heading vs 16px body; line-heights 38px vs 26px; desktop_top, "
                "desktop_mid and desktop_bottom."
            ),
            "modern_component_system_consistent": (
                "yes — nav links share background rgb(131,83,30), border 0, radius 0, "
                "padding 17px 18px 18px; service cards share measured styling in "
                "desktop_top and desktop_mid."
            ),
        }
        dimensions = {
            "visual_hierarchy_composition": {"status": "evidence_available", "observations": [{"measurements": {"heading_body_ratio": 2.4}}]},
            "typography": {"status": "evidence_available", "observations": [{"measurements": {"font_size_px": 42}}]},
            "component_consistency": {"status": "evidence_available", "observations": [{"measurements": {"radius_px": 8}}]},
            "layout_conventions": {"status": "evidence_available", "observations": [{"measurements": {"overflow_px": 0}}]},
            "color_visual_consistency": {"status": "evidence_available", "observations": [{"measurements": {"contrast_ratio": 7.1}}]},
            "contemporary_presentation_patterns": {"status": "evidence_available", "observations": [{"measurements": {"section_count": 6}}]},
        }
        replicate = {"replicate": 1, "factors": self.factors(),
                     "cue_answers": cues, "cue_evidence": evidence}
        apply_evidence_gates([replicate], {"design_freshness_evidence": {"dimensions": dimensions}})
        design = replicate["factors"]["design_freshness"]
        self.assertEqual(design["state"], "assessed")
        self.assertEqual(design["severity"], "none")
        self.assertEqual(design["evidence_gate"]["basis"], "six_dimension_modern_evidence")

    def test_clean_design_stays_uncertain_when_modern_evidence_is_too_thin(self):
        cues = {"modern_hierarchy_coherent": "yes", "modern_typography_coherent": "yes"}
        evidence = {
            "modern_hierarchy_coherent": "Area: hero; Measurement: heading/body ratio 2.4.",
            "modern_typography_coherent": "Area: hero; Measurement: Inter 700/400.",
        }
        dimensions = {str(i): {"status": "evidence_available"} for i in range(6)}
        replicate = {"replicate": 1, "factors": self.factors(),
                     "cue_answers": cues, "cue_evidence": evidence}
        apply_evidence_gates([replicate], {"design_freshness_evidence": {"dimensions": dimensions}})
        self.assertEqual(replicate["factors"]["design_freshness"]["state"], "uncertain")

    def test_modern_design_yes_requires_area_and_measurement_tags(self):
        cues = {
            "modern_hierarchy_coherent": "yes",
            "modern_typography_coherent": "yes",
            "modern_component_system_consistent": "yes",
        }
        evidence = {key: "Looks current and professional." for key in cues}
        dimensions = {str(i): {"status": "evidence_available"} for i in range(6)}
        replicate = {"replicate": 1, "factors": self.factors(),
                     "cue_answers": cues, "cue_evidence": evidence}
        apply_evidence_gates([replicate], {"design_freshness_evidence": {"dimensions": dimensions}})
        self.assertEqual(replicate["factors"]["design_freshness"]["state"], "uncertain")
    def test_clean_hero_requires_current_run_desktop_mobile_caption_ocr_and_context(self):
        desktop_caption = "a pool with a stone patio and stonework"
        mobile_caption = "an outdoor pool with a stone patio"
        replicate = {
            "replicate": 1, "factors": self.factors(),
            "cue_answers": {"no_hero_image": "no", "hero_business_relevance_mismatch": "no",
                "hero_composition_fragmented": "no", "hero_embedded_text_dominant": "no",
                "hero_promo_overlay": "no", "dated_nav_buttons": "no", "image_text_obstruction": "no",
                "generic_stock_photo": "not_visible"},
            "cue_evidence": {"hero_business_relevance_mismatch":
                f'Desktop caption: "{desktop_caption}"; Mobile caption: "{mobile_caption}".'},
        }
        signals = {
            "hero_visual_evidence": {"status": "captioned", "images": [
                {"viewport": "desktop", "capture_status": "complete", "caption_status": "complete",
                 "captions": [{"region": "whole", "caption": desktop_caption, "status": "complete"}]},
                {"viewport": "mobile", "capture_status": "complete", "caption_status": "complete",
                 "captions": [{"region": "whole", "caption": mobile_caption, "status": "complete"}]},
            ]},
            "image_evidence_review": {"hero_imagery": {"by_viewport": {
                "desktop": {"status": "observed", "ocr_status": "complete",
                            "rendered_area_percent_of_viewport": 79.7,
                            "service_relevance_evidence": {"state": "service_context_alignment_detected",
                                                           "matched_context_terms": ["stone"]}},
                "mobile": {"status": "observed", "ocr_status": "complete",
                           "rendered_area_percent_of_viewport": 32.35,
                           "service_relevance_evidence": {"state": "service_context_alignment_detected",
                                                          "matched_context_terms": ["stone", "outdoor"]}},
            }}},
        }
        apply_evidence_gates([replicate], signals)
        hero = replicate["factors"]["hero_imagery"]
        self.assertEqual(hero["state"], "assessed")
        self.assertEqual(hero["severity"], "none")
        self.assertEqual(hero["evidence_gate"]["status"], "passed")
        self.assertEqual(hero["evidence_gate"]["basis"],
                         "current_run_desktop_mobile_caption_ocr_dom_context")

    def test_clean_hero_bridge_promotes_uncertain_factor_when_required_cues_pass(self):
        # NIM may abstain on the aggregate factor even though the deterministic
        # current-run evidence and every observable cue are complete.
        desktop_caption = "a stone patio and pool"
        mobile_caption = "an outdoor stone patio and pool"
        replicate = {
            "replicate": 1, "factors": self.factors(),
            "cue_answers": {
                "no_hero_image": "no", "hero_business_relevance_mismatch": "no",
                "hero_composition_fragmented": "no", "hero_embedded_text_dominant": "no",
                "hero_promo_overlay": "no", "dated_nav_buttons": "no",
                "image_text_obstruction": "no", "generic_stock_photo": "not_visible",
            },
            "cue_evidence": {"hero_business_relevance_mismatch":
                f'Desktop caption: "{desktop_caption}"; Mobile caption: "{mobile_caption}".'},
        }
        replicate["factors"]["hero_imagery"] = {
            "state": "uncertain", "severity": None, "evidence": "NIM abstained."
        }
        signals = {
            "hero_visual_evidence": {"status": "captioned", "images": [
                {"viewport": "desktop", "capture_status": "complete", "caption_status": "complete",
                 "captions": [{"region": "whole", "caption": desktop_caption, "status": "complete"}]},
                {"viewport": "mobile", "capture_status": "complete", "caption_status": "complete",
                 "captions": [{"region": "whole", "caption": mobile_caption, "status": "complete"}]},
            ]},
            "image_evidence_review": {"hero_imagery": {"by_viewport": {
                "desktop": {"status": "observed", "ocr_status": "complete",
                            "rendered_area_percent_of_viewport": 70,
                            "service_relevance_evidence": {"state": "service_context_alignment_detected",
                                                           "matched_context_terms": ["stone"]}},
                "mobile": {"status": "observed", "ocr_status": "complete",
                           "rendered_area_percent_of_viewport": 30,
                           "service_relevance_evidence": {"state": "service_context_alignment_detected",
                                                          "matched_context_terms": ["outdoor", "stone"]}},
            }}},
        }
        apply_evidence_gates([replicate], signals)
        hero = replicate["factors"]["hero_imagery"]
        self.assertEqual(hero["state"], "assessed")
        self.assertEqual(hero["severity"], "none")
        self.assertEqual(hero["evidence_gate"]["status"], "passed")
        self.assertEqual(hero["evidence_gate"]["basis"],
                         "current_run_desktop_mobile_caption_ocr_dom_context")
        self.assertEqual(replicate["cue_answers"]["generic_stock_photo"], "not_visible")

    def test_hero_bridge_preserves_abstention_for_unresolved_observable_cue(self):
        desktop_caption = "a stone patio and pool"
        mobile_caption = "an outdoor stone patio and pool"
        replicate = {
            "replicate": 1, "factors": self.factors(),
            "cue_answers": {
                "no_hero_image": "no", "hero_business_relevance_mismatch": "no",
                "hero_composition_fragmented": "not_visible", "hero_embedded_text_dominant": "no",
                "hero_promo_overlay": "no", "dated_nav_buttons": "no",
                "image_text_obstruction": "no",
            },
            "cue_evidence": {"hero_business_relevance_mismatch":
                f'Desktop caption: "{desktop_caption}"; Mobile caption: "{mobile_caption}".'},
        }
        replicate["factors"]["hero_imagery"] = {"state": "uncertain", "severity": None}
        signals = {
            "hero_visual_evidence": {"status": "captioned", "images": [
                {"viewport": "desktop", "capture_status": "complete", "caption_status": "complete",
                 "captions": [{"region": "whole", "caption": desktop_caption, "status": "complete"}]},
                {"viewport": "mobile", "capture_status": "complete", "caption_status": "complete",
                 "captions": [{"region": "whole", "caption": mobile_caption, "status": "complete"}]},
            ]},
            "image_evidence_review": {"hero_imagery": {"by_viewport": {
                "desktop": {"status": "observed", "ocr_status": "complete",
                            "rendered_area_percent_of_viewport": 70,
                            "service_relevance_evidence": {"state": "service_context_alignment_detected",
                                                           "matched_context_terms": ["stone"]}},
                "mobile": {"status": "observed", "ocr_status": "complete",
                           "rendered_area_percent_of_viewport": 30,
                           "service_relevance_evidence": {"state": "service_context_alignment_detected",
                                                          "matched_context_terms": ["stone"]}},
            }}},
        }
        apply_evidence_gates([replicate], signals)
        hero = replicate["factors"]["hero_imagery"]
        self.assertEqual(hero["state"], "uncertain")
        self.assertEqual(hero["evidence_gate"]["status"], "blocked")
        self.assertEqual(hero["evidence_gate"]["reason"],
                         "hero_imagery_current_run_evidence_incomplete")

    def test_clean_hero_stays_uncertain_when_mobile_evidence_is_missing(self):
        replicate = {
            "replicate": 1, "factors": self.factors(),
            "cue_answers": {"no_hero_image": "no", "hero_business_relevance_mismatch": "no"},
            "cue_evidence": {"hero_business_relevance_mismatch": 'Desktop caption: "a stone patio".'},
        }
        signals = {
            "hero_visual_evidence": {"status": "captioned", "images": [
                {"viewport": "desktop", "capture_status": "complete", "caption_status": "complete",
                 "captions": [{"region": "whole", "caption": "a stone patio", "status": "complete"}]},
            ]},
            "image_evidence_review": {"hero_imagery": {"by_viewport": {
                "desktop": {"status": "observed", "ocr_status": "complete",
                            "rendered_area_percent_of_viewport": 50,
                            "service_relevance_evidence": {"state": "service_context_alignment_detected",
                                                           "matched_context_terms": ["stone"]}},
            }}},
        }
        apply_evidence_gates([replicate], signals)
        hero = replicate["factors"]["hero_imagery"]
        self.assertEqual(hero["state"], "uncertain")
        self.assertEqual(hero["evidence_gate"]["reason"],
                         "hero_imagery_current_run_evidence_incomplete")

    def test_generic_clean_label_without_evidence_becomes_uncertain(self):
        replicate = {"replicate": 1, "factors": self.factors()}
        replicate["factors"]["readability"]["evidence"] = "Evidence packet contained no positive cue."
        apply_evidence_gates([replicate], {})
        self.assertEqual(replicate["factors"]["readability"]["state"], "uncertain")
        self.assertEqual(replicate["factors"]["readability"]["evidence_gate"]["reason"],
                         "clean_result_without_cue_level_evidence")

    def test_image_quality_proxy_metrics_do_not_establish_quality(self):
        replicate = {"replicate": 1, "factors": self.factors()}
        apply_evidence_gates([replicate], {"image_region_metrics": {
            "semantic_subject_analysis": "not_available_in_text_only_pipeline"}})
        quality = replicate["factors"]["image_quality"]
        self.assertEqual(quality["state"], "uncertain")
        self.assertEqual(quality["evidence_gate"]["reason"], "image_quality_not_calibrated")

    def test_mobile_scaling_alone_cannot_become_design_freshness_age(self):
        replicate = {
            "replicate": 1,
            "factors": self.factors(),
            "cue_answers": {
                "modern_layout_responsive": "no",
                "legacy_typography_branding_desktop": "no",
                "legacy_navigation_controls_desktop": "no",
                "legacy_section_presentation_desktop": "no",
                "legacy_color_surface_desktop": "no",
                "visual_inconsistency_desktop": "no",
            },
            "cue_evidence": {},
        }
        replicate["factors"]["design_freshness"]["severity"] = "minor"
        apply_evidence_gates([replicate], {})
        design = replicate["factors"]["design_freshness"]
        self.assertEqual(design["state"], "uncertain")
        self.assertIsNone(design["severity"])
        self.assertEqual(design["evidence_gate"]["reason"],
                         "mobile_responsiveness_is_not_design_age")

    def test_positive_design_cue_requires_its_own_evidence(self):
        replicate = {"replicate": 1, "factors": self.factors(),
                     "cue_answers": {"legacy_navigation_controls_desktop": "yes"},
                     "cue_evidence": {}}
        replicate["factors"]["design_freshness"]["severity"] = "minor"
        apply_evidence_gates([replicate], {})
        self.assertEqual(replicate["factors"]["design_freshness"]["state"], "uncertain")

    def test_score_is_withheld_when_any_required_factor_is_unassessed(self):
        replicate = {"replicate": 1, "factors": self.factors()}
        replicate["factors"]["interactions"]["state"] = "not_applicable"
        replicate["factors"]["interactions"]["severity"] = None
        apply_evidence_gates([replicate], {})
        result = score_replicate(replicate,
            {"hero_imagery":50,"image_quality":50,"design_freshness":60,"readability":50,
             "layout_mobile":50,"broken_images":50,"interactions":10},
            {"none":0,"minor":5,"moderate":25,"severe":50},
            {"none":0,"minor":5,"moderate":50,"severe":60},
            {"none":0,"minor":1,"moderate":5,"severe":10})
        self.assertIsNone(result["score"])
        self.assertEqual(result["score_status"], "withheld_insufficient_evidence")
        self.assertIsNotNone(result["partial_score"])
        self.assertIn("design_freshness", result["excluded_factors"])
        self.assertIn("image_quality", result["excluded_factors"])
        self.assertIn("interactions", result["excluded_factors"])

    def test_interaction_not_applicable_requires_explicit_empty_dom_inventory(self):
        replicate = {"replicate": 1, "factors": self.factors()}
        interaction = {"state": "not_applicable", "severity": None,
                       "not_applicable_eligible": False,
                       "functional_behavior_tested": False}
        apply_evidence_gates([replicate], {}, interaction)
        self.assertEqual(replicate["factors"]["interactions"]["state"], "uncertain")
        self.assertEqual(replicate["factors"]["interactions"]["evidence_gate"]["reason"],
                         "interaction_not_applicable_without_empty_control_inventory")

    def test_empty_control_inventory_allows_interaction_not_applicable(self):
        replicate = {"replicate": 1, "factors": self.factors(),
                     "cue_answers": {key: "no" for key in READABILITY_CUES},
                     "cue_evidence": {key: "The corresponding visible text/viewport check was inspected; no defect observed."
                                      for key in READABILITY_CUES}}
        for name in ("hero_imagery", "layout_mobile"):
            replicate["factors"][name]["evidence"] = "Inspected visible hero/layout evidence at desktop and mobile; no material issue observed."
        replicate["factors"]["image_quality"]["evidence"] = "Inspected all eligible content assets with complete current-run measurements; no technical rendering defect observed."
        replicate["factors"]["readability"]["evidence"] = "Inspected primary text, navigation, service and contact areas at desktop and mobile; no material readability issue observed."
        interaction = {"state": "not_applicable", "severity": None,
                       "not_applicable_eligible": True,
                       "functional_behavior_tested": False}
        replicate["cue_answers"].update({
            "no_hero_image": "no", "hero_business_relevance_mismatch": "no",
            "hero_composition_fragmented": "no", "hero_embedded_text_dominant": "no",
            "hero_promo_overlay": "no", "dated_nav_buttons": "no",
            "image_text_obstruction": "no",
        })
        desktop_caption = "a pool with a stone patio"
        mobile_caption = "an outdoor pool with a stone patio"
        replicate["cue_evidence"]["hero_business_relevance_mismatch"] = (
            f'Desktop caption: "{desktop_caption}"; Mobile caption: "{mobile_caption}".')
        calibrated_signals = {
            "hero_visual_evidence": {"status": "captioned", "images": [
                {"viewport": "desktop", "capture_status": "complete", "caption_status": "complete",
                 "captions": [{"region": "whole", "caption": desktop_caption, "status": "complete"}]},
                {"viewport": "mobile", "capture_status": "complete", "caption_status": "complete",
                 "captions": [{"region": "whole", "caption": mobile_caption, "status": "complete"}]},
            ]},
            "image_evidence_review": {"hero_imagery": {"by_viewport": {
                "desktop": {"status": "observed", "ocr_status": "complete",
                            "rendered_area_percent_of_viewport": 60,
                            "service_relevance_evidence": {"state": "service_context_alignment_detected",
                                                           "matched_context_terms": ["stone"]}},
                "mobile": {"status": "observed", "ocr_status": "complete",
                           "rendered_area_percent_of_viewport": 30,
                           "service_relevance_evidence": {"state": "service_context_alignment_detected",
                                                          "matched_context_terms": ["stone", "outdoor"]}},
            }}},
            "image_region_metrics": {"quality_validation": {"status": "calibrated"}},
            "measured_design_style": {
                "calibration": {"status": "validated"},
                "affirmative_modern_evidence": {"status": "sufficient"},
            },
            "image_informed_visual_validation": {
                "status": "validated", "image_payloads_sent": True,
                "reference_id": "paired-reference-test",
            },
        }
        apply_evidence_gates([replicate], calibrated_signals, interaction)
        self.assertEqual(replicate["factors"]["hero_imagery"]["state"], "assessed")
        self.assertIn("interactions", replicate["evidence_coverage"]["not_applicable_factors"])
        self.assertTrue(replicate["evidence_coverage"]["score_eligible"])

    def test_complete_inventory_with_no_content_images_can_assess_image_quality_cleanly(self):
        replicate = {"replicate": 1, "factors": self.factors()}
        replicate["factors"]["image_quality"]["evidence"] = "Evidence packet contained no positive cue."
        signals = {"factor_evidence_bridge": {"image_quality": {
            "asset_count": 2, "asset_candidate_count": 2,
            "asset_duplicate_content_count": 0, "asset_terminal_missing_count": 0,
            "asset_unresolved_retrieval_error_count": 0,
            "review_eligible_asset_count": 0, "excluded_asset_count": 2,
            "asset_retrieval_error_count": 0,
            "eligibility_reconciliation": {"status": "reconciled"},
        }}}
        apply_evidence_gates([replicate], signals)
        quality = replicate["factors"]["image_quality"]
        self.assertEqual(quality["state"], "assessed")
        self.assertEqual(quality["severity"], "none")
        self.assertEqual(quality["evidence_gate"]["basis"], "complete_inventory_no_eligible_content_images")
        self.assertIn("hero presence", quality["evidence"])


    def test_confirmed_404_sources_can_complete_no_content_image_inventory(self):
        replicate = {"replicate": 1, "factors": self.factors()}
        signals = {"factor_evidence_bridge": {"image_quality": {
            "asset_count": 1, "asset_candidate_count": 4,
            "asset_duplicate_content_count": 1, "asset_terminal_missing_count": 2,
            "asset_unresolved_retrieval_error_count": 0,
            "review_eligible_asset_count": 0, "excluded_asset_count": 1,
            "asset_retrieval_error_count": 2,
            "eligibility_reconciliation": {"status": "reconciled"},
        }}}
        apply_evidence_gates([replicate], signals)
        quality = replicate["factors"]["image_quality"]
        self.assertEqual(quality["state"], "assessed")
        self.assertEqual(quality["severity"], "none")
        self.assertEqual(quality["evidence_gate"]["basis"],
                         "complete_inventory_no_eligible_content_images")
        self.assertIn("confirmed HTTP 404 sources", quality["evidence"])

    def test_unresolved_image_retrieval_errors_still_block_clean_inventory(self):
        replicate = {"replicate": 1, "factors": self.factors()}
        signals = {"factor_evidence_bridge": {"image_quality": {
            "asset_count": 1, "asset_candidate_count": 4,
            "asset_duplicate_content_count": 1, "asset_terminal_missing_count": 1,
            "asset_unresolved_retrieval_error_count": 1,
            "review_eligible_asset_count": 0, "excluded_asset_count": 1,
            "asset_retrieval_error_count": 2,
            "eligibility_reconciliation": {"status": "reconciled"},
        }}}
        apply_evidence_gates([replicate], signals)
        quality = replicate["factors"]["image_quality"]
        self.assertEqual(quality["state"], "uncertain")
        self.assertEqual(quality["evidence_gate"]["reason"], "image_quality_not_calibrated")

    def test_clean_interaction_sample_is_reconciled_consistently_when_nim_omits_factor(self):
        replicate = {"replicate": 1, "factors": self.factors()}
        replicate["factors"]["interactions"] = {"state": "uncertain", "severity": None}
        interaction = {
            "state": "uncertain", "severity": None,
            "functional_outcomes": {
                "tested_outcome_count": 16, "verified_success_count": 16,
                "verified_failure_count": 0, "inconclusive_timeout_count": 0,
                "inconclusive_count": 0,
            },
            "evidence": "16 successful safe browser clicks; untested controls remain unverified.",
        }
        apply_evidence_gates([replicate], {}, interaction)
        result = replicate["factors"]["interactions"]
        self.assertEqual(result["state"], "assessed")
        self.assertEqual(result["severity"], "none")
        self.assertTrue(result["functional_behavior_tested"])
        self.assertTrue(result["evidence_gate"]["untested_controls_remain_unverified"])

    def test_interaction_sample_below_minimum_or_with_inconclusive_outcomes_stays_uncertain(self):
        replicate = {"replicate": 1, "factors": self.factors()}
        interaction = {
            "state": "uncertain", "severity": None,
            "functional_outcomes": {
                "tested_outcome_count": 4, "verified_success_count": 4,
                "verified_failure_count": 0, "inconclusive_timeout_count": 0,
                "inconclusive_count": 0,
            },
        }
        apply_evidence_gates([replicate], {}, interaction)
        self.assertEqual(replicate["factors"]["interactions"]["state"], "uncertain")

    def test_descriptive_desktop_area_labels_support_measured_design_cues(self):
        cues = {
            "modern_hierarchy_coherent": "yes",
            "modern_component_system_consistent": "yes",
            "modern_presentation_coherent": "yes",
        }
        evidence = {
            "modern_hierarchy_coherent": "Area: desktop content; Measurement: H1 22px and body 16px.",
            "modern_component_system_consistent": "Area: desktop controls; Measurement: 27 controls, 4 navigation links, 15px padding.",
            "modern_presentation_coherent": "Area: desktop sections; Measurement: 5 semantic sections with 20px padding.",
        }
        dimensions = {
            "visual_hierarchy_composition": {"status": "evidence_available", "observations": [{"measurements": {"ratio": 1.375}}]},
            "component_consistency": {"status": "evidence_available", "observations": [{"measurements": {"controls": 27}}]},
            "contemporary_presentation_patterns": {"status": "evidence_available", "observations": [{"measurements": {"sections": 5}}]},
            "typography": {"status": "evidence_available", "observations": [{"measurements": {"font_size": 16}}]},
        }
        replicate = {"replicate": 1, "factors": self.factors(),
                     "cue_answers": cues, "cue_evidence": evidence}
        apply_evidence_gates([replicate], {"design_freshness_evidence": {"dimensions": dimensions}})
        design = replicate["factors"]["design_freshness"]
        self.assertEqual(design["state"], "assessed")
        self.assertEqual(design["evidence_gate"]["basis"], "six_dimension_modern_evidence")


    def test_factor_weights_remain_external_and_unchanged(self):
        self.assertEqual(len(REQUIRED_FACTORS), 5)
        from evidence_aware_scoring import OPTIONAL_FACTORS
        self.assertEqual(set(OPTIONAL_FACTORS), {"image_quality", "interactions"})

    def test_missing_optional_factors_do_not_block_required_factor_coverage(self):
        replicate = {"replicate": 1, "factors": {
            name: {"state": "assessed", "severity": "none", "evidence": f"Checked {name}"}
            for name in REQUIRED_FACTORS
        }}
        cues = {key: "no" for key in READABILITY_CUES}
        cue_evidence = {key: "Inspected the corresponding visible text and viewport; no defect observed."
                        for key in READABILITY_CUES}
        desktop_caption = "a pool with a stone patio"
        mobile_caption = "an outdoor pool with a stone patio"
        cues.update({
            "no_hero_image": "no", "hero_business_relevance_mismatch": "no",
            "hero_composition_fragmented": "no", "hero_embedded_text_dominant": "no",
            "hero_promo_overlay": "no", "dated_nav_buttons": "no",
            "image_text_obstruction": "no",
        })
        cue_evidence["hero_business_relevance_mismatch"] = (
            f'Desktop caption: "{desktop_caption}"; Mobile caption: "{mobile_caption}".')
        signals = {"hero_visual_evidence": {"status": "captioned", "images": [
            {"viewport": "desktop", "capture_status": "complete", "caption_status": "complete",
             "captions": [{"region": "whole", "caption": desktop_caption, "status": "complete"}]},
            {"viewport": "mobile", "capture_status": "complete", "caption_status": "complete",
             "captions": [{"region": "whole", "caption": mobile_caption, "status": "complete"}]},
        ]}, "image_evidence_review": {"hero_imagery": {"by_viewport": {
            "desktop": {"status": "observed", "ocr_status": "complete",
                        "rendered_area_percent_of_viewport": 60,
                        "service_relevance_evidence": {"state": "service_context_alignment_detected",
                                                       "matched_context_terms": ["stone"]}},
            "mobile": {"status": "observed", "ocr_status": "complete",
                       "rendered_area_percent_of_viewport": 30,
                       "service_relevance_evidence": {"state": "service_context_alignment_detected",
                                                      "matched_context_terms": ["stone", "outdoor"]}},
        }}}, "measured_design_style": {
            "calibration": {"status": "validated"},
            "affirmative_modern_evidence": {"status": "sufficient"},
        }, "image_informed_visual_validation": {
            "status": "validated", "image_payloads_sent": True,
            "reference_id": "paired-reference-test",
        }}
        replicate["cue_answers"] = cues
        replicate["cue_evidence"] = cue_evidence
        apply_evidence_gates([replicate], signals)
        coverage = replicate["evidence_coverage"]
        self.assertTrue(coverage["score_eligible"])
        self.assertEqual(coverage["required_factor_count"], 5)
        self.assertEqual(set(coverage["optional_unassessed_factors"]), {"image_quality", "interactions"})
        self.assertNotIn("image_quality", replicate["factors"])
        self.assertNotIn("interactions", replicate["factors"])

if __name__ == "__main__":
    unittest.main()

# Regression coverage for six-dimension, multi-area design freshness evidence.
