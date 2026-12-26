# Phase 0 — Regression and Browser Fixture Results

**Repository:** benspilker-yahoo/website-lead-hunting  
**Branch:** duckai-chatgpt  
**Pinned baseline:** f2b5cb88c51ea4ed371d3bc97cccd4339c6ad3cb  
**Results commit:** bf7075cabe3e399e9149ddc4dffc66711b365dc2  
**Scope:** Tests and synthetic browser fixtures only. No production collector, NIM prompt, active scorer, score, or qualification changes.

## 1. Pinned baseline test result

Workflow: https://github.com/benspilker-yahoo/website-lead-hunting/actions/runs/51899459695

- The workflow checked out the exact pinned commit f2b5cb88c51ea4ed371d3bc97cccd4339c6ad3cb.
- Python compilation for the OCR / DOM / navigation / interaction collectors and active scorer passed.
- Five adjacent regression suites ran: navigation quality, NIM evidence packet, twelve-view adapter, interaction functional audit, and active visual factor scoring.
- Result: **58 passed, 1 failed**.

### Known baseline mismatch

The sole failure is the pre-existing assertion in tests/test_navigation_quality_evidence.py requiring the literal phrase 'Do not add points'. The pinned collector's current scoring_policy instead says the nested-navigation 5-point change is a proposed target only and is not active until the pinned scorer is explicitly updated and tested. The assertion is stale relative to the policy text; it does not indicate an observed score change.

That assertion was reconciled on the current branch to check the actual guardrails: the 5-point value is only a proposed target, the policy is proposed-only, and the pinned scorer must be explicitly updated and tested before activation. The historical pinned commit was not rewritten.

## 2. Current-branch regression result

The same five adjacent suites were run against the current duckai-chatgpt branch after the assertion reconciliation.

- Workflow: https://github.com/benspilker-yahoo/website-lead-hunting/actions/runs/51899459695
- Result: **59 passed**.
- The separate Design freshness evidence tests workflow also completed successfully: https://github.com/benspilker-yahoo/website-lead-hunting/actions/runs/51899451081.

## 3. Deterministic browser fixture result

Test file: tests/test_phase0_browser_fixtures.py  
Workflow: https://github.com/benspilker-yahoo/website-lead-hunting/actions/runs/51899459695

Result: **9 passed** using Playwright Chromium against synthetic local HTML fixtures. The fixtures are a test-side reference oracle, not a production collector or second site crawler.

| Evidence area | Positive case | Negative case | Inconclusive case |
|---|---|---|---|
| Breakpoints | Fixed-width content overflows at 768px with valid viewport metadata | Fluid layout fits 390, 768, 1024, and 1440px | Missing viewport metadata under mobile emulation; layout width is not treated as a valid 390px measurement |
| Overlap / clipping | Overlay intersects a button and blocks its center hit-test | Geometric overlap exists but pointer-events:none means the target remains reachable | Candidate has no rendered geometry |
| Touch targets | 24×24 semantic button is measured as undersized | Two 48×48 controls meet the fixture's 44px size floor | Listener-only custom div is clickable but absent from semantic inventory, so coverage is incomplete |

## 4. Interpretation and Phase 1 readiness

- The three requested evidence domains now have deterministic positive, negative, and inconclusive browser cases.
- Current-branch adjacent regression suites are green (59/59).
- Browser fixture contracts are green (9/9).
- The pinned historical baseline remains honestly recorded as 58/59 because its original test assertion is stale. This is not hidden or rewritten.
- These fixtures define expected measurements and uncertainty handling; they do not claim that the production collector already emits the new breakpoint, overlap, or complete touch-target evidence.

Phase 1 may now extend the existing DOM collector and interaction audit against these contracts. Recommended order: intermediate viewport profiles with metadata validation; overlap/clipping candidate detection with hit-testing; then complete semantic and custom-control touch-target inventory, spacing, and collision measurements.

## 5. Non-regression boundaries

- No change to tools/visual_factor_scoring.py, active factor weights, scoring thresholds, verdict bands, qualification behavior, or score output.
- No NIM prompt changes and no screenshot/image payloads sent to NIM.
- No new scoring deductions or new factors; all new evidence remains diagnostic-only pending separate approval.
- Multiple viewport captures remain part of one replicate, not extra independent replicates.
- The listener-only custom control case must remain an explicit coverage limitation unless an independently justified instrumentation method is added.
