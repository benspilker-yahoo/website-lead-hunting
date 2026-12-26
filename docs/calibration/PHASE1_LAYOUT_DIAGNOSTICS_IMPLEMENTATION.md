# Phase 1 — Responsive, Overlap, and Touch-Target Diagnostics

**Repository:** `benspilker-yahoo/website-lead-hunting`  
**Branch:** `duckai-chatgpt`  
**Verified branch head:** `1073fd19dd6611acd065fbc8259a31abd830efa9`  
**Collector commit:** `1e772ef48878b4deb57ec909b5d65ab9d035f9a5`  
**Status:** Implemented in the existing DOM collector; diagnostic-only; synthetic browser contracts pass.  
**Scope:** Phase 1 collection only. No NIM prompt, active scorer, factor weights, verdict bands, qualification, or lead score changes.

## 1. Implementation sequence

The existing `tools/nim_text_evidence_adapter.py::_dom_evidence` flow now performs the three requested evidence stages. It reuses the existing Playwright browser, public-host request guard, desktop/mobile capture contexts, and DOM evidence pipeline. It does not create a second crawler or send screenshots to NIM.

1. **Breakpoint measurements:** retain the existing desktop/mobile baseline profiles and add `mobile_narrow_360` (360×800), `mobile_wide_430` (430×932), and `tablet_touch_768` (768×1024). Record the CSS layout viewport, visual viewport, viewport-meta presence/content, screen/device scale, user agent, touch capability, document dimensions, horizontal overflow, visible layout landmarks, and responsive navigation/action signals.
2. **Overlap and clipping:** reuse the same DOM profile to measure visible interactive target geometry, pairwise target intersections, center and corner hit tests, blocked targets, clipping ancestors, and relevant overflow/position/z-index context. Geometric intersection is not automatically called obstruction; hit-testing distinguishes an actual blocked target from harmless overlap.
3. **Touch-target measurements:** inventory native interactive elements, common interactive ARIA roles, tabindex controls, inline click handlers, associated labels, and visible pointer-cursor custom controls. Record rendered hitbox width/height, 44×44 diagnostic-size status, hit-test reachability, nearest-target edge gap, target collisions, close spacing, and hidden/disabled candidate counts.

### Viewport validity

- Mobile/tablet profiles require a viewport meta element in the document head.
- CSS layout `documentElement.clientWidth` and `visualViewport.width` are used to validate the requested CSS width. `window.innerWidth` is recorded separately because overflowing mobile content can expand it beyond the actual CSS layout viewport.
- A missing or mismatched viewport profile is marked unassessable; it is not treated as a pass or a defect.
- Height and physical-screen measurements remain recorded context, not substitutes for CSS-width validation.

## 2. Evidence output and scoring boundary

Raw measurements are emitted under `phase1_layout_diagnostics` in the evidence packet and audit record. Each profile carries its emulation metadata, measurement status, and independent-verification state.

Every finding is explicitly:
- `diagnostic_only: true`
- `scoring_eligibility: "diagnostic_only"`
- `independent_verification: "pending"` until separately reproduced/reviewed.

The new field is deliberately omitted from `compact_evidence_packet()`. A regression test asserts that the new diagnostics do not enter the NIM prompt projection. The NIM prompt and image/screenshot transport are unchanged.

The 44×44 size marker and under-8px spacing marker are measurement thresholds only. They do not create deductions or change the existing `layout_mobile` score. No NIM interpretation, score mapping, factor cap, or qualification behavior was added.

## 3. Known coverage limits

Touch-target inventory is broad but not claimed to be universally exhaustive. It includes semantic controls, common ARIA roles, tabindex, inline handlers, associated labels, and visible pointer-cursor elements. A listener-only custom element with no semantic attribute, tabindex, inline handler, or pointer cursor cannot be reliably enumerated by this pass. The output therefore labels inventory coverage `partial_known_limitations` and carries an explicit limitation note rather than silently declaring completeness.

Overlap and clipping candidate samples are bounded for payload size; total counts are retained. Independent visual reproduction remains pending. These measurements should not be treated as confirmed defects until independently verified.

## 4. Regression evidence

Focused Phase 1 workflow: https://github.com/benspilker-yahoo/website-lead-hunting/actions/runs/51900711852

- Focused Phase 1 workflow completed successfully (both jobs green).

- Current-branch five-suite regression: **59 passed**.
- Deterministic Playwright browser fixtures: **21 passed** (9 Phase 0 contracts + 12 Phase 1 contracts).
- The pinned historical baseline remains **58 passed, 1 failed** because the old pinned test contains the previously documented stale `Do not add points` assertion. The historical commit was not rewritten; the current-branch assertion now checks the proposed-only guardrails. This expected historical mismatch is isolated from the focused Phase 1 workflow, which is green.
- Python compilation of the pinned collector/scorer step passed.
- The synthetic tests cover positive, negative, and inconclusive cases for breakpoint validity/overflow, the 360px and 430px mobile profiles, the 768px tablet-touch profile, pointer-obstructing versus harmless overlap, target sizing, hitbox geometry, spacing/collisions, custom-control inventory limits, and exclusion from the NIM prompt projection.

These are fixture results, not a new live-site assessment. Existing lead scores and qualification remain unchanged.

## 5. Non-regression checks

- Active scorer blob remains `d4c6bc3e5d0969ff8ca5786eeb5820f128c71ea9`, matching the Phase 0 pinned baseline.
- No files under the active scorer, NIM prompt, factor calibration, queue, or lead qualification logic were changed by Phase 1.
- Three independent assessment replicates remain unchanged. Multiple viewport profiles are evidence within one replicate, not extra replicates.
- No screenshots or image bytes are sent to NIM.
