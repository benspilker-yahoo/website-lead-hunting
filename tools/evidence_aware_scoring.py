"""Evidence-aware gates for OCR/DOM/CV diagnostic scoring.

Five core factors are required for a score. Image quality and interactions are
optional: score them only when supported, otherwise report them as unassessed
and exclude them without penalty. The fixed v25 point maps and thresholds
remain authoritative.
"""
from __future__ import annotations

import re

from readability_severity import READABILITY_CUES, classify_readability_severity

REQUIRED_FACTORS = (
    "hero_imagery", "design_freshness", "readability", "layout_mobile",
    "broken_images",
)
OPTIONAL_FACTORS = ("image_quality", "interactions")
VALID_SEVERITIES = {"none", "minor", "moderate", "severe"}

def _uncertain(factor: dict, reason: str, detail: str) -> None:
    factor["state"] = "uncertain"
    factor["severity"] = None
    factor["evidence_gate"] = {"status": "blocked", "reason": reason, "detail": detail}

MODERN_DESIGN_CUES = (
    "modern_hierarchy_coherent", "modern_typography_coherent",
    "modern_component_system_consistent", "modern_layout_responsive",
    "modern_color_system_coherent", "modern_presentation_coherent",
)

def _modern_design_evidence(cue_answers: dict, cue_evidence: dict, derived_signals: dict) -> dict:
    """Validate modern-design claims against measured evidence and named page areas.

    Accept canonical Area/Measurement tags and equivalent explicit viewport or
    element measurements from the text-only rubric. Generic claims remain invalid.
    """
    area_aliases = {
        "header_navigation": ("header", "navigation", "desktop_top", "mobile_top", "masthead",
                              "desktop controls", "mobile controls"),
        "hero": ("hero", "banner"),
        "main_content": ("main content", "desktop content", "mobile content",
                        "desktop sections", "mobile sections", "desktop section",
                        "mobile section", "desktop_mid", "mobile_mid", "desktop_lower",
                        "mobile_lower", "services", "service cards", "about"),
        "gallery_portfolio": ("gallery", "portfolio", "project gallery"),
        "footer_contact": ("footer", "contact", "desktop_bottom", "mobile_bottom"),
    }

    def named_areas(note: str) -> set[str]:
        found: set[str] = set()
        for match in re.finditer(r"\bArea\s*:\s*([^;\n]+)", note, re.IGNORECASE):
            label = match.group(1).strip().casefold()
            for area, aliases in area_aliases.items():
                if any(alias in label for alias in aliases):
                    found.add(area)
        normalized = note.casefold()
        for area, aliases in area_aliases.items():
            if any(re.search(r"(?<![a-z0-9_])" + re.escape(alias) + r"(?![a-z0-9_])",
                             normalized) for alias in aliases):
                found.add(area)
        return found

    def has_measurement(note: str) -> bool:
        if re.search(r"\bMeasurement\s*:", note, re.IGNORECASE):
            return bool(re.search(r"\d", note))
        numeric = bool(re.search(r"\d+(?:\.\d+)?\s*(?:px|rem|em|%|:1|x)?\b", note, re.IGNORECASE))
        measured_property = bool(re.search(
            r"\b(font|size|line[- ]height|ratio|width|height|padding|margin|border|radius|"
            r"contrast|spacing|controls|elements|sections|cards|links|colors|dimensions|"
            r"style signatures|unstyled section)\b", note, re.IGNORECASE))
        return numeric and measured_property

    cue_dimension = {
        "modern_hierarchy_coherent": "visual_hierarchy_composition",
        "modern_typography_coherent": "typography",
        "modern_component_system_consistent": "component_consistency",
        "modern_layout_responsive": "layout_conventions",
        "modern_color_system_coherent": "color_visual_consistency",
        "modern_presentation_coherent": "contemporary_presentation_patterns",
    }
    supported = []
    areas: set[str] = set()
    supported_dimensions: set[str] = set()
    inventory = derived_signals.get("design_freshness_evidence") or {}
    dimensions = inventory.get("dimensions") or {}
    for cue_id in MODERN_DESIGN_CUES:
        if str(cue_answers.get(cue_id, "")).strip().casefold() != "yes":
            continue
        note = str(cue_evidence.get(cue_id) or "")
        cue_areas = named_areas(note)
        dimension_name = cue_dimension[cue_id]
        dimension = dimensions.get(dimension_name) or {}
        measured_observations = [
            item for item in dimension.get("observations") or []
            if isinstance(item.get("measurements"), dict) and item.get("measurements")
        ]
        # A cue is supported by its own named viewport/area plus an independent
        # structured measurement from the corresponding current-run dimension.
        if cue_areas and dimension.get("status") == "evidence_available" and measured_observations:
            supported.append(cue_id)
            supported_dimensions.add(dimension_name)
            areas.update(cue_areas)
    covered = sum(1 for item in dimensions.values() if item.get("status") == "evidence_available")
    visual_validation = derived_signals.get("image_informed_visual_validation") or {}
    image_informed = (
        visual_validation.get("status") in {"validated", "paired_visual_reference_validated"}
        and visual_validation.get("image_payloads_sent") is True
        and bool(visual_validation.get("reference_id"))
    )
    # The active production path is intentionally text-only: rendered image
    # pixels are analyzed locally, while NIM receives OCR/DOM/CV measurements.
    # Requiring image bytes to be sent to NIM would make this evidence gate
    # impossible to satisfy and would contradict the privacy/transport contract.
    sufficient = (len(supported) >= 3 and len(supported_dimensions) >= 3
                  and len(areas) >= 2 and covered >= 4)
    return {"status": "sufficient" if sufficient else
                        "insufficient_text_only_not_visual_validation" if not image_informed else "insufficient",
            "supporting_cue_ids": supported, "supporting_dimensions": sorted(supported_dimensions),
            "named_area_count": len(areas), "named_areas": sorted(areas),
            "dimensions_with_evidence": covered, "required_cue_count": 3,
            "required_named_area_count": 2, "required_dimension_count": 4,
            "image_informed_validation": image_informed,
            "image_informed_validation_status": visual_validation.get("status", "unavailable")}


def _hero_clean_evidence_validation(derived_signals: dict, cue_answers: dict,
                                  cue_evidence: dict) -> dict:
    """Require current-run desktop/mobile hero, caption, OCR, and context evidence."""
    visual = derived_signals.get("hero_visual_evidence") or {}
    review = (derived_signals.get("image_evidence_review") or {}).get("hero_imagery") or {}
    if visual.get("status") != "captioned":
        return {"status": "blocked", "reason": "hero_visual_capture_not_captioned"}
    if str(cue_answers.get("no_hero_image", "")).casefold() != "no":
        return {"status": "blocked", "reason": "hero_presence_not_confirmed"}
    if str(cue_answers.get("hero_business_relevance_mismatch", "")).casefold() != "no":
        return {"status": "blocked", "reason": "hero_business_relevance_not_resolved"}
    required_clean_cues = (
        "hero_composition_fragmented", "hero_embedded_text_dominant",
        "hero_promo_overlay", "dated_nav_buttons", "image_text_obstruction",
    )
    unresolved = [cue_id for cue_id in required_clean_cues
                  if str(cue_answers.get(cue_id, "")).casefold() != "no"]
    if unresolved:
        return {"status": "blocked", "reason": "hero_visual_cues_unresolved",
                "unresolved_cues": unresolved}
    sources = {str(item.get("viewport")): item for item in visual.get("images") or []}
    reviewed = review.get("by_viewport") or {}
    relevance_note = str(cue_evidence.get("hero_business_relevance_mismatch") or "").casefold()
    supporting = {}
    for viewport in ("desktop", "mobile"):
        source = sources.get(viewport) or {}
        measured = reviewed.get(viewport) or {}
        captions = [item for item in source.get("captions") or []
                    if item.get("status") == "complete" and str(item.get("caption") or "").strip()]
        whole = next((item for item in captions if item.get("region") == "whole"), None)
        area = measured.get("rendered_area_percent_of_viewport")
        if (source.get("capture_status") != "complete"
                or source.get("caption_status") != "complete"
                or measured.get("status") != "observed"
                or not whole
                or measured.get("ocr_status") != "complete"
                or not isinstance(area, (int, float)) or area < 4
                or str(whole.get("caption")).casefold() not in relevance_note):
            return {"status": "blocked", "reason": "desktop_mobile_hero_evidence_incomplete",
                    "viewport": viewport}
        relevance = measured.get("service_relevance_evidence") or {}
        matched = relevance.get("matched_context_terms") or []
        if relevance.get("state") != "service_context_alignment_detected" or not matched:
            return {"status": "blocked", "reason": "hero_context_alignment_not_measured",
                    "viewport": viewport}
        supporting[viewport] = {
            "caption": str(whole.get("caption")).strip(),
            "rendered_area_percent": area,
            "ocr_word_box_area_percent": measured.get("ocr_word_box_area_percent"),
            "matched_context_terms": list(matched),
            "ocr_status": measured.get("ocr_status"),
            "rendered_box_px": measured.get("rendered_box_px"),
        }
    note = (
        "Current-run desktop and mobile hero regions were both rendered, locally captioned, "
        "OCR-processed, and measured against the page's service context. "
        f'Desktop caption: "{supporting["desktop"]["caption"]}" '
        f'(rendered area {supporting["desktop"]["rendered_area_percent"]}% of viewport; '
        f'OCR word-box coverage {supporting["desktop"]["ocr_word_box_area_percent"]}%). '
        f'Mobile caption: "{supporting["mobile"]["caption"]}" '
        f'(rendered area {supporting["mobile"]["rendered_area_percent"]}% of viewport; '
        f'OCR word-box coverage {supporting["mobile"]["ocr_word_box_area_percent"]}%). '
        "Both captions have measured lexical alignment with visible business/service terms. "
        "All other observable hero cues were explicitly reviewed with no detected defect. "
        "This supports hero presence and relevance only; stock-photo provenance and aesthetic quality "
        "are not inferred from OCR/DOM/captions."
    )
    return {"status": "passed", "basis": "current_run_desktop_mobile_caption_ocr_dom_context",
            "supporting_viewports": supporting, "evidence": note}


def apply_evidence_gates(replicates: list[dict], derived_signals: dict, interaction_evidence: dict | None = None) -> list[dict]:
    """Downgrade unsupported claims and reconcile readability by observed impact."""
    gates = []
    for replicate in replicates:
        factors = replicate.setdefault("factors", {})
        cue_answers = replicate.get("cue_answers") or {}
        cue_evidence = replicate.get("cue_evidence") or {}

        if interaction_evidence is not None:
            model_interaction = dict(factors.get("interactions") or {})
            functional_detail = str(interaction_evidence.get("evidence") or "").strip()
            model_detail = str(model_interaction.get("evidence") or "").strip()
            merged = dict(interaction_evidence)
            merged.update(model_interaction)
            merged["functional_evidence"] = interaction_evidence.get("functional_outcomes") or model_interaction.get("functional_evidence") or {}
            if interaction_evidence.get("state") == "not_applicable":
                # The DOM inventory is authoritative for applicability; an LLM
                # cannot make an empty control inventory applicable or vice versa.
                merged["state"] = "not_applicable"
                merged["severity"] = None
                merged["not_applicable_eligible"] = interaction_evidence.get("not_applicable_eligible") is True
                merged["functional_behavior_tested"] = interaction_evidence.get("functional_behavior_tested") is True
            if functional_detail and functional_detail not in model_detail:
                merged["evidence"] = (model_detail + " " + functional_detail).strip()[:2400]
            # The audit is shared across NIM replicates. When its bounded
            # browser-click sample is entirely successful, with no failed or
            # inconclusive actions, apply the rubric's clean-sample result
            # consistently even if a replicate omits the factor answer.
            outcomes = interaction_evidence.get("functional_outcomes") or {}
            tested = int(outcomes.get("tested_outcome_count") or 0)
            successes = int(outcomes.get("verified_success_count") or 0)
            failures = int(outcomes.get("verified_failure_count") or 0)
            inconclusive = int(outcomes.get("inconclusive_count") or 0) + int(outcomes.get("inconclusive_timeout_count") or 0)
            if tested >= 10 and successes == tested and failures == 0 and inconclusive == 0:
                merged["state"] = "assessed"
                merged["severity"] = "none"
                merged["functional_behavior_tested"] = True
                merged["evidence"] = (
                    f"Current-run safe browser audit verified {successes}/{tested} tested actions successful, "
                    "with 0 verified failures and 0 inconclusive outcomes. "
                    "This clean result applies only to the tested sample; untested controls and forms remain unverified. "
                    + functional_detail
                ).strip()[:2400]
                merged["evidence_gate"] = {
                    "status": "passed", "basis": "current_run_verified_clean_interaction_sample",
                    "tested_outcome_count": tested, "untested_controls_remain_unverified": True,
                }
            elif merged.get("state") == "assessed" and merged.get("severity") == "none":
                merged["state"] = "uncertain"
                merged["severity"] = None
                merged["evidence_gate"] = {
                    "status": "blocked", "reason": "interaction_sample_insufficient_for_clean_result",
                    "tested_outcome_count": tested, "verified_success_count": successes,
                    "verified_failure_count": failures, "inconclusive_count": inconclusive,
                    "minimum_clean_sample_size": 10,
                }
            factors["interactions"] = merged
        interaction = factors.get("interactions")
        if interaction and interaction.get("state") == "not_applicable" and not (
            interaction.get("not_applicable_eligible") is True
            and interaction.get("functional_behavior_tested") is False
        ):
            _uncertain(
                interaction, "interaction_not_applicable_without_empty_control_inventory",
                "Interactions may be not applicable only when the desktop and mobile DOM inventories both confirm that no relevant controls exist.",
            )

        image_bridge = (derived_signals.get("factor_evidence_bridge") or {}).get("image_quality") or {}
        image_reconciliation = image_bridge.get("eligibility_reconciliation") or {}
        image_asset_count = int(image_bridge.get("asset_count") or 0)
        image_candidate_count = int(image_bridge.get("asset_candidate_count") or 0)
        image_duplicate_count = int(image_bridge.get("asset_duplicate_content_count") or 0)
        image_terminal_missing_count = int(image_bridge.get("asset_terminal_missing_count") or 0)
        image_unresolved_error_count = int(
            image_bridge.get("asset_unresolved_retrieval_error_count",
                             image_bridge.get("asset_retrieval_error_count") or 0)
        )
        image_inventory_accounted_count = (
            image_asset_count + image_duplicate_count + image_terminal_missing_count
        )
        complete_no_content_image_inventory = (
            image_candidate_count > 0
            and image_inventory_accounted_count == image_candidate_count
            and int(image_bridge.get("review_eligible_asset_count") or 0) == 0
            and int(image_bridge.get("excluded_asset_count") or 0) == image_asset_count
            and image_unresolved_error_count == 0
            and image_reconciliation.get("status") == "reconciled"
        )
        if complete_no_content_image_inventory:
            quality = factors.setdefault("image_quality", {})
            quality.update({
                "state": "assessed", "severity": "none",
                "source": "complete_current_run_image_inventory",
                "evidence": (
                    f"Complete current-run image inventory accounted for {image_candidate_count} DOM references: "
                    f"{image_asset_count} unique retrieved assets, {image_duplicate_count} duplicate-content references, "
                    f"and {image_terminal_missing_count} confirmed HTTP 404 sources; "
                    f"0 eligible content images and {int(image_bridge.get('excluded_asset_count') or 0)} utility/decorative assets. "
                    "No unresolved retrieval errors remain. No content-image assets were present to assess; "
                    "hero presence and broken hero media are assessed separately."
                ),
            })
        for factor_name in ("hero_imagery", "image_quality", "readability", "layout_mobile"):
            value = factors.get(factor_name)
            evidence = str((value or {}).get("evidence") or "").strip().casefold()
            if value and value.get("state") == "assessed" and value.get("severity") == "none" and not (
                factor_name == "image_quality" and complete_no_content_image_inventory
            ) and (
                not evidence or "no positive cue" in evidence or "no evidence note" in evidence
                or evidence in {"none", "not provided", "no issues found"}
            ):
                _uncertain(
                    value, "clean_result_without_cue_level_evidence",
                    "A clean factor result requires affirmative evidence that the relevant checks were observable; an empty or generic no-positive-cue response is not proof of absence.",
                )

        hero = factors.get("hero_imagery")
        # Reconcile the deterministic current-run hero validation into the factor
        # record even when NIM abstained on the aggregate factor label. Promotion
        # is allowed only for a clean result and only after every observable cue
        # required by _hero_clean_evidence_validation is explicitly resolved.
        # generic_stock_photo is intentionally excluded: OCR/DOM/captions cannot
        # establish provenance, so that cue may remain not_visible without
        # blocking an otherwise complete presence/relevance assessment.
        if hero and hero.get("state") in {"assessed", "uncertain"} and hero.get("severity") in {None, "none"}:
            hero_validation = _hero_clean_evidence_validation(
                derived_signals, cue_answers, cue_evidence)
            replicate["hero_evidence_validation"] = {
                **(replicate.get("hero_evidence_validation") or {}),
                **hero_validation,
            }
            if hero_validation.get("status") != "passed":
                _uncertain(
                    hero, "hero_imagery_current_run_evidence_incomplete",
                    "A clean hero result requires observed desktop and mobile hero regions, complete local captions and OCR, measured service-context alignment, and explicit NO decisions for the other observable hero cues. Unresolved observable cues remain uncertain. Stock-photo provenance is not inferred from text-only evidence.",
                )
            else:
                hero["state"] = "assessed"
                hero["severity"] = "none"
                hero["source"] = "current_run_ocr_dom_caption_evidence"
                hero["evidence_gate"] = {
                    "status": "passed",
                    "basis": hero_validation["basis"],
                    "supporting_viewports": hero_validation["supporting_viewports"],
                }
                hero["evidence"] = hero_validation["evidence"]

        readability = factors.get("readability")
        if readability and readability.get("state") == "assessed":
            expected = classify_readability_severity(cue_answers, cue_evidence)
            positive = [key for key in READABILITY_CUES
                        if str(cue_answers.get(key, "")).strip().casefold() == "yes"]
            unsupported = [key for key in positive
                           if not str(cue_evidence.get(key) or "").strip()]
            if expected == "uncertain":
                _uncertain(
                    readability, "readability_scope_not_observable",
                    "The available cues do not establish whether readability was clean or defective. NOT_VISIBLE findings cannot be treated as clean.",
                )
            elif unsupported:
                _uncertain(
                    readability, "readability_positive_cue_missing_evidence",
                    "Positive readability cues require their own evidence note; unsupported claims cannot affect severity.",
                )
            else:
                prior = readability.get("severity")
                readability["severity"] = expected
                readability["evidence_gate"] = {
                    "status": "passed",
                    "basis": "primary_content_impact" if expected == "severe" else
                             "prominent_or_recurring_impact" if expected == "moderate" else
                             "localized_issue_or_observed_clean_state",
                    "supporting_cue_ids": positive,
                    "model_severity_before_reconciliation": prior,
                    "severity_reconciled": prior != expected,
                }

        design = factors.get("design_freshness")
        if design and design.get("state") == "assessed":
            severity = design.get("severity")
            positive_design_cues = [
                cue_id for cue_id, answer in cue_answers.items()
                if str(answer).strip().casefold() == "yes"
                and ("design" in cue_id or "legacy_" in cue_id or "dated_" in cue_id
                     or "visual_inconsistency" in cue_id)
                and str(cue_evidence.get(cue_id) or "").strip()
            ]
            visual_validation = derived_signals.get("image_informed_visual_validation") or {}
            paired_visual_validated = (
                visual_validation.get("status") in {"validated", "paired_visual_reference_validated"}
                and visual_validation.get("image_payloads_sent") is True
                and bool(visual_validation.get("reference_id"))
            )
            calibrated = (derived_signals.get("measured_design_style") or {}).get(
                "calibration", {}
            ).get("status") == "validated" and paired_visual_validated
            cue_modern = _modern_design_evidence(cue_answers, cue_evidence, derived_signals)
            legacy_modern = calibrated and (
                (derived_signals.get("measured_design_style") or {}).get(
                    "affirmative_modern_evidence", {}
                ).get("status") == "sufficient"
            )
            affirmative_modern = legacy_modern or cue_modern.get("status") == "sufficient"
            if severity == "none" and not affirmative_modern:
                _uncertain(
                    design, "no_affirmative_modern_design_evidence",
                    "A clean design-freshness result requires either validated calibrated modern evidence or at least three independently supported modern-evidence cues across two named areas and four measured dimensions. Absence of positive dated-design cues is not proof of a current design.",
                )
            elif severity != "none" and not positive_design_cues:
                mobile_responsive_no = str(cue_answers.get("modern_layout_responsive", "")).strip().casefold() == "no"
                if mobile_responsive_no:
                    _uncertain(
                        design, "mobile_responsiveness_is_not_design_age",
                        "The desktop-width layout scaled to the physical mobile viewport is a verified mobile-usability/responsiveness defect and belongs in layout_mobile. It does not, by itself, establish dated visual styling or design age. No positive dated-design cue with its own evidence note was supplied; keep design_freshness uncertain.",
                    )
                else:
                    _uncertain(
                        design, "dated_design_claim_not_grounded",
                        "A non-zero design-freshness severity requires at least one positive dated-design cue with its own evidence note.",
                    )
            else:
                design["evidence_gate"] = {
                    "status": "passed",
                    "basis": ("six_dimension_modern_evidence" if severity == "none" and cue_modern.get("status") == "sufficient"
                              else "calibrated_modern_evidence" if severity == "none" else "positive_design_cues"),
                    "supporting_cue_ids": positive_design_cues or cue_modern.get("supporting_cue_ids", []),
                    "modern_evidence_validation": cue_modern if severity == "none" else None,
                }

        quality = factors.get("image_quality")
        if quality:
            image_bridge = (derived_signals.get("factor_evidence_bridge") or {}).get("image_quality") or {}
            reconciliation = image_bridge.get("eligibility_reconciliation") or {}
            asset_count = int(image_bridge.get("asset_count") or 0)
            eligible_count = int(image_bridge.get("review_eligible_asset_count") or 0)
            excluded_count = int(image_bridge.get("excluded_asset_count") or 0)
            retrieval_errors = int(image_bridge.get("asset_retrieval_error_count") or 0)
            candidate_count = int(image_bridge.get("asset_candidate_count") or 0)
            duplicate_count = int(image_bridge.get("asset_duplicate_content_count") or 0)
            terminal_missing_count = int(image_bridge.get("asset_terminal_missing_count") or 0)
            unresolved_errors = int(image_bridge.get(
                "asset_unresolved_retrieval_error_count", retrieval_errors
            ))
            complete_no_content_assets = (
                candidate_count > 0
                and asset_count + duplicate_count + terminal_missing_count == candidate_count
                and eligible_count == 0 and excluded_count == asset_count
                and unresolved_errors == 0 and reconciliation.get("status") == "reconciled"
            )
            if complete_no_content_assets and quality.get("state") == "assessed" and quality.get("severity") == "none":
                quality["evidence"] = (
                    f"Complete current-run image inventory accounted for {candidate_count} DOM references: "
                    f"{asset_count} unique retrieved assets, {duplicate_count} duplicate-content references, "
                    f"and {terminal_missing_count} confirmed HTTP 404 sources. "
                    f"There were 0 eligible content images and {excluded_count} utility/decorative assets, "
                    "with no unresolved retrieval errors. There were no content-image assets on which to assess "
                    "technical or aesthetic quality; hero presence and broken hero media are assessed separately."
                )
                quality["evidence_gate"] = {
                    "status": "passed", "basis": "complete_inventory_no_eligible_content_images",
                    "asset_count": asset_count, "eligible_content_asset_count": 0,
                    "excluded_utility_asset_count": excluded_count,
                    "duplicate_content_reference_count": duplicate_count,
                    "confirmed_missing_source_count": terminal_missing_count,
                    "unresolved_retrieval_error_count": 0,
                }
            elif quality.get("state") == "assessed":
                quality_validation = (derived_signals.get("image_region_metrics") or {}).get(
                    "quality_validation", {}
                )
                if quality_validation.get("status") != "calibrated":
                    _uncertain(
                        quality, "image_quality_not_calibrated",
                        "Sharpness, upscaling, color and edge metrics are screening proxies; semantic relevance and aesthetic quality have not been validated against labeled examples.",
                    )
                else:
                    quality["evidence_gate"] = {
                        "status": "passed", "basis": "calibrated_local_image_quality_validation"
                    }

        for factor_name in REQUIRED_FACTORS:
            value = factors.get(factor_name)
            if value is None:
                factors[factor_name] = {
                    "state": "uncertain", "severity": None, "source": "evidence_gate",
                    "evidence": "Required factor was not returned by the OCR assessment.",
                    "evidence_gate": {"status": "blocked", "reason": "factor_missing"},
                }

        not_applicable = [
            name for name in OPTIONAL_FACTORS
            if name == "interactions" and factors.get(name, {}).get("state") == "not_applicable"
            and factors.get(name, {}).get("severity") is None
            and factors.get(name, {}).get("not_applicable_eligible") is True
        ]
        blocked = [
            name for name in REQUIRED_FACTORS
            if name not in factors or factors[name].get("state") != "assessed"
            or factors[name].get("severity") not in VALID_SEVERITIES
        ]
        optional_assessed = [
            name for name in OPTIONAL_FACTORS
            if factors.get(name, {}).get("state") == "assessed"
            and factors.get(name, {}).get("severity") in VALID_SEVERITIES
        ]
        optional_unassessed = [
            name for name in OPTIONAL_FACTORS
            if name not in optional_assessed and name not in not_applicable
        ]
        replicate["evidence_coverage"] = {
            "required_factor_count": len(REQUIRED_FACTORS),
            "assessed_factor_count": len(REQUIRED_FACTORS) - len(blocked),
            "assessed_factors": [name for name in REQUIRED_FACTORS if name not in blocked],
            "optional_factor_count": len(OPTIONAL_FACTORS),
            "optional_assessed_factors": optional_assessed,
            "optional_unassessed_factors": optional_unassessed,
            "not_applicable_factors": not_applicable,
            "blocked_factors": blocked,
            "score_eligible": not blocked,
        }
        gates.append({"replicate": replicate.get("replicate"), **replicate["evidence_coverage"]})
    return gates

def score_replicate(replicate: dict, factor_max: dict, severity_points: dict,
                    design_points: dict, interaction_points: dict) -> dict:
    """Return a partial diagnostic for transparency, but no score without full factor coverage."""
    factors = replicate.get("factors") or {}
    assessed = {
        name: value for name, value in factors.items()
        if name in factor_max and value.get("state") == "assessed"
        and value.get("severity") in severity_points
    }
    points = sum(
        (design_points[value["severity"]] if name == "design_freshness" else
         interaction_points[value["severity"]] if name == "interactions" else
         severity_points[value["severity"]])
        for name, value in assessed.items()
    )
    capacity = sum(factor_max[name] for name in assessed)
    partial_score = round(100 * points / capacity, 1) if capacity else None
    coverage = replicate.get("evidence_coverage") or {}
    required_assessed = all(name in assessed for name in REQUIRED_FACTORS)
    eligible = bool(coverage.get("score_eligible")) and required_assessed
    return {
        "score": partial_score if eligible else None,
        "partial_score": partial_score,
        "score_status": "eligible" if eligible else "withheld_insufficient_evidence",
        "assessed_factor_count": len(assessed),
        "required_factor_count": len(REQUIRED_FACTORS),
        "assessed_factors": sorted(assessed),
        "excluded_factors": sorted(name for name in (*REQUIRED_FACTORS, *OPTIONAL_FACTORS) if name not in assessed),
        "optional_unassessed_factors": list(coverage.get("optional_unassessed_factors") or []),
        "scored_points": points,
        "available_points": capacity,
    }
