"""Image-enabled design-freshness rubric for controlled Lawson calibration.

This is an experimental overlay. It preserves the v25 factor point weights and
all non-design cue definitions while broadening the visual evidence requested
for design freshness.
"""
from __future__ import annotations

import nim_visual_cue_calibration_v9 as v9
from nim_visual_cue_calibration import SEVERITY_ORDER, count_yes, cues_to_severity

CUE_QUESTIONS = {key: list(value) for key, value in v9.CUE_QUESTIONS.items()}
CUE_QUESTIONS["design_freshness_desktop"] = [
    ("overall_visual_age_desktop", "Considering the complete visible desktop design, does its combined visual language look noticeably dated or legacy rather than current and professionally composed? Answer yes only with concrete visual evidence from at least one named major area; do not rely on personal taste, business category, or age assumptions."),
    ("legacy_typography_branding_desktop", "Do the typography, logo/branding treatment, heading hierarchy, or text styling visibly use dated conventions that weaken the overall presentation? Name the specific treatment and screenshot area."),
    ("legacy_navigation_controls_desktop", "Do the navigation, buttons, links, menus, or controls use visibly dated presentation or interaction styling (not merely simple rectangular buttons)? Name the specific treatment and area."),
    ("legacy_section_presentation_desktop", "Do repeated content sections, galleries, service blocks, dividers, or image presentations use visibly dated layout conventions or inconsistent component styling? Name the specific treatment and areas."),
    ("legacy_color_surface_desktop", "Does the combination of color blocking, backgrounds, borders, textures, or surface treatments create a visibly dated overall presentation? A color preference or one strong color alone is not enough; identify the combination and area."),
    ("visual_inconsistency_desktop", "Are there clear inconsistencies in typography, spacing, component treatment, image presentation, or visual hierarchy across major desktop sections that make the site feel assembled from legacy styles? Cite two areas and the inconsistency."),
    ("multiple_areas_dated_desktop", "Do concrete dated-design cues recur across at least two major desktop areas? Name the areas and distinct cues. This does not require three decorative effects; an overall dated composition supported by multiple concrete cues qualifies."),
]
CUE_QUESTIONS["design_freshness_mobile"] = [
    ("overall_visual_age_mobile", "Considering the complete visible mobile design, does its combined visual language look noticeably dated or legacy rather than current and professionally composed? Cite concrete visible evidence; do not infer from desktop or personal taste."),
    ("legacy_typography_branding_mobile", "Do the visible mobile typography, logo/branding, heading hierarchy, or text styling use dated conventions that weaken the presentation? Name the treatment and area."),
    ("legacy_navigation_controls_mobile", "Do mobile navigation, buttons, links, menus, or controls use visibly dated presentation or interaction styling? Name the treatment and area."),
    ("legacy_section_presentation_mobile", "Do visible mobile content sections, galleries, service blocks, dividers, or image presentations use dated or inconsistent component styling? Cite the treatment and area."),
    ("legacy_color_surface_mobile", "Does the combination of mobile color blocking, backgrounds, borders, textures, or surface treatments create a visibly dated presentation? A color preference alone is not enough."),
    ("visual_inconsistency_mobile", "Are there clear inconsistencies in typography, spacing, component treatment, image presentation, or hierarchy across visible mobile sections? Cite the areas and inconsistency."),
    ("multiple_areas_dated_mobile", "Do concrete dated-design cues recur across at least two major mobile areas? Name the areas and distinct cues; three decorative effects are not required."),
]

def freshness_severity(cue_answers: dict) -> tuple[str, str, str]:
    desktop_ids = [key for key, _ in CUE_QUESTIONS["design_freshness_desktop"]]
    mobile_ids = [key for key, _ in CUE_QUESTIONS["design_freshness_mobile"]]
    # The multi-area field corroborates location, but is not itself a dated-pattern cue.
    desktop_count = count_yes(cue_answers, [key for key in desktop_ids if key != "multiple_areas_dated_desktop"])
    mobile_count = count_yes(cue_answers, [key for key in mobile_ids if key != "multiple_areas_dated_mobile"])
    desktop_multi = cue_answers.get("multiple_areas_dated_desktop") == "yes"
    mobile_multi = cue_answers.get("multiple_areas_dated_mobile") == "yes"

    def severity(count: int, multi: bool) -> str:
        if count >= 3 and multi:
            return "severe"
        if count >= 2:
            return "moderate"
        if count == 1:
            return "minor"
        return "none"

    desktop = severity(desktop_count, desktop_multi)
    mobile = severity(mobile_count, mobile_multi)
    overall = desktop if SEVERITY_ORDER[desktop] >= SEVERITY_ORDER[mobile] else mobile
    return overall, desktop, mobile

def cue_factor_severities(cue_answers: dict) -> tuple[dict, str, str]:
    overall, desktop, mobile = freshness_severity(cue_answers)
    factors = {
        "design_freshness": overall,
        "readability": cues_to_severity(count_yes(cue_answers, [cid for cid, _ in CUE_QUESTIONS["readability"]]), "readability", cue_answers),
        "layout_mobile": cues_to_severity(count_yes(cue_answers, [cid for cid, _ in CUE_QUESTIONS["layout_mobile"]]), "layout_mobile", cue_answers),
        "hero_imagery": cues_to_severity(0, "hero_imagery", cue_answers),
        "image_quality": cues_to_severity(count_yes(cue_answers, [cid for cid, _ in CUE_QUESTIONS["image_quality"]]), "image_quality", cue_answers),
        "interactions": cues_to_severity(count_yes(cue_answers, [cid for cid, _ in CUE_QUESTIONS["interactions"]]), "interactions", cue_answers),
        "broken_images": ("severe" if cue_answers.get("multiple_visible_broken_images") == "yes"
                          else "moderate" if cue_answers.get("visible_broken_images") == "yes" else "none"),
    }
    return factors, desktop, mobile

def make_cue_prompt(business: str, website: str, page_flow_context: str) -> str:
    original = v9.CUE_QUESTIONS
    v9.CUE_QUESTIONS = CUE_QUESTIONS
    try:
        prompt = v9.make_cue_prompt(business, website, page_flow_context)
    finally:
        v9.CUE_QUESTIONS = original
    prompt += (
        "\n\nEXPERIMENTAL DESIGN-FRESHNESS INSTRUCTIONS: You have actual desktop and mobile screenshot images. "
        "Inspect the rendered visual design, not just text or DOM. Judge the overall visual language and professional "
        "presentation using concrete evidence: branding, typography, hierarchy, spacing, navigation/controls, section "
        "composition, image treatment, color/surface treatment, and consistency across major areas. A site can be dated "
        "without starbursts, bevels, glossy effects, or clip-art. Do not require three decorative legacy effects. "
        "One concrete weakness is minor; two independently supported cues are moderate; three or more cues with "
        "cross-area corroboration can be severe. Do not mark a site dated merely because it is simple, colorful, uses "
        "serif fonts, has whitespace, or differs from current trends. If the screenshot evidence is insufficient, use "
        "NOT_VISIBLE rather than NO. For a zero design-freshness result, explain which current/polished elements are "
        "actually visible in the screenshots and why they outweigh any apparent dated cues."
    )
    return prompt
