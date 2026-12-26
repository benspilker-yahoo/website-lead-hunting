# Phase 0 — OCR / DOM / NIM Baseline Audit

**Repository:** benspilker-yahoo/website-lead-hunting  
**Branch:** duckai-chatgpt  
**Baseline commit:** f2b5cb88c51ea4ed371d3bc97cccd4339c6ad3cb  
**Audit status:** Source and test inventory captured; runtime regression baseline not yet established.  
**Scope:** Evidence collection only. No scoring, qualification, NIM prompt, or queue behavior changes.

## 1. Pinned baseline

| Component | Baseline |
|---|---|
| Branch head | f2b5cb88c51ea4ed371d3bc97cccd4339c6ad3cb |
| OCR / DOM / NIM adapter | tools/nim_text_evidence_adapter.py, blob 75ef52d0978c0fe3f8e44b0627cb2072a3530cd3 |
| Navigation evidence collector | tools/navigation_quality_evidence.py, blob 1761b2d81ba192145ab0143381679a367c47941b |
| Active scorer | tools/visual_factor_scoring.py, blob d4c6bc3e5d0969ff8ca5786eeb5820f128c71ea9 |
| Active scorer versions | fixed-factors-v26; fixed-factors-v28-duckai |
| Scored factors | hero_imagery, image_quality, design_freshness, readability, layout_mobile, broken_images, interactions |
| NIM evidence mode | Text-only OCR / DOM / CV; screenshot bytes remain local |
| Capture protocol | Twelve named views; three independent assessment replicates remain required |
| Existing scored viewports | Desktop 1440×1000; mobile 390×844 |

## 2. Current evidence coverage

### Responsive breakpoints
- _dom_evidence creates only two DOM contexts: desktop 1440×1000 and mobile 390×844.
- _dom_snapshot records layout viewport, visual viewport, device-pixel ratio, document dimensions, and element geometry.
- Intermediate widths are not currently represented by a reproducible DOM viewport matrix.
- A prior 768px diagnostic was not accepted as a valid tablet result because its emulation and viewport metadata did not establish a true tablet profile.

**Baseline status:** Partial; no intermediate-breakpoint pass/fail matrix.

### Overlap, clipping, and obstruction
- _dom_snapshot records boxes for headings, navigation, links/controls, sections, images, and text blocks.
- The existing interaction audit uses document.elementFromPoint for selected interaction probes and can report obstruction-related inconclusive outcomes.
- There is no complete pairwise overlap/occlusion inventory across visible controls and major content regions, nor a systematic clipping-ancestor and hit-test record for all candidates.

**Baseline status:** Geometry foundation exists; comprehensive overlap and clipping evidence is incomplete.

### Touch targets
- _dom_snapshot records rendered boxes for visible links and buttons, and navigation inventory records menu-item boxes.
- The inventory is capped and does not establish complete coverage of custom clickable elements, all interactive roles, hitbox spacing, nearest-target distance, or target-to-target collisions.
- A small visible icon may sit inside a sufficiently large clickable parent; visual icon size alone is not a target-size measurement.

**Baseline status:** Partial; complete inventory and spacing/collision metrics are absent.

## 3. Existing regression assets

Relevant tests already present on the baseline branch:
- tests/test_navigation_quality_evidence.py — nested-menu structure, flat-menu negative case, packet wiring, OCR cross-check.
- tests/test_nim_text_evidence_packet.py — compact packet preservation and no image payloads.
- tests/test_nine_site_twelve_view_adapter.py — twelve-view contract, viewport emulation profile, capture geometry helpers.
- tests/test_interaction_functional_audit.py — safe interaction probing, touch emulation, hit-testing, verified versus inconclusive outcomes.
- tests/test_visual_factor_scoring.py — active scorer behavior and existing mobile/overlap rules.

These are useful adjacent tests, but none currently establishes the required complete breakpoint matrix, whole-page overlap/hit-test inventory, or exhaustive touch-target spacing/collision contract.

## 4. CI baseline status

The baseline commit has one observed push-triggered workflow run: Website fact extractor tests, run 51898939995, completed successfully. That workflow is not the targeted OCR/DOM collector regression suite and does not establish that the relevant tests passed.

No claim is made here that the full test suite, the five adjacent tests above, or browser-based collector tests passed at this baseline. A targeted baseline run is still required before implementation.

## 5. Phase 0 gate and next actions

**Gate remains open.** Before changing collector code:
1. Run the five adjacent regression tests above against this exact baseline commit and record the result.
2. Add deterministic browser fixtures for:
   - breakpoint profiles with valid emulation metadata and a metadata-mismatch inconclusive case;
   - intentional visual overlap versus pointer-obstructing overlap, plus clipped content;
   - standard links/buttons, icon-in-large-target, custom role/listener controls, overlapping hitboxes, and hidden/disabled controls.
3. Capture positive, negative, and inconclusive fixture outputs in a stable evidence format.
4. Verify active scorer outputs and qualification behavior are unchanged on the baseline fixtures.

After those are recorded, Phase 1 may extend the existing _dom_snapshot / _dom_evidence collector and interaction audit. The first implementation order remains:
1. Named intermediate viewport profiles and metadata validation.
2. Overlap/clipping candidate detection with hit-testing.
3. Complete touch-target inventory, spacing, and collision measurements.

## 6. Non-regression boundaries

- Do not change tools/visual_factor_scoring.py, its pinned versions, point mappings, thresholds, or qualification behavior.
- Do not update the NIM prompt or send screenshots/images to NIM during Phase 0/1.
- Do not treat absent instrumentation as a clean result or a defect.
- Do not count multiple viewport captures as additional assessment replicates.
- Do not add a second browser crawler or duplicate OCR/control inventory.
- Keep all new findings diagnostic-only until a separately approved scoring change.
