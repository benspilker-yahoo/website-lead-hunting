# Website assessment calibration rubric

Version: 1.3.0  
Status: `fixed-factors-v25-nav5` scoring amendment implemented on the Yahoo test branch; the pinned v25 base evaluator remains unchanged.

## Purpose and review protocol

Label observable website quality, not business quality, personal taste, brand age, or technology stack. Review the same evidence package at desktop and mobile sizes. Cite concrete evidence (capture, DOM element, measurement, or interaction result). Do not infer a defect from missing evidence. Use UNASSESSABLE when evidence is insufficient; use NOT_APPLICABLE only when the factor genuinely does not apply.

Severity:
- NONE: sufficient evidence was inspected and no material issue was found.
- MINOR: localized issue with limited effect; experience remains clear and usable.
- MODERATE: repeated or prominent issue that meaningfully degrades experience.
- SEVERE: pervasive or critical issue substantially prevents understanding, access, or task completion.
- UNASSESSABLE: evidence is insufficient or invalid.
- NOT_APPLICABLE: factor genuinely does not apply.

Reviewers label independently before adjudication. Preserve original labels, reviewer IDs, evidence references, and adjudication rationale. Never overwrite disagreement.

## Seven factor rubrics

### 1. Hero imagery (hero_imagery)
Assess the primary above-the-fold visual/hero treatment on desktop and mobile: presence, prominence, relevance to the business/offer, crop/composition, and whether text overlays obscure the subject. A photographic hero is not mandatory; a deliberate typographic or color-led hero can be effective.
- NONE: clear, intentional hero presentation; visual supports the business or offer.
- MINOR: small crop, prominence, or relevance weakness.
- MODERATE: hero is absent where an introductory focal point is needed, or imagery is weak/mismatched and materially reduces clarity.
- SEVERE: presentation is confusing, misleading, broken, or substantially obstructs the primary message.
Evidence: viewport screenshot, hero bounds, source asset/caption/alt text, visible text, reviewer relevance rationale.

### 2. Image quality (image_quality)
Assess technical rendering separately from semantic relevance and aesthetics. Inspect full-resolution source and rendered appearance. Consider blur, pixelation, compression, distortion, aspect-ratio damage, and upscaling. Do not infer poor quality from low sharpness alone (e.g. intentional soft imagery).
- NONE: prominent images render cleanly at displayed size.
- MINOR: isolated, low-impact technical defect.
- MODERATE: prominent or repeated technical defects.
- SEVERE: major imagery is visibly broken, unreadable, or substantially degraded.
Evidence: asset hash/path, original and rendered dimensions, crop, local metrics, screenshot, human visual note. Semantic relevance and aesthetic appeal are separate annotations. Sharpness, upscaling, edge density, brightness, saturation, and color concentration remain screening features only; no numeric proxy cutoff may create a severity until evaluated on site-held-out human labels.

### 3. Design freshness (design_freshness)
Judge coherence and contemporary usability in context, not publication date or fashion. Review six dimensions: visual hierarchy/composition; typography; component consistency; layout conventions; color/visual consistency; contemporary presentation patterns. No individual font, color, gradient, shadow, border radius, or CSS technique is inherently dated.
- NONE: affirmative evidence of coherent, intentional presentation across independent dimensions; absence of dated cues alone is insufficient.
- MINOR: one localized inconsistency or a small number of dated conventions with limited impact.
- MODERATE: multiple independent dimensions show persistent dated/inconsistent patterns that weaken clarity or trust.
- SEVERE: pervasive visual incoherence or obsolete presentation materially impairs understanding or use.
Evidence: desktop/mobile captures and specific examples from at least two independent dimensions for non-zero labels. Site age is never evidence.

### 4. Readability (readability)
Assess legibility and comprehension: text size, contrast, line length, line height, density, hierarchy, overlays, and content clarity. Distinguish WCAG threshold failures from broader readability judgments.
- NONE: primary content is comfortably legible at supported viewports.
- MINOR: isolated low-contrast, small-text, or density issue, especially in footer/legal/utility content.
- MODERATE: a material issue affects prominent content or issues recur across at least two distinct prominent sections.
- SEVERE: primary content is substantially unreadable or inaccessible.
Evidence: computed contrast and typography samples, text/element locations, screenshots, viewport, applicable accessibility criterion. A contrast threshold alone does not determine the whole factor; duplicate observations of the same text/region are not recurrence.

### 5. Mobile layout (layout_mobile)
Assess responsive behavior at declared mobile viewports: horizontal overflow, clipping, overlap, unusable spacing, text wrapping, navigation, image sizing, touch-target layout, and mobile-menu usability. Distinguish visual layout from interaction functionality.
- NONE: key content and controls adapt without material layout defects.
- MINOR: isolated spacing, clipping, sizing, or low-impact navigation issue.
- MODERATE: repeated responsive defects materially impair navigation or reading, including independently evidenced nested-menu complexity that makes finding destinations meaningfully harder.
- SEVERE: key content or primary tasks are inaccessible on mobile, or the mobile navigation is substantially unusable.
Evidence: viewport dimensions, DOM geometry, overflow/overlap measurements, screenshots, element references, menu depth, expanded/collapsed states, disclosure labels, touch-target dimensions, menu-area ratio, and observed navigation steps.

#### Navigation-specific mobile defect rule (`fixed-factors-v25-nav5` amendment)
A submenu is not inherently defective. A single clearly labeled, easy-to-expand and dismiss submenu receives no navigation deduction solely for existing. When evidence confirms multiple levels of nested mobile navigation and the hierarchy materially increases visitor effort or obscures destinations, record a distinct `nested_mobile_navigation` defect under `layout_mobile`.

- Additional deduction: **5 points** within `layout_mobile` for one confirmed, independently evidenced nested-navigation usability defect.
- Menu depth alone never qualifies. Require same-session touchscreen activation and expansion evidence (or a separately reviewed historical touch capture), at least two independent capture runs, screenshot plus DOM/panel evidence, and a human-confirmed explanation of the unnecessary visitor effort.
- The review record must carry a stable issue ID, distinct evidence references, and an explicit root-cause review confirming that the nested drill-down is not merely viewport scaling or the already-scored undersized-touch-target issue.
- The 5-point navigation defect is additive to other independently evidenced `layout_mobile` defects, including undersized touch targets, only when those are distinct root causes. Repeated observations of the same issue ID never multiply points.
- Apply the existing `layout_mobile` factor cap of 50; the additive deduction cannot exceed the remaining factor capacity.
- If the numeric score crosses a qualification band, retain the prior qualification verdict and flag `promotion_review_required` rather than silently promoting the lead.
- Dated visual styling is a separate `design_freshness` concern and requires multiple independent visual cues; do not transfer the same nested-menu usability defect into `design_freshness`.

The Yahoo test branch applies this as the separately versioned `fixed-factors-v25-nav5` adapter over the unchanged pinned v25 base evaluator. No new factor or change to the base v25 severity weights is introduced. Hometown production remains untouched.

### 6. Broken images (broken_images)
Assess image resource and rendered presentation failures: failed requests, invalid sources, broken placeholders, and missing prominent images. Do not label intentionally empty decorative slots or blocked third-party trackers as broken without corroboration.
- NONE: inspected image resources load and render as intended.
- MINOR: one non-prominent image failure.
- MODERATE: repeated failures or one prominent image failure.
- SEVERE: primary imagery or a large portion of the page is broken.
Evidence: request URL/status, natural dimensions, complete/naturalWidth, DOM location, screenshot confirmation.

### 7. Interactions (interactions)
Assess actual behavior of links, navigation, buttons, forms, menus, keyboard operation, focus visibility, accessible names, and touch operation. A non-activating DOM inventory cannot establish functional success.
- NONE: tested primary controls work and are operable with relevant input methods.
- MINOR: isolated non-critical control or accessibility defect.
- MODERATE: repeated defects or one important workflow failure.
- SEVERE: primary navigation or task completion is blocked.
Evidence: action/expected result/observed result, URL or state change, keyboard/focus record, accessible name, viewport. Untested behavior is UNASSESSABLE, not clean.

## Annotation rules

1. Every severity label requires concrete evidence references and a concise rationale.
2. Non-zero labels require positive observations; absence of evidence is not a defect.
3. A clean label requires an explicit list of observable checks completed.
4. Keep technical image quality, semantic relevance, and aesthetic preference separate.
5. Keep responsive layout and interaction behavior separate.
6. Record uncertainty and disagreements; do not silently force consensus.
7. Reviewers must not see model severity before independent human labeling.
8. All captures from one site belong to one data split to prevent leakage.
9. Keep the nine-site pilot cohort paused during reference-set construction and validation.

## Proposed calibration acceptance criteria

Per factor: at least 20 distinct reference sites with adjudicated labels; at least 5 examples in each observed severity class used for automated prediction; at least 2 independent reviewers per item; reviewer unanimity >= 0.80 before adjudication; model exact agreement >= 0.75 and adjacent-severity agreement >= 0.90 on a deterministic 25% site-held-out set with at least 5 held-out sites; false-clean rate <= 0.05 on that held-out set. The held-out partition must contain examples of every severity class represented in the full factor sample. Report per-class precision/recall and confusion matrix. These minimums make metrics provisional, not statistically definitive.

These are proposed gates, not approved production thresholds. The calibration tool reports readiness but never fits thresholds, changes scoring eligibility, or changes factor weights. Human approval and a separately authorized scoring-gate change are required.
