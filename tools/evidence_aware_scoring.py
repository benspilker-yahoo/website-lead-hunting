"""Evidence-aware gates for OCR/DOM/CV diagnostic scoring.

The OCR path may report observations for every factor, but an answer is not
scoreable unless the required evidence capability is present. This module
keeps v25 factor weights untouched and withholds the aggregate score whenever
any required factor is unassessed.
"""
from __future__ import annotations

import re

from readability_severity import READABILITY_CUES, classify_readability_severity

REQUIRED_FACTORS = (
    "hero_imagery", "image_quality", "design_freshness", "readability",
    "layout_mobile", "broken_images", "interactions",
)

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
        "header_navigation": ("header", "navigation", "desktop_top", "mobile_top", "masthead"),
        "hero": ("hero", "banner"),
        "main_content": ("main content", "desktop_mid", "mobile_mid", "desktop_lower",
                        "mobile_lower", "services", "service cards", "about"),
        "gallery_portfolio": ("gallery", "portfolio", "project gallery"),
        "footer_contact": ("footer", "contact", "desktop_bottom", "mobile_bottom"),
    }

    def named_areas(note: str) -> set[str]:
        found: set[str] = set()
        for match in re.finditer(r"\\bArea\\s*:\\s*([^;\\n]+)", note, re.IGNORECASE):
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
        if re.search(r"\\bMeasurement\\s*:", note, re.IGNORECASE):
            return bool(re.search(r"\\d", note))
        numeric = bool(re.search(r"\\d+(?:\\.\\d+)?\\s*(?:px|rem|em|%|:1|x)?\\b", note, re.IGNORECASE))
        measured_property = bool(re.search(
            r"\\b(font|size|line[- ]height|ratio|width|height|padding|margin|border|radius|"
            r"contrast|spacing|controls|elements|sections|cards|links|colors|dimensions|"
            r"style signatures|unstyled section)\\b", note, re.IGNORECASE))
        return numeric and measured_property

    supported = []
    areas: set[str] = set()
    for cue_id in MODERN_DESIGN_CUES:
        if str(cue_answers.get(cue_id, "")).strip().casefold() != "yes":
            continue
        note = str(cue_evidence.get(cue_id) or "")
        cue_areas = named_areas(note)
        if cue_areas and has_measurement(note):
            supported.append(cue_id)
            areas.update(cue_areas)
    inventory = derived_signals.get("design_freshness_evidence") or {}
    dimensions = inventory.get("dimensions") or {}
    covered = sum(1 for item in dimensions.values() if item.get("status") == "evidence_available")
    sufficient = len(supported) >= 3 and len(areas) >= 2 and covered >= 4
    return {"status": "sufficient" if sufficient else "insufficient",
            "supporting_cue_ids": supported, "named_area_count": len(areas),
            "named_areas": sorted(areas), "dimensions_with_evidence": covered,
            "required_cue_count": 3, "required_named_area_count": 2,
            "required_dimension_count": 4}


def caption_supported_hero_cues(hero_bridge: dict | None) -> dict:
    """Resolve only hero mismatch/composition questions supported by local captions."""
    bridge = hero_bridge or {}
    if bridge.get("status") != "captioned":
        return {}
    viewports = bridge.get("by_viewport") or {}
    desktop = viewports.get("desktop") or {}
    mobile = viewports.get("mobile") or {}
    if desktop.get("status") != "observed" or mobile.get("status") != "observed":
        return {}
    desktop_captions = desktop.get("captions_by_region") or desktop.get("captions") or []
    mobile_captions = mobile.get("captions") or []
    caption_text = " ".join(str(item.get("caption") or "") for item in desktop_captions + mobile_captions).casefold()
    service = desktop.get("service_relevance_evidence") or {}
    matched_terms = [str(term).strip() for term in service.get("matched_context_terms") or []
                    if str(term).strip() and str(term).casefold() in caption_text]
    if service.get("state") != "service_context_alignment_detected" or not matched_terms:
        return {}
    whole = next((str(item.get("caption") or "") for item in desktop_captions
                  if item.get("region") == "whole"), "")
    mobile_whole = next((str(item.get("caption") or "") for item in mobile_captions
                         if item.get("region") == "whole"), "")
    result = {
        "hero_business_relevance_mismatch": {
            "choice": "no",
            "evidence": ("Local desktop hero captions describe " + whole[:260] +
                         "; matched service-context term(s): " + ", ".join(matched_terms) +
                         ". Mobile hero media is also present; its caption: " + mobile_whole[:180] +
                         ". This resolves mismatch only, not aesthetic quality or photographic provenance.")
        }
    }
    composition = desktop.get("composition_evidence") or {}
    left = str(composition.get("left_panel_caption") or "")
    right = str(composition.get("right_panel_caption") or "")
    try:
        overlap = float(composition.get("panel_caption_token_overlap"))
    except (TypeError, ValueError):
        overlap = 0.0
    if (composition.get("state") == "panel_subject_cues_overlap"
            and overlap >= 0.25 and left and right
            and any(term.casefold() in (left + " " + right).casefold() for term in matched_terms)):
        result["hero_composition_fragmented"] = {
            "choice": "no",
            "evidence": (f"Desktop hero panel captions overlap by {overlap:.3f}: left={left[:220]!r}; "
                         f"right={right[:220]!r}. Both include service-aligned subject cues; no competing "
                         "subject split is evidenced. This is a caption-consistency check, not an aesthetic rating.")
        }
    return result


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

        for factor_name in ("hero_imagery", "image_quality", "readability", "layout_mobile"):
            value = factors.get(factor_name)
            evidence = str((value or {}).get("evidence") or "").strip().casefold()
            if value and value.get("state") == "assessed" and value.get("severity") == "none" and (
                not evidence or "no positive cue" in evidence or "no evidence note" in evidence
                or evidence in {"none", "not provided", "no issues found"}
            ):
                _uncertain(
                    value, "clean_result_without_cue_level_evidence",
                    "A clean factor result requires affirmative evidence that the relevant checks were observable; an empty or generic no-positive-cue response is not proof of absence.",
                )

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
            calibrated = (derived_signals.get("measured_design_style") or {}).get(
                "calibration", {}
            ).get("status") == "validated"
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
                _uncertain(
                    design, "dated_design_claim_not_grounded",
                    "A non-zero design-freshness severity requires at least one positive design cue with its own evidence note.",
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
        if quality and quality.get("state") == "assessed":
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
            name for name in REQUIRED_FACTORS
            if name == "interactions" and factors[name].get("state") == "not_applicable"
            and factors[name].get("severity") is None
            and factors[name].get("not_applicable_eligible") is True
        ]
        blocked = [
            name for name in REQUIRED_FACTORS
            if name not in not_applicable and (
                factors[name].get("state") != "assessed"
                or factors[name].get("severity") not in {"none", "minor", "moderate", "severe"}
            )
        ]
        replicate["evidence_coverage"] = {
            "required_factor_count": len(REQUIRED_FACTORS),
            "assessed_factor_count": len(REQUIRED_FACTORS) - len(blocked),
            "assessed_factors": [name for name in REQUIRED_FACTORS if name not in blocked],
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
    eligible = bool(coverage.get("score_eligible")) and len(assessed) == len(REQUIRED_FACTORS)
    return {
        "score": partial_score if eligible else None,
        "partial_score": partial_score,
        "score_status": "eligible" if eligible else "withheld_insufficient_evidence",
        "assessed_factor_count": len(assessed),
        "required_factor_count": len(REQUIRED_FACTORS),
        "assessed_factors": sorted(assessed),
        "excluded_factors": sorted(name for name in REQUIRED_FACTORS if name not in assessed),
        "scored_points": points,
        "available_points": capacity,
    }
