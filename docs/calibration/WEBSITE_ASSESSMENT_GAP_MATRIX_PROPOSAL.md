# Website Assessment Gap Matrix — Formal Rubric Proposal

**Baseline reference:** `fixed-factors-v25`  
**Proposed amendment:** `fixed-factors-v25-nav5`  
**Status:** Proposal only; this document does not activate scoring behavior.  
**Repository scope:** Yahoo lead-hunting test repository, `duckai-chatgpt` branch.

## Governing constraints

- Preserve the seven existing scored factors, severity mappings, point weights, existing v25 adjustments, and verdict thresholds.
- Add no new scored factor and no positive points for a clean result or detector availability.
- A missing, failed, or inconclusive check is not a defect and is not a clean result; mark it unassessable.
- Keep the three independent replicates required. Incomplete/inconclusive assessments cannot qualify High.
- Deduplicate by underlying cause, not by number of symptoms, screenshots, or measurements.
- Respect each factor's existing ceiling and the overall 100-point ceiling.
- New detection coverage must not silently promote a previously Medium or Pass lead to High. Preserve prior qualification state and flag any threshold crossing for review; retain the new numeric score separately.
- Existing v25 score adjustments remain unchanged. No new floors, bonuses, score boosts, or threshold changes are authorized.

## Existing factor weights and ceilings

| Factor | None | Minor | Moderate | Severe | Factor ceiling |
|---|---:|---:|---:|---:|---:|
| `hero_imagery` | 0 | 5 | 25 | 50 | 50 |
| `image_quality` | 0 | 5 | 25 | 50 | 50 |
| `design_freshness` | 0 | 5 | 50 | 60 | 60 |
| `readability` | 0 | 5 | 25 | 50 | 50 |
| `layout_mobile` | 0 | 5 | 25 | 50 | 50 |
| `broken_images` | 0 | 5 | 25 | 50 | 50 |
| `interactions` | 0 | 1 | 5 | 10 | 10 |

These are the existing factor point mappings and ceilings; they are not proposed new weights.

## Candidate improvement matrix

### A. Responsive breakpoint coverage
- **Existing factor:** `layout_mobile`.
- **Exact point impact:** Existing severity mapping: 0 / 5 / 25 / 50.
- **Trigger evidence:** Valid mobile viewport captures; recorded viewport and device scale; DOM geometry and horizontal-overflow measurements; representative pages and relevant breakpoint transitions; screenshot references to affected content.
- **Severity:** None = no material defect; Minor = isolated spacing/sizing/wrapping issue; Moderate = recurring breakpoint defects impair navigation or reading; Severe = primary content or tasks become inaccessible.
- **Duplicate rules:** One root overflow/breakpoint failure is one defect. Do not separately count the same failure as overflow, clipping, and responsive-layout failure. Distinct causes may count independently.
- **Factor cap:** 50.
- **Positive test:** Reproducible mobile breakpoint clips important content; apply severity supported by impact.
- **Negative test:** Tested layouts fit and remain usable; 0 points.
- **Inconclusive test:** Capture fails, viewport metadata is invalid, or breakpoint is untested; unassessable, 0 points.

### B. Overlap, clipping, and content overflow
- **Existing factor:** `layout_mobile`.
- **Exact point impact:** Existing severity mapping: 0 / 5 / 25 / 50.
- **Trigger evidence:** Screenshot of affected region; DOM bounding boxes; viewport dimensions; measured overlap/overflow; identified elements and concrete user impact.
- **Severity:** None = no material overlap/clipping; Minor = isolated non-critical issue; Moderate = repeated issue affecting prominent content/controls; Severe = primary navigation, content, or task completion blocked.
- **Duplicate rules:** One root cause is one defect even when it creates several symptoms. A clipped control and resulting unusable target are not separate when caused by the same geometry failure.
- **Factor cap:** 50.
- **Positive test:** Fixed-width region visibly clips important mobile content and prevents access.
- **Negative test:** Decorative overflow has no impact on content or usability.
- **Inconclusive test:** Incomplete geometry or screenshot evidence; unassessable.

### C. Nested mobile navigation
- **Existing factor:** `layout_mobile`.
- **Exact point impact:** Additional 5 points for one confirmed qualifying issue, additive to independently evidenced mobile defects and subject to the 50-point factor ceiling. This is not a new severity weight.
- **Trigger evidence:** Sufficiently complete mobile navigation tree; at least two nested levels below the top-level menu; visible labels and parent/child relationships; expanded/collapsed state evidence; concrete evidence that the hierarchy causes meaningful extra effort, obscures destinations, creates confusing density, or makes return/dismissal difficult.
- **Severity:** None = no qualifying defect; Minor = one clear, easy submenu (0 additional points); Moderate = multiple levels materially increase visitor effort or obscure destinations (additional 5); Severe = primary destinations/tasks substantially inaccessible, assessed under existing `layout_mobile` severity without duplicating the same root issue.
- **Duplicate rules:** A submenu alone and menu depth alone never qualify. Do not count the same navigation complexity again as design freshness. May coexist with independently evidenced small targets or unrelated overflow. Merge repeated observations of the same hierarchy defect.
- **Factor cap:** 50 total `layout_mobile` points, including this additive issue.
- **Positive test:** A three-level menu repeatedly requires drill-down and makes important destinations difficult to discover; add exactly 5 points once.
- **Negative test:** One clearly labeled submenu expands and dismisses easily; add 0.
- **Inconclusive test:** Disclosure cannot be opened, tree is incomplete, or labels/relationships cannot be verified; add 0 and mark unassessable.

### D. Tap-target sizing and collisions
- **Existing factor:** `layout_mobile`.
- **Exact point impact:** Existing severity mapping: 0 / 5 / 25 / 50.
- **Trigger evidence:** Rendered target dimensions and coordinates; neighboring target geometry; mobile viewport; evidence of crowding/overlap or difficulty selecting the intended control; actual interaction evidence when claiming selection failure.
- **Severity:** None = targets usable; Minor = isolated low-impact undersized/crowded target; Moderate = repeated targets materially impair use; Severe = important controls cannot reliably be selected.
- **Duplicate rules:** Same target measured repeatedly is one issue. Do not separately count small dimensions and the resulting selection difficulty when they share a cause. Separate functional failures belong under `interactions` only with independent evidence.
- **Factor cap:** 50.
- **Positive test:** Repeated important targets are undersized and difficult to select.
- **Negative test:** Small icon has a sufficiently large interactive hitbox.
- **Inconclusive test:** Geometry unavailable or target cannot be distinguished; unassessable.

### E. Responsive image loading and rendering
- **Existing factors:** `broken_images` for confirmed failed resources; `image_quality` for loaded but technically degraded rendering.
- **Exact point impact:** Existing mapping for each applicable factor: 0 / 5 / 25 / 50.
- **Trigger evidence:** Image URL and request result; DOM source and responsive source selection; natural/rendered dimensions; visibility and page location; screenshot confirmation; original asset comparison for suspected distortion/upscaling.
- **Severity:** None = clean rendering; Minor = isolated low-impact defect; Moderate = repeated defects or one prominent failure; Severe = primary imagery or substantial page area broken/materially degraded.
- **Duplicate rules:** Failed resource is `broken_images`; loaded but pixelated/distorted/upscaled asset is `image_quality`. Do not score one failure in both. Retry transient failures before confirming.
- **Factor cap:** 50 per factor.
- **Positive test:** Prominent responsive source points to nonexistent asset and visibly fails; score `broken_images`.
- **Negative test:** Valid alternate source loads and renders cleanly.
- **Inconclusive test:** Network interruption, blocked third-party request, or incomplete provenance; unassessable.

### F. Expanded readability sampling
- **Existing factor:** `readability`.
- **Exact point impact:** Existing severity mapping: 0 / 5 / 25 / 50.
- **Trigger evidence:** Samples from multiple meaningful regions; computed font size, line height, contrast, and line length where available; viewport and screenshot references; affected text and its importance; legibility/comprehension impact.
- **Severity:** None = primary content legible; Minor = isolated low-impact issue; Moderate = material issue in prominent content or at least two distinct prominent sections; Severe = primary content substantially unreadable/inaccessible.
- **Duplicate rules:** Repeated measurements of one text block do not establish recurrence. Do not separately count contrast and font size in the same region without distinct impacts. Do not automatically transfer readability defects to design freshness.
- **Factor cap:** 50.
- **Positive test:** Small low-contrast text repeatedly affects prominent service information across two distinct sections.
- **Negative test:** Small footer note is readable and primary content is clear.
- **Inconclusive test:** OCR unreliable or contrast measurements unavailable; unassessable.

### G. Keyboard accessibility and control operation
- **Existing factor:** `interactions`.
- **Exact point impact:** Existing technical severity mapping: 0 / 1 / 5 / 10.
- **Trigger evidence:** Explicit keyboard sequence; expected/observed behavior; focus order and visible-focus evidence; accessible name/role where relevant; actual action/state/navigation result; tested viewport and control identity.
- **Severity:** None = tested primary controls work; Minor = isolated non-critical defect; Moderate = repeated defects or important workflow failure; Severe = primary navigation/task completion blocked.
- **Duplicate rules:** Missing name, failed keyboard activation, and resulting failure on one control are not three issues when sharing a root cause. Keep purely visual layout issues under `layout_mobile`.
- **Factor cap:** 10.
- **Positive test:** Primary navigation control cannot be reached or activated by keyboard.
- **Negative test:** Control has visible focus and completes expected action.
- **Inconclusive test:** Control inventoried but not activated, or timeout; unassessable.

### H. Technical image-quality measurement
- **Existing factor:** `image_quality`.
- **Exact point impact:** Existing mapping: 0 / 5 / 25 / 50, only after human-validated evidence supports severity.
- **Trigger evidence:** Original asset and rendered capture; original/display dimensions; stable source/hash; evidence of blur, pixelation, compression, distortion, or improper upscaling; human visual confirmation.
- **Severity:** None = clean; Minor = isolated low-impact degradation; Moderate = repeated/prominent degradation; Severe = major imagery substantially degraded.
- **Duplicate rules:** One asset defect is one issue. Aesthetic preference and semantic relevance are not technical quality. Sharpness/edge/brightness/saturation metrics remain screening signals until validated.
- **Factor cap:** 50.
- **Positive test:** Low-resolution asset is visibly pixelated after substantial upscaling.
- **Negative test:** Intentional soft-focus image is technically intact.
- **Inconclusive test:** Automated metric flags an image without human confirmation; no deduction.

### I. CSS and visual design-freshness cues
- **Existing factor:** `design_freshness`.
- **Exact point impact:** Existing mapping: 0 / 5 / 50 / 60.
- **Trigger evidence:** Desktop and mobile screenshots; at least two independent visual dimensions for non-zero labels; examples involving hierarchy, typography, component consistency, layout conventions, color consistency, or presentation; explanation of impact on clarity, trust, or usability.
- **Severity:** None = coherent intentional presentation; Minor = localized inconsistency/limited dated convention; Moderate = multiple independent persistent patterns weaken clarity/trust; Severe = pervasive incoherence/obsolete presentation materially impairs use.
- **Duplicate rules:** A CSS property/font choice alone is not a defect. Do not count one pattern repeatedly across screenshots. Do not infer age from copyright date, site age, framework, or stack. Nested-navigation usability remains under `layout_mobile` unless separate visual evidence supports this factor.
- **Factor cap:** 60.
- **Positive test:** Multiple independent visual dimensions show persistent dated presentation that materially weakens clarity.
- **Negative test:** Distinctive typography or palette is coherent and intentional.
- **Inconclusive test:** CSS properties or isolated screenshots lack rendered context; no non-zero severity.

## Cross-factor evidence and scoring contract

Each detector emits one state: **confirmed defect**, **confirmed clear**, **unassessable**, or **not applicable**. Timeouts, missing captures, blocked resources, and incomplete DOM inventories cannot be interpreted as defects or as clean results.

Each defect record should include a stable issue ID, page, viewport, evidence references, root cause, factor, and point contribution. Merge repeated observations of one root cause.

Existing verdict thresholds remain High 75–100, Medium 50–74, Pass below 50. New detectors add only approved defect contributions; no new positive contribution, floor, bonus, or automatic promotion. Preserve prior qualification state for an existing Medium/Pass lead if a newly added detector alone crosses a threshold; flag for review and record numeric score separately from qualification state. Three replicates remain mandatory.

## Required regression suite

1. Positive case: confirmed defect produces exact approved points.
2. Negative case: completed check with no defect adds zero.
3. Inconclusive case: missing/unreliable evidence adds zero and is not treated as clean.
4. Duplicate case: repeated evidence of one root cause does not repeat deductions.
5. Independent-defect case: distinct defects can contribute, subject to cap.
6. Factor-cap case: issue additions cannot exceed existing factor ceiling.
7. No-positive-scoring case: passing a detector cannot increase score.
8. Qualification regression: existing Medium/Pass is not automatically promoted solely by detector introduction.
9. Replicate consistency: all three replicates use identical definitions.
10. Version integrity: output records exact scoring version; amended behavior is never labeled unmodified v25.

## Implementation order and readiness

| Priority | Candidate | Readiness |
|---|---|---|
| 1 | Nested mobile navigation | Proposed +5 rule; scorer integration and tests required |
| 2 | Responsive breakpoint coverage | Existing factor; evidence/severity tests required |
| 3 | Overlap and clipping | Existing factor; root-cause deduplication required |
| 4 | Tap-target sizing/collisions | Existing factor; geometry/interaction separation required |
| 5 | Expanded readability | Existing factor; multi-region validation required |
| 6 | Keyboard accessibility/operation | Existing factor; actual behavior tests required |
| 7 | Responsive image loading | Existing factors; failure/rendering separation required |
| 8 | Technical image quality | Human-labeled calibration required |
| 9 | CSS/design freshness | Human-labeled calibration and multi-dimension evidence required |

## Acceptance decision

This document is a proposal, not authorization to activate every detector. Each candidate requires a defined evidence contract, deterministic scoring, deduplication and cap tests, positive/negative/inconclusive tests, qualification protection, and a distinct version identifier. The pinned v25 baseline remains the reference until an explicitly versioned amendment is implemented, tested, and approved.
