#!/usr/bin/env python3
"""Question-by-question parity reporting for OCR/DOM/CV versus image-based NIM."""
from __future__ import annotations
import argparse, json
from collections import Counter
from pathlib import Path

VALID={"yes","no","not_visible"}
CAPABILITY={
 "promo_overlay_desktop":"partial_needs_visual_region_and_text_alignment",
 "small_logo_desktop":"available_dom_geometry",
 "colored_hero_overlay_desktop":"partial_needs_color_region_analysis",
 "fixed_width_desktop":"available_dom_geometry",
 "dated_graphics_desktop":"requires_local_semantic_vision",
 "constrained_column_desktop":"available_dom_geometry",
 "default_fonts_desktop":"available_dom_computed_typography",
 "dated_type_spacing_desktop":"partial_needs_calibrated_design_rules",
 "multiple_areas_dated_desktop":"partial_needs_calibrated_design_rules",
 "promo_overlay_mobile":"partial_needs_visual_region_and_text_alignment",
 "small_logo_mobile":"available_dom_geometry",
 "colored_hero_overlay_mobile":"partial_needs_color_region_analysis",
 "fixed_width_mobile":"available_dom_geometry",
 "dated_graphics_mobile":"requires_local_semantic_vision",
 "small_controls_mobile":"available_dom_geometry",
 "dated_type_spacing_mobile":"partial_needs_calibrated_design_rules",
 "multiple_areas_dated_mobile":"partial_needs_calibrated_design_rules",
 "small_body_text":"available_dom_computed_typography",
 "low_contrast_text":"needs_wcag_contrast_measurement",
 "dense_paragraphs":"available_dom_text_geometry",
 "recurring_readability_problem":"partial_needs_multi_section_calibration",
 "bottom_dark_text_legibility":"needs_wcag_contrast_measurement",
 "mobile_horizontal_clipping":"available_document_and_element_geometry",
 "small_tap_targets":"available_dom_geometry",
 "horizontal_scroll_needed":"available_document_and_element_geometry",
 "navigation_usability_failure":"needs_browser_interaction_audit",
 "scroll_navigation_glitch":"needs_browser_scroll_sequence_audit",
 "mobile_navigation_clipped":"available_dom_geometry",
 "responsive_header_hitbox_overlap":"available_rectangle_overlap_audit",
 "mobile_menu_layout_failure":"needs_browser_interaction_audit",
 "severe_mobile_failure":"partial_needs_combined_mobile_checks",
 "generic_stock_photo":"requires_local_semantic_vision",
 "no_hero_image":"available_dom_media_presence_and_cv_region_analysis",
 "hero_promo_overlay":"partial_needs_visual_region_and_text_alignment",
 "dated_nav_buttons":"partial_needs_dom_style_calibration",
 "image_text_obstruction":"partial_needs_ocr_image_region_overlap_validation",
 "large_blank_section_gap":"partial_needs_dom_geometry_and_cv_validation",
 "blurry_images":"partial_needs_calibrated_local_cv",
 "inconsistent_imagery":"requires_local_semantic_vision_or_image_embeddings",
 "blank_logo_content_placeholders":"partial_needs_local_cv_and_ocr",
 "large_blank_placeholder_module":"partial_needs_local_cv_and_dom_geometry",
 "dominant_blank_hero_placeholder":"partial_needs_local_cv_and_dom_geometry",
 "non_functional_buttons":"needs_browser_interaction_audit",
 "visible_broken_images":"available_dom_resource_audit",
 "multiple_visible_broken_images":"available_dom_resource_audit",
 "outdated_copyright_footer_visual":"available_footer_dom_and_lower_view_ocr",
 "overall_visual_age_desktop":"partial_needs_calibrated_design_rules",
 "legacy_typography_branding_desktop":"partial_needs_calibrated_design_rules",
 "legacy_navigation_controls_desktop":"partial_needs_dom_style_calibration",
 "legacy_section_presentation_desktop":"partial_needs_dom_style_calibration",
 "legacy_color_surface_desktop":"partial_needs_color_region_analysis",
 "visual_inconsistency_desktop":"partial_needs_multi_section_calibration",
 "multiple_areas_dated_desktop":"partial_needs_calibrated_design_rules",
 "overall_visual_age_mobile":"partial_needs_calibrated_design_rules",
 "legacy_typography_branding_mobile":"partial_needs_calibrated_design_rules",
 "legacy_navigation_controls_mobile":"partial_needs_dom_style_calibration",
 "legacy_section_presentation_mobile":"partial_needs_dom_style_calibration",
 "legacy_color_surface_mobile":"partial_needs_color_region_analysis",
 "visual_inconsistency_mobile":"partial_needs_multi_section_calibration",
 "multiple_areas_dated_mobile":"partial_needs_calibrated_design_rules",
 "mobile_headline_clipping":"available_document_and_element_geometry",
 "accessibility_widget_obstruction":"available_rectangle_overlap_audit",
 "mobile_headline_clipping_layout":"available_document_and_element_geometry",
 "accessibility_widget_obstruction_layout":"available_rectangle_overlap_audit",
 "bootstrap_integrity_failure":"available_dependency_and_resource_audit"
}

def _replicates(report):
    return [r for r in (report.get("replicates") or []) if isinstance(r,dict)] if isinstance(report,dict) else []

def _answers(rep):
    return {str(k):str(v).strip().casefold() for k,v in (rep.get("cue_answers") or {}).items()}

def _majority(values):
    clean=[v for v in values if v in VALID]
    if not clean: return "not_visible"
    counts=Counter(clean); top=max(counts.values())
    winners=sorted(k for k,v in counts.items() if v==top)
    return winners[0] if len(winners)==1 else "not_visible"

def build_question_parity(candidate_report, original_questions, reference_report=None,
                          reference_label="image_based_reference"):
    candidate_reps=_replicates(candidate_report)
    reference_reps=_replicates(reference_report) if reference_report else []
    candidate_answers=[_answers(r) for r in candidate_reps]
    reference_answers=[_answers(r) for r in reference_reps]
    rows=[]
    for factor, entries in original_questions.items():
        for cue_id, question in entries:
            cand=[a.get(cue_id) for a in candidate_answers]
            ref=[a.get(cue_id) for a in reference_answers]
            cand_majority=_majority(cand)
            ref_majority=_majority(ref) if reference_reps else None
            rows.append({
                "factor_group":factor,"cue_id":cue_id,"question":question,
                "evidence_capability":CAPABILITY.get(cue_id,"needs_capability_review"),
                "candidate_answers":cand,"candidate_majority":cand_majority,
                "candidate_evidence":[(r.get("cue_evidence") or {}).get(cue_id,"") for r in candidate_reps],
                "reference_answers":ref if reference_reps else [],
                "reference_majority":ref_majority,
                "agreement":(cand_majority==ref_majority) if reference_reps else None,
                "status":("match" if cand_majority==ref_majority else "mismatch") if reference_reps else "awaiting_reference",
                "missing_candidate_replicates":[i+1 for i,a in enumerate(candidate_answers) if cue_id not in a],
            })
    matched=sum(1 for r in rows if r["agreement"] is True)
    compared=sum(1 for r in rows if r["agreement"] is not None)
    answered=sum(1 for a in candidate_answers for r in rows if a.get(r["cue_id"]) in VALID)
    return {
        "schema_version":"nim-question-parity-v1","reference_label":reference_label,
        "reference_available":bool(reference_reps),
        "comparison_status":"compared" if reference_reps else "awaiting_reference",
        "original_question_count":len(rows),"candidate_replicates":len(candidate_reps),
        "reference_replicates":len(reference_reps),"agreement_count":matched,
        "compared_question_count":compared,
        "agreement_percent":round(100*matched/compared,1) if compared else None,
        "candidate_answer_coverage_percent":round(100*answered/max(1,len(rows)*len(candidate_answers)),1) if candidate_answers else 0.0,
        "capability_gaps":dict(Counter(r["evidence_capability"] for r in rows)),
        "questions":rows,
    }

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--candidate-report",type=Path,required=True)
    p.add_argument("--original-questions",type=Path,required=True)
    p.add_argument("--reference-report",type=Path)
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    candidate=json.loads(args.candidate_report.read_text(encoding="utf-8"))
    questions=json.loads(args.original_questions.read_text(encoding="utf-8"))
    reference=json.loads(args.reference_report.read_text(encoding="utf-8")) if args.reference_report else None
    result=build_question_parity(candidate,questions,reference_report=reference)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\\n",encoding="utf-8")
    print(json.dumps({k:result[k] for k in ("comparison_status","original_question_count","candidate_replicates","reference_replicates","agreement_percent","candidate_answer_coverage_percent")},indent=2))
if __name__=="__main__": main()
