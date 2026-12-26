# OCR / DOM / NIM Coverage-Gap Implementation Plan

**Repository:** `benspilker-yahoo/website-lead-hunting`  
**Branch:** `duckai-chatgpt`  
**Status:** Nested-navigation scoring amendment implemented on Yahoo test branch as `fixed-factors-v25-nav5`; the pinned v25 base evaluator remains unchanged. The reusable OCR/DOM/NIM evidence handoff is active; remaining coverage gaps below are still planned.  
**Purpose:** Close the evidence-collection and interpretation gaps in the existing OCR/DOM/NIM assessment without duplicating collectors, introducing new scored factors, or silently changing the active scoring contract.

## 1. Governing rules

1. Preserve the pinned v25 base evaluator and its severity weights. The Yahoo test branch now applies a separately versioned `fixed-factors-v25-nav5` adapter for one independently reviewed five-point `layout_mobile` issue; do not change `fixed-factors-v26` / `fixed-factors-v28-duckai` or qualification thresholds.
2. Keep the existing seven factors only: `hero_imagery`, `image_quality`, `design_freshness`, `readability`, `layout_mobile`, `broken_images`, and `interactions`.
3. Treat each new check as evidence collection or diagnostic interpretation until a separately approved rubric amendment defines its exact point impact, severity, deduplication, and factor ceiling.
4. Missing, failed, blocked, or inconclusive instrumentation is **unassessable**, never a clean result and never a defect by itself.
5. NIM remains text-only. Screenshots stay local for OCR/CV and independent visual review; never attach screenshot bytes or image payloads to NIM requests.
6. Preserve the twelve-view protocol and three independent assessment replicates. A detector must not create additional replicates by splitting one run or counting multiple viewports as independent opinions.
7. Keep raw measurements, normalized evidence, NIM interpretation, independent verification, and scoring contribution as separate records.
8. Deduplicate by the underlying issue/root cause, not by the number of screenshots, DOM nodes, OCR regions, symptoms, or NIM mentions.
9. No new detector may add positive points, create a score floor, award a clean-result bonus, lower a qualification threshold, or automatically promote a previously Medium/Pass lead to High.
10. Existing scoring behavior and current qualification must remain unchanged until a separately reviewed scorer integration passes regression tests.

## 2. Existing architecture to extend

| Existing module / stage | Current responsibility | Extension rule |
|---|---|---|
| `tools/nim_text_evidence_adapter.py` | Twelve-view local OCR/CV, desktop/mobile Playwright DOM snapshots, text-only NIM evidence packet | Extend this collector for missing measurements; do not create a parallel site crawler or screenshot pipeline. |
| `tools/navigation_quality_evidence.py` | Navigation tree, menu depth, disclosure controls, OCR header context, and navigation diagnostics | Extend the existing navigation evidence schema for explicit usability/impact evidence; do not create another navigation detector. |
| Existing screenshot capture / mobile emulation helpers | Consistent desktop/mobile captures and viewport metadata | Reuse the existing capture protocol; add named viewport profiles only through a controlled configuration change. |
| Existing interaction/script audit | Existing interaction evidence and technical control checks | Extend its keyboard/focus checks rather than duplicating control inventory in another module. |
| Existing factor scorer `tools/visual_factor_scoring.py` | Active seven-factor scoring and qualification behavior | Do not modify as part of evidence-coverage work. Scorer changes require a separate approved rubric amendment and regression release. |
| `docs/calibration/WEBSITE_ASSESSMENT_GAP_MATRIX_PROPOSAL.md` | Candidate cue definitions and proposed scoring treatment | Use as the rubric-design reference, not as proof that proposed scoring is active. |

## 3. Cue-by-cue implementation map

### A. Responsive breakpoint coverage

**Coverage:** Partial. Current DOM evidence samples desktop (1440px) and mobile (390px). A tablet diagnostic has previously shown that viewport metadata and browser emulation can disagree; such a capture must not be treated as a valid tablet finding.

- **Existing collector/module:** `nim_text_evidence_adapter.py::_dom_evidence`, `_dom_snapshot`, existing mobile emulation helpers, and the established screenshot capture runner.
- **Additional DOM/OCR measurements required:**
  - Add explicit, reproducible intermediate viewport profiles (at minimum a narrow mobile, wide mobile, and tablet CSS viewport) with recorded CSS layout viewport, visual viewport, device scale factor, touch capability, user agent, and emulation profile.
  - At each profile, record document scroll width, viewport width, horizontal overflow amount, major section bounds, fixed/sticky element bounds, visible control bounds, and computed breakpoint-dependent display/position changes.
  - Record whether navigation changes between desktop and mobile patterns and whether content/control visibility changes unexpectedly.
  - OCR should compare expected major headings/labels and key calls to action across adjacent widths; it should not infer a defect from text reflow alone.
- **What NIM must evaluate:** Whether a reproducible layout discontinuity creates a real usability problem (content hidden, controls unreachable, overlapping regions, forced horizontal scrolling, or unusable navigation). Distinguish expected responsive reflow from failure. Identify the exact viewport and affected region.
- **Independent verification:** Re-run the same viewport with the correct emulation metadata; inspect the rendered screenshot locally; reproduce the defect on a second run and, where feasible, a second page using the same shared component. A viewport with inconsistent layout/capture metadata is inconclusive.
- **Existing factor:** `layout_mobile` only. No new factor. Do not count the same overflow again under overlap/clipping or navigation.
- **Regression tests / evidence:**
  - Positive: a breakpoint hides a primary CTA or creates reproducible horizontal overflow at a supported viewport.
  - Negative: navigation and content reflow cleanly at all tested widths.
  - Inconclusive: viewport metadata mismatch, browser crash, blocked resource, or incomplete capture.
  - Store viewport profile, DOM geometry, screenshot reference (local/evaluator record only), overflow calculation, page URL, and reproduction result.

### B. Element overlap, clipping, and stacking defects

**Coverage:** Partial-to-implemented. Geometry and overflow measurements exist, but not every overlap or clipping relationship is classified reliably.

- **Existing collector/module:** `nim_text_evidence_adapter.py::_dom_snapshot` and its existing element, section, heading, link, and navigation geometry records.
- **Additional DOM/OCR measurements required:**
  - Add pairwise intersection/occlusion candidates for visible interactive elements and major text/content regions, using viewport-clipped rectangles.
  - Record ancestor overflow/clip-path, stacking context/z-index, fixed/sticky positioning, and whether the obscured element remains pointer-reachable.
  - Add hit-testing at representative points (for example `elementFromPoint`) to distinguish visual overlap from actual interaction obstruction.
  - OCR should flag text regions apparently cut off at container boundaries only when DOM clipping/geometry corroborates it.
- **What NIM must evaluate:** Whether the overlap materially obscures content or blocks a control, whether it is persistent at a supported viewport, and whether the affected content remains usable. Ignore intentional overlays, badges, decorative overlaps, and harmless text wrapping.
- **Independent verification:** Reproduce at the same viewport; inspect local screenshot and DOM hit-test output; test whether the obscured control can still be activated. Verify a second page if the cause is a shared header/banner.
- **Existing factor:** `layout_mobile` when responsive/mobile use is impaired. If it is a desktop-only layout issue, do not force it into `layout_mobile`; hold as diagnostic until an approved factor mapping is established.
- **Regression tests / evidence:**
  - Positive: a fixed banner consistently covers a primary CTA and intercepts pointer input.
  - Negative: intentional hero text overlay remains legible and controls remain reachable.
  - Inconclusive: only bounding boxes intersect, but hit-testing and screenshot evidence do not establish obstruction.
  - Store element identifiers, intersection area/ratio, clipping ancestor, hit-test result, viewport, and screenshot reference.

### C. Nested mobile navigation and navigation usability

**Coverage:** Structural detection exists; impact determination and the approved additive scoring path are not fully integrated into the active pipeline.

- **Existing collector/module:** `navigation_quality_evidence.py` consuming `navigation_inventory`, `navigation_inventory_collapsed`, `navigation_inventory_expanded`, `menu_expansion_test`, and header OCR from `nim_text_evidence_adapter.py`.
- **Reusable capture integration now implemented:** the existing twelve-view capture session runs the mobile navigation interaction probe after scored screenshots are saved. The probe uses Playwright touchscreen taps, captures collapsed/expanded/nested states, measures physical touch-target bounds and a 5×5 hit-test grid, and binds screenshots/OCR cross-checks to the capture fingerprint. The reusable runner passes that manifest evidence into the OCR/DOM adapter; the navigation-quality collector adds verified parent paths and touch-expansion status to the text-only NIM packet and final report.
- **Verification boundary:** a nested path is touch-verified only when the same-session probe reports touchscreen-tap activation and a positive expansion transition for a depth-two-or-greater disclosure. Target geometry is retained separately from visual/ancestor clipping and hit-test interception. DOM-only hidden descendants, failed taps, ambiguous controls, and unreconciled screenshots remain inconclusive. Screenshots remain local; NIM receives only OCR/DOM text and structured evidence.

- **Additional DOM/OCR measurements required:**
  - Preserve full parent-child menu path for every item, not just depth counts.
  - Record which ancestor disclosure must be opened to reach each destination, number of required actions, menu visibility/scrolling, menu bounds relative to viewport, and whether labels/destinations are obscured or ambiguous.
  - Record expansion state before and after the reversible disclosure test, restoration success, and any failed/inaccessible disclosure.
  - Compare DOM labels and hierarchy with header OCR to identify visually ambiguous or missing labels.
- **What NIM must evaluate:** A submenu alone is not a defect. Determine whether multiple levels create meaningful extra navigation effort, obscure destinations, cause accidental interaction, or make the menu difficult to understand. State the specific path and user impact. Do not treat depth as proof.
- **Independent verification:** The collector records the exact parent path and same-session touch expansion; OCR reconciliation is retained with the capture fingerprint. Human review should still confirm the extra steps are genuinely unnecessary and not merely a conventional, clearly labeled submenu. Confirm collector restoration status.
- **Existing factor:** `layout_mobile`. The separately versioned `fixed-factors-v25-nav5` adapter adds five points within `layout_mobile` only when same-session (or explicitly reviewed historical) touchscreen expansion, at least two independent capture runs, screenshot/DOM evidence, human-confirmed unnecessary visitor effort, and root-cause deduplication all pass. It does not create a new factor or change the pinned v25 base evaluator. The review must explicitly exclude viewport scaling and already-scored touch-target sizing as the same root cause. The factor cap remains 50; qualification-band promotion is held for review.
- **Regression tests / evidence:**
  - Positive: a mobile destination is buried behind multiple levels and requires materially unnecessary navigation effort.
  - Negative: a clear single-level submenu with obvious disclosure and labels.
  - Inconclusive: hidden DOM depth exists but the menu cannot be opened or the visitor-visible path is unknown.
  - Store stable issue ID, menu path, depth, required action count, item count, viewport, OCR corroboration, expansion/restoration status, impact explanation, and independent reviewer result.

### D. Touch-target sizing, spacing, and collisions

**Coverage:** Partial. Control dimensions are captured and prior assessments have measured undersized targets, but complete target coverage, spacing, and collision analysis are not yet established.

- **Existing collector/module:** `nim_text_evidence_adapter.py::_dom_snapshot` link/control inventory and existing interaction audit.
- **Additional DOM/OCR measurements required:**
  - Measure rendered target width/height for all visible interactive controls, including icon-only controls and custom clickable elements with roles/listeners.
  - Record target-to-target edge spacing, overlapping hitboxes, parent padding, and whether adjacent targets are independently distinguishable.
  - Record CSS transform and device-pixel ratio, while retaining CSS-pixel dimensions as the canonical measurement.
  - Avoid treating decorative icons or non-interactive text as targets.
- **What NIM must evaluate:** Whether a target is difficult to locate or activate on touch, whether adjacent targets are crowded or collide, and whether the problem is isolated or repeated. NIM should interpret usability context, not recalculate measurements from prose.
- **Independent verification:** Validate the element inventory against rendered DOM and screenshot; test actual touch/pointer activation where automation supports it. Confirm custom controls are included and hidden/disabled controls excluded.
- **Existing factor:** `layout_mobile` for mobile touch usability. If the defect is a control that fails to operate rather than a sizing issue, evaluate under `interactions` and deduplicate the same root cause.
- **Regression tests / evidence:**
  - Positive: multiple primary mobile controls have undersized hitboxes or overlapping hit areas that cause misactivation.
  - Negative: small visual icon inside a sufficiently large clickable target.
  - Inconclusive: target is custom-rendered and its true interactive boundary cannot be established.
  - Store selector/role, CSS-pixel box, computed hit area, nearest-target spacing, overlap ratio, viewport, and activation result.

### E. Responsive image loading and rendering

**Coverage:** Partial. The current collector inventories image load status, intrinsic dimensions, rendered bounds, object-fit, loading state, CSS background images, and prominent media. It does not yet fully validate responsive source selection or visual rendering quality.

- **Existing collector/module:** `nim_text_evidence_adapter.py::_dom_snapshot` image inventory, CSS background image inventory, hero/media candidate aggregation, and local CV feature extraction.
- **Additional DOM/OCR measurements required:**
  - Record `src`, `srcset`, `sizes`, `currentSrc`, natural dimensions, rendered dimensions, device-pixel ratio, and selected resource dimensions.
  - Detect prominent images that are stretched, severely undersized for their rendered size, unexpectedly cropped, or blank after load.
  - Record image decode status and resource failure separately from CSS background-image load status.
  - Associate image regions with OCR/DOM page sections so a failed logo/hero/content image is distinguishable from a decorative background.
- **What NIM must evaluate:** Whether a successfully loaded image is materially degraded by responsive selection, stretching, cropping, or missing content; distinguish this from a failed resource. NIM should not infer subject relevance or image aesthetics from numeric metrics alone.
- **Independent verification:** Confirm browser resource status and selected source; inspect the local rendered screenshot; compare intrinsic and rendered aspect ratios; verify failures are repeatable and not transient network errors.
- **Existing factor:** `broken_images` for confirmed failed/missing image resources; `image_quality` for loaded but technically degraded images. `hero_imagery` only when the issue is specifically the hero's suitability/presence under its existing rubric. One root image failure must not be charged to multiple factors.
- **Regression tests / evidence:**
  - Positive: prominent hero selects a tiny source and is visibly pixelated at a supported viewport.
  - Negative: responsive source is correctly selected and remains sharp at device pixel ratio.
  - Inconclusive: transient request failure, decode timeout, or no access to selected resource.
  - Store resource URL fingerprint (avoid sensitive query strings), source-set metadata, natural/rendered dimensions, DPR, decode/load state, aspect ratio, section association, and screenshot reference.

### F. Expanded readability and text-legibility sampling

**Coverage:** Implemented foundation; expanded sampling and calibrated interpretation remain incomplete. The current DOM collector records rendered text blocks, font metrics, contrast estimates, and excluded-text reasons. OCR records text and coordinates locally.

- **Existing collector/module:** `nim_text_evidence_adapter.py::_image_features`, `_dom_snapshot` text blocks, text visibility checks, heading inventory, and local OCR regional crops.
- **Additional DOM/OCR measurements required:**
  - Sample representative text by page region and semantic role (body, navigation, buttons, labels, captions, footer), avoiding duplicate ancestor/descendant text.
  - Record computed font size, line height, line length, weight, foreground/effective background, contrast estimate, clipping, overlap, and rendered glyph geometry.
  - Retain OCR confidence and compare OCR-detected visible text against DOM text to identify text that is visually missing or obscured.
  - Explicitly record sampling coverage and exclusions; do not assume unobserved text is readable.
- **What NIM must evaluate:** Whether text is consistently difficult to read due to small type, low contrast, dense line length, cramped line height, clipping, or visual obstruction. Distinguish a local exception from a site-wide pattern. Treat calculated contrast as an estimate where backgrounds are translucent, images, gradients, or layered.
- **Independent verification:** Recalculate contrast for confirmed solid-color pairs; inspect local screenshot crops; compare OCR output with DOM text; manually verify any claimed clipping or obstruction. Check multiple representative sections and pages.
- **Existing factor:** `readability`. If the same contrast/visibility issue is already the basis for a readability deduction, do not count it again as overlap or design freshness.
- **Regression tests / evidence:**
  - Positive: repeated body text has very low measured contrast and is confirmed visually.
  - Negative: small but intentionally secondary metadata while primary text remains readable.
  - Inconclusive: effective background cannot be resolved or OCR confidence is too low.
  - Store sample count, page/region/role, CSS metrics, contrast method/confidence, OCR confidence, visible glyph bounds, exclusions, and coverage percentage.

### G. Keyboard navigation, focus visibility, and control operation

**Coverage:** Partial. DOM captures accessible names and control attributes; a complete keyboard-only traversal and focus-operation audit is not established.

- **Existing collector/module:** Existing interaction/script audit and the DOM control inventory in `nim_text_evidence_adapter.py`. Extend the interaction audit rather than creating a parallel control inventory.
- **Additional DOM/OCR measurements required:**
  - Run a deterministic keyboard traversal from page start through navigation, primary content, forms, dialogs, and footer.
  - Record focused element identity, order, visible focus indicator (outline, shadow, border, or other computed/rendered change), focus visibility within viewport, and whether focus becomes trapped or lost.
  - Test keyboard activation for links, buttons, disclosure controls, and form controls using appropriate keys; record default browser behavior versus custom behavior.
  - Capture accessible name, role, disabled state, tabIndex, and semantic element type for each tested control.
- **What NIM must evaluate:** Whether a keyboard user can reach, identify, and operate essential controls; whether focus order is illogical; whether focus is invisible; and whether a keyboard trap or dead-end exists. NIM must distinguish native browser behavior from a real defect.
- **Independent verification:** Replay the recorded key sequence in a fresh page context; inspect focused element and screenshot; confirm failure is reproducible and not caused by automation timing or a modal/test harness.
- **Existing factor:** `interactions` for controls that cannot be reached/operated; `layout_mobile` is not appropriate merely because the issue occurs on a small screen. Use one factor per root cause; accessibility severity and exact point impact require rubric approval.
- **Regression tests / evidence:**
  - Positive: keyboard focus skips a primary control or becomes trapped in a navigation menu with no exit.
  - Negative: focus order is logical and all primary controls operate with keyboard.
  - Inconclusive: browser automation cannot reliably observe focus or a third-party widget blocks the test.
  - Store key sequence, focused element IDs/roles, focus order, computed focus style, activation outcome, viewport, and replay result.

### H. Technical image-quality assessment

**Coverage:** Partial. Current local CV computes brightness, brightness variation, sharpness proxy, edge density, saturation, low-detail share, dominant colors, and horizontal bands. These are descriptive proxies, not a calibrated semantic image-quality classifier.

- **Existing collector/module:** `nim_text_evidence_adapter.py::_image_features`, image inventory, and local screenshot/media-region extraction.
- **Additional DOM/OCR measurements required:**
  - Compute technical image metrics on the actual image resource when accessible, not only on a full-page screenshot containing text and UI.
  - Record native and rendered dimensions, compression/format, aspect ratio, crop, and whether the media is a logo, hero, product/work sample, or decorative background.
  - Isolate image regions locally before measuring blur, pixelation, exposure, and compression artifacts. Keep image bytes local.
  - Add no semantic or aesthetic conclusion from color/edge metrics alone.
- **What NIM must evaluate:** Interpret the structured metrics and context to identify candidate defects such as obvious blur, pixelation, poor exposure, or severe crop. Mark semantic suitability, authenticity, relevance, and composition as unassessable unless a separately authorized visual evaluator actually reviews the image.
- **Independent verification:** Human or approved visual-evaluator review of the exact local image crop; verify the metric on the source asset and rendered capture; check that text overlays or scaling did not create a false blur signal.
- **Existing factor:** `image_quality`; use `hero_imagery` only for a hero-specific suitability issue. Do not count the same defect as both poor image quality and dated design freshness.
- **Regression tests / evidence:**
  - Positive: a prominent image is visibly pixelated or severely blurred at normal display size and the source metrics corroborate it.
  - Negative: a sharp source image appears low-detail only because it is a naturally simple scene.
  - Inconclusive: source asset unavailable, crop cannot be isolated, or metrics conflict with visual review.
  - Store source/render dimensions, image role, crop bounds, metric values, measurement scale, source access status, evaluator decision, and rationale.

### I. Design-freshness cues and dated visual patterns

**Coverage:** Partial. The collector records typography, color, borders, shadows, gradients, image-control signals, uppercase labels, full-width navigation rows, page sections, and copyright text. These are cues, not proof of dated design.

- **Existing collector/module:** `nim_text_evidence_adapter.py::_dom_snapshot`, `_image_features`, footer/copyright extraction, and existing screenshot evidence. Navigation style signals are already emitted through `navigation_quality_evidence.py`.
- **Additional DOM/OCR measurements required:**
  - Normalize style signals across page regions and pages: typography consistency, spacing scale, color palette consistency, button treatment, border/shadow usage, image treatment, navigation presentation, and component repetition.
  - Record prevalence and distribution, not just raw counts; a single gradient or uppercase label is not evidence of dated design.
  - Preserve screenshots/crops for independent visual review; OCR can identify labels and text hierarchy but cannot judge overall visual age.
  - Keep copyright age as a separate corroborating metadata cue, not a stand-alone design verdict or duplicate bonus.
- **What NIM must evaluate:** Whether multiple independent visual dimensions form a pervasive, internally inconsistent, or clearly dated presentation; identify specific page regions and patterns. It must not equate a single stylistic choice, brand aesthetic, or copyright date with poor design freshness.
- **Independent verification:** Human visual review across representative pages and viewport sizes; compare multiple independent dimensions and confirm that signals are pervasive. Review copyright evidence separately and ensure no double-counting with existing scorer adjustments.
- **Existing factor:** `design_freshness`. No new factor. A single underlying style issue cannot be counted again under readability, image quality, or layout unless a separate user impact is independently demonstrated.
- **Regression tests / evidence:**
  - Positive: several independent, pervasive style dimensions consistently support a dated/incoherent visual system.
  - Negative: a deliberate minimalist or retro brand system is consistent and professionally executed.
  - Inconclusive: only one weak cue is present or visual coverage is too narrow.
  - Store style-signal prevalence, sampled pages/regions, screenshot references, OCR context, copyright metadata separately, and human-review rationale.

## 4. Shared evidence contract

Every cue should produce a structured record with these common fields before NIM sees it:

| Field | Requirement |
|---|---|
| `cue_id` | Stable identifier for the type of measurement, not the individual defect. |
| `issue_id` | Stable deduplication key for one underlying issue across pages, views, and replicates. |
| `status` | One of `observed`, `not_observed`, `unassessable`, `inconclusive`, or `confirmed`. Do not collapse these states. |
| `source_module` | Existing collector/module and version. |
| `page_url` / `viewport_profile` | Exact page and reproducible viewport/emulation metadata. |
| `raw_measurements` | Machine measurements with units and coordinate system. |
| `evidence_refs` | DOM node/selector or stable node descriptor, OCR region, local screenshot/crop reference, and resource metadata as applicable. |
| `impact_statement` | Specific visitor-facing consequence; empty until evidence supports one. |
| `confidence_and_limits` | Instrumentation confidence, known limitations, and missing evidence. |
| `independent_verification` | `pending`, `confirmed`, `rejected`, or `inconclusive`, plus reviewer/test evidence. |
| `factor_candidate` | One existing factor or null; this is a mapping proposal, not a score. |
| `scoring_eligibility` | Default `diagnostic_only`; becomes eligible only after explicit rubric approval and scorer implementation. |

NIM output must preserve the cue and issue IDs, cite the evidence references it relied on, identify contradictory evidence, and return a status rather than inventing missing measurements. NIM may interpret evidence but must not fabricate DOM values, OCR confidence, screenshots, viewport metadata, independent verification, or score points.

## 5. Deduplication and factor ownership

| Underlying problem | Primary factor owner | Do not separately charge |
|---|---|---|
| Breakpoint-specific content/control layout failure | `layout_mobile` | Same overflow/overlap symptom as separate deductions |
| Element obstruction that blocks a mobile control | `layout_mobile` when mobile layout is the cause | Same blocked activation again under `interactions` unless a distinct control defect remains |
| Nested navigation requiring unnecessary mobile steps | `layout_mobile` | Menu depth, extra actions, and hidden destination as multiple deductions |
| Undersized/colliding mobile hit area | `layout_mobile` | Same misactivation as a second layout deduction |
| Failed image request/resource | `broken_images` | Same missing image as `image_quality` or `hero_imagery` |
| Loaded but technically degraded image | `image_quality` | Same blur/pixelation under `design_freshness` |
| Text illegibility | `readability` | Same low contrast or clipping repeated as a separate design-freshness issue |
| Keyboard-only operation failure | `interactions` | Same failure under layout unless a distinct layout issue exists |
| Pervasive dated/inconsistent visual system | `design_freshness` | Individual style signals counted as independent defects |
| Unsuitable or missing hero presentation | `hero_imagery` | Same image defect again under image quality/broken images |

Where ownership is ambiguous, retain the issue as diagnostic-only and request rubric review. Never choose multiple factors merely to maximize the deduction.

## 6. Implementation sequence and gates

### Phase 0 — Baseline and schema audit
- Record current branch SHA, active scorer versions, collector versions, NIM prompt/schema, capture protocol, and current regression results.
- Export representative positive, negative, and inconclusive fixtures from existing runs, including Creative Stone run #89 as a baseline reference.
- Confirm the current active scorer and qualification output remain unchanged.
- **Gate:** no code changes until the baseline and fixtures are reproducible.

### Phase 1 — Extend existing collectors
Recommended order:
1. Multi-breakpoint viewport profiles and metadata validation.
2. Overlap/clipping hit-testing using existing DOM geometry.
3. Complete touch-target inventory and spacing/collision measurements.
4. Responsive image source/decode/render measurements.
5. Readability sampling coverage and OCR/DOM reconciliation.
6. Keyboard traversal in the existing interaction audit.
7. Source-image-region technical CV metrics (local only).
8. Normalized multi-page design-freshness signal aggregation.
9. Navigation impact evidence and issue-level stable IDs.

- Extend existing modules only; avoid a second browser crawler, screenshot pipeline, OCR implementation, or duplicate control/image inventory.
- **Gate:** deterministic evidence fixtures pass before any NIM prompt change.

### Phase 2 — NIM interpretation contract
- Update the text-only NIM packet to include the new structured measurements and evidence references.
- Require NIM to return per-cue status, issue ID, evidence cited, visitor impact, uncertainty, contradictory evidence, and candidate existing factor.
- Require explicit refusal to score when evidence is absent, conflicting, or not independently verified where required.
- Keep screenshot and image payloads out of NIM.
- **Gate:** schema validation rejects invented IDs, unsupported measurements, missing evidence references, and invalid statuses.

### Phase 3 — Independent verification
- Add deterministic browser replays for viewport, hit-test, keyboard, and image-resource findings.
- Require human/approved visual review for design freshness and semantic image-quality claims that DOM/CV cannot establish.
- Separate collector confirmation from reviewer confirmation.
- **Gate:** every scoring-eligible issue has reproducible evidence and the required independent verification; otherwise it remains diagnostic-only.

### Phase 4 — Scoring review (separate authorization)
- Map confirmed findings to the existing seven factors using the formal gap matrix proposal.
- Reconcile exact point impacts, severity mappings, factor ceilings, and deduplication with the pinned baseline.
- Preserve existing scoring behavior, qualification safeguards, and three-replicate requirements.
- Run regression tests for known High, Medium, and Pass examples. Specifically prove that adding detectors cannot silently promote a previous Medium/Pass to High.
- Do not integrate `fixed-factors-v25-nav5` or any other scoring amendment without explicit approval and a separate scorer release.
- **Gate:** user approval, reviewer sign-off, passing CI, and a controlled comparison report are all required before activation.

### Phase 5 — Controlled site reassessment
- Run three independent replicates using the same approved viewport and evidence protocol.
- Compare old versus new evidence without changing the active score first.
- Report newly detected issues, rejected false positives, unassessable cues, factor ownership, and score deltas as a shadow evaluation.
- Keep the existing qualification state authoritative until the separately approved scorer release is active.
- **Gate:** no automatic queue promotion or production qualification changes from shadow results.

## 7. Required regression suite

Each cue must have, at minimum:
- **Positive fixture:** the defect is real, reproducible, and supported by the required evidence.
- **Negative fixture:** a visually or structurally similar benign case does not trigger the defect.
- **Inconclusive fixture:** missing instrumentation, failed capture, ambiguous evidence, or transient failure remains unassessable/inconclusive.
- **Deduplication fixture:** repeated observations across views/pages/replicates for one root cause create one issue.
- **Factor-ownership fixture:** the issue maps to no more than one primary factor unless independent impacts are documented.
- **No-score-change fixture:** diagnostic-only evidence does not alter the active score or verdict.
- **Qualification-safety fixture:** a prior Medium/Pass is not silently promoted to High by added detector coverage.
- **NIM-grounding fixture:** every NIM conclusion cites supplied evidence IDs and does not invent missing values.
- **Privacy fixture:** NIM request payload contains text/structured evidence only and no screenshot/image bytes or image URLs intended as image payloads.

## 8. Acceptance criteria

The coverage expansion is ready for shadow evaluation only when:
1. All nine cue families have an explicit status and evidence-coverage metric.
2. Each cue uses the existing collector or a clearly justified extension of it.
3. DOM/OCR/CV records are deterministic and versioned.
4. NIM remains text-only and evidence-grounded.
5. Independent verification is recorded separately from NIM interpretation.
6. Missing/inconclusive evidence never becomes a zero-point clean finding or a deduction.
7. Root-cause deduplication and single-factor ownership pass regression tests.
8. The active scorer, score thresholds, qualification state, and queue behavior are unchanged.
9. Three independent replicates remain mandatory for qualification.
10. CI passes positive, negative, inconclusive, deduplication, no-score-change, and qualification-safety fixtures.

## 9. Explicit non-goals

- No new scoring factors.
- No automatic activation of the formal gap matrix proposal.
- No new score floors, bonuses, thresholds, or positive points.
- No image payloads sent to NIM.
- No assumption that a DOM/style signal proves poor UX or dated design.
- No tablet result accepted unless browser emulation and viewport metadata are valid.
- No change to existing production qualification or lead queues.
- No Creative Stone score change based solely on this plan.

## 10. Source files reviewed

- `tools/nim_text_evidence_adapter.py` — current OCR/CV and desktop/mobile DOM evidence collection.
- `tools/navigation_quality_evidence.py` — current navigation structure and diagnostic evidence.
- `tools/visual_factor_scoring.py` — active scorer version labels and seven-factor contract.
- `docs/calibration/WEBSITE_ASSESSMENT_GAP_MATRIX_PROPOSAL.md` — candidate cue and proposed scoring reference.

This document is a work plan. It does not claim that the proposed measurements, NIM interpretations, independent checks, or scoring changes have already been implemented.
