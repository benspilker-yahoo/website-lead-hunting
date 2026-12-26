# Phase 1 — Responsive, Overlap, and Touch-Target Diagnostics

**Repository:** `benspilker-yahoo/website-lead-hunting`  
**Branch:** `duckai-chatgpt`  
**Phase 1 test commit:** `1073fd19dd6611acd065fbc8259a31abd830efa9`  
**Collector commit:** `1e772ef48878b4deb57ec909b5d65ab9d035f9a5`  
**Status:** Implemented in the existing DOM collector; diagnostic-only; synthetic browser contracts pass.  
**Scope:** Phase 1 collection only. No NIM prompt, active scorer, factor weights, verdict bands, qualification, or lead score changes.

## 1. Implementation sequence

The production `website-ocr-assessment.yml` capture path now performs the three requested evidence stages through `tools/phase1_capture_diagnostics.py`. Baseline desktop/mobile measurements run on the exact Playwright pages and contexts used to produce the scored screenshots. The additional 360px, 430px, and 768px profiles run in the same Chromium browser process and capture run, using dedicated viewport contexts because their viewport dimensions differ. The earlier `_dom_evidence` measurements are not the authoritative Phase 1 artifact.

1. **Breakpoint measurements:** retain the existing desktop/mobile baseline profiles and add `mobile_narrow_360` (360×800), `mobile_wide_430` (430×932), and `tablet_touch_768` (768×1024). Record the CSS layout viewport, visual viewport, viewport-meta presence/content, screen/device scale, user agent, touch capability, document dimensions, horizontal overflow, visible layout landmarks, and responsive navigation/action signals.
2. **Overlap and clipping:** reuse the same DOM profile to measure visible interactive target geometry, pairwise target intersections, center and corner hit tests, blocked targets, clipping ancestors, and relevant overflow/position/z-index context. Geometric intersection is not automatically called obstruction; hit-testing distinguishes an actual blocked target from harmless overlap.
3. **Touch-target measurements:** inventory native interactive elements, common interactive ARIA roles, tabindex controls, inline click handlers, associated labels, and visible pointer-cursor custom controls. Record rendered hitbox width/height, 44×44 diagnostic-size status, hit-test reachability, nearest-target edge gap, target collisions, close spacing, and hidden/disabled candidate counts.

### Viewport validity

- Mobile/tablet profiles require a viewport meta element in the document head.
- CSS layout `documentElement.clientWidth` and `visualViewport.width` are used to validate the requested CSS width. `window.innerWidth` is recorded separately because overflowing mobile content can expand it beyond the actual CSS layout viewport.
- A missing or mismatched viewport profile is marked unassessable; it is not treated as a pass or a defect.
- Height and physical-screen measurements remain recorded context, not substitutes for CSS-width validation.

## 2. Evidence output and scoring boundary

Raw measurements are emitted to `capture/phase1-layout-diagnostics.json` and `capture/capture-manifest.json`, each bound to a SHA-256 capture fingerprint derived from the captured screenshot inventory. The report also carries a summary and three replicate-scoped wrappers under `phase1-layout-diagnostics/replicate-1.json` through `replicate-3.json`. Each wrapper repeats the same capture fingerprint because the three independent NIM assessment replicates review the same captured site session; the wrappers preserve per-replicate traceability without pretending each model response is a separate browser capture. Each profile carries its emulation metadata, measurement status, and independent-verification state.

Every finding is explicitly:
- `diagnostic_only: true`
- `scoring_eligibility: "diagnostic_only"`
- `independent_verification: "pending"` until separately reproduced/reviewed.

The new field is deliberately omitted from `compact_evidence_packet()`, including removal from nested capture metadata. The runner removes legacy diagnostic fields from the audit object before calling the pinned scorer. A regression test asserts provider-prompt exclusion and a separate aggregation test asserts that diagnostic fields are not forwarded into the factor aggregate. The NIM prompt and image/screenshot transport are unchanged.

The 44×44 size marker and under-8px spacing marker are measurement thresholds only. They do not create deductions or change the existing `layout_mobile` score. No NIM interpretation, score mapping, factor cap, or qualification behavior was added.

## 3. Known coverage limits

Touch-target inventory is broad but not claimed to be universally exhaustive. It includes semantic controls, common ARIA roles, tabindex, inline handlers, associated labels, and visible pointer-cursor elements. A listener-only custom element with no semantic attribute, tabindex, inline handler, or pointer cursor cannot be reliably enumerated by this pass. The output therefore labels inventory coverage `partial_known_limitations` and carries an explicit limitation note rather than silently declaring completeness.

Overlap and clipping candidate samples are bounded for payload size; total counts are retained. Independent visual reproduction remains pending. These measurements should not be treated as confirmed defects until independently verified.

## 4. Regression evidence

Focused Phase 1 workflow: https://github.com/benspilker-yahoo/website-lead-hunting/actions/runs/51900711852

Latest capture-integration regression after full-document inventory and offscreen hit-test corrections: https://github.com/benspilker-yahoo/website-lead-hunting/actions/runs/51902590168 (both jobs green).

- Focused Phase 1 workflow completed successfully (both jobs green).

- Current-branch capture-integration regression suite: **65 passed** (including the new capture fingerprint, per-replicate artifact, prompt-isolation, and aggregation-isolation tests).
- Deterministic Playwright browser fixtures: **21 passed** (9 Phase 0 contracts + 12 Phase 1 contracts).
- Latest integrated Phase 1 workflow: https://github.com/benspilker-yahoo/website-lead-hunting/actions/runs/51902229182 — both jobs succeeded.
- The pinned historical baseline remains **58 passed, 1 failed** because the old pinned test contains the previously documented stale `Do not add points` assertion. The historical commit was not rewritten; the current-branch assertion now checks the proposed-only guardrails. This expected historical mismatch is isolated from the focused Phase 1 workflow, which is green.
- Python compilation of the pinned collector/scorer step passed.
- The synthetic tests cover positive, negative, and inconclusive cases for breakpoint validity/overflow, the 360px and 430px mobile profiles, the 768px tablet-touch profile, pointer-obstructing versus harmless overlap, target sizing, hitbox geometry, spacing/collisions, custom-control inventory limits, and exclusion from the NIM prompt projection.

These are fixture results, not a new live-site assessment. Existing lead scores and qualification remain unchanged.

## 5. Non-regression checks

- Active branch scorer blob remains `d4c6bc3e5d0969ff8ca5786eeb5820f128c71ea9`, matching the Phase 0 pinned baseline. The live OCR workflow separately checks out `fixed-factors-v25` evaluator commit `cfffb542507a760ae525ee70949b50b8bdbd96c9` (pinned scorer blob `e4e5b8baaaccd105e5c418bdad1c4f3201f08033`), the same evaluator commit recorded for the original Creative Stone 70/100 baseline.
- No files under the active scorer, NIM prompt, factor calibration, queue, or lead qualification logic were changed by this integration. The pinned v25 contract remains seven factors (`hero_imagery`, `image_quality`, `design_freshness`, `readability`, `layout_mobile`, `broken_images`, `interactions`); general severity points remain 0/5/25/50, design-freshness points 0/5/50/60, and interaction technical points 0/1/5/10. Existing per-factor severity maxima, score cap of 100, existing transport/navigation floors and bonuses, and verdict thresholds (Pass below 50, Medium 50–74, High 75–100) remain unchanged.
- Three independent assessment replicates remain unchanged. Multiple viewport profiles are evidence within one replicate, not extra replicates.
- No screenshots or image bytes are sent to NIM.

## 6. Production capture-session integration

- `capture_viewport` collects the 1440×1000 desktop and 390×844 mobile measurements on the same Playwright pages/contexts used for the scored screenshot captures.
- The 360×800 mobile, 430×932 mobile, and 768×1024 tablet-touch profiles are collected by additional contexts inside the same Chromium browser process and overall capture run. Their results are tied to the same screenshot-set fingerprint.
- The capture fingerprint is SHA-256 over the ordered screenshot filename/hash inventory. It is written to the capture manifest, Phase 1 artifact, report, and every replicate-scoped diagnostic wrapper.
- One diagnostic-only wrapper is written for every primary or conditional NIM replicate. The three primary wrappers carry replicate IDs 1, 2, and 3 and the same capture fingerprint.
- The provider projection strips `phase1_layout_diagnostics` from the nested capture metadata and never adds the top-level diagnostics field. The runner also removes Phase 1 data from the scorer audit object. Diagnostic wrappers are written separately and are not attached to the factor records passed to scoring or aggregation.
- The v25 workflow continues to check out evaluator commit `cfffb542507a760ae525ee70949b50b8bdbd96c9`. No scoring source, factor definition, severity mapping, cap, floor, or verdict threshold is changed by this integration.
- The final current-branch integration suite reports 65 passed; the deterministic browser contract suite reports 21 passed. The pinned historical Phase 0 workflow's known stale assertion failure remains separate and unchanged.
- Added `tests/test_phase1_capture_integration.py` for viewport validity, per-replicate artifact retention, prompt isolation, aggregation isolation, and production capture wiring.
- Added `tests/test_dom_snapshot_browser_contract.py` to execute the production DOM snapshot JavaScript in Chromium. It caught and drove correction of two incorrectly escaped regex literals (`gradient\(` and `url\(`) in the raw JavaScript snapshot source.
- Final pre-live regression workflow: https://github.com/benspilker-yahoo/website-lead-hunting/actions/runs/51902863603 — 65 current-regression tests and 22 browser contracts passed.
- First live attempt, run #90 (https://github.com/benspilker-yahoo/website-lead-hunting/actions/runs/51902338748), failed before NIM scoring because of the DOM snapshot regex syntax error. It produced no score and is superseded by a fresh run after the browser regression passed.
