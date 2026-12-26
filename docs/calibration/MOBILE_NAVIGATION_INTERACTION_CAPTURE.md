# Mobile navigation interaction capture

## Scope

The reusable twelve-view website assessment now performs a dedicated mobile navigation interaction pass on the same mobile Playwright page and browser context used for the baseline 390×844 screenshot capture. It does not launch a separate site visit.

The capture runs after the four baseline mobile screenshots and DOM/layout audit have been saved, so a menu that resists dismissal cannot contaminate scored screenshots. It scrolls back to the top, captures the collapsed navigation, clicks a uniquely resolved visible menu control, captures the expanded menu, and recursively expands discoverable nested disclosure controls while restoring each parent state. Navigation destination links are never followed.

## Evidence artifacts

- `mobile-navigation-interaction.json`: structured state, control labels, submenu hierarchy, disclosure outcomes, back/close observations, screenshot hashes, and capture fingerprint.
- `mobile-navigation/mobile_navigation_collapsed.png`: initial collapsed state.
- `mobile-navigation/mobile_navigation_expanded.png`: opened menu.
- `mobile-navigation/mobile_navigation_submenu_*.png`: one screenshot per successfully expanded submenu state.

The capture fingerprint is calculated over the baseline screenshot inventory plus every mobile-navigation screenshot hash. The same fingerprint is attached to the mobile-navigation audit, capture manifest, Phase 1 diagnostic artifact, and each browser DOM snapshot. The mobile-navigation audit is also embedded in the capture manifest.

## Interaction and outcome rules

- Candidate discovery covers semantic buttons/disclosures, ARIA target attributes, inline click handlers, pointer-cursor controls, icon-only SVG wrappers, and likely controls in the mobile header/navigation region.
- Candidate inventory records tag, role, geometry, discovery signals, confidence score, and target metadata. Candidates are bounded and ranked; ordinary destination links are excluded unless they explicitly expose a disclosure target.
- A candidate must resolve uniquely before clicking. A custom panel can be verified through its target visibility or a measured increase in visible links even when it has no `nav` role.
- A successful click on a low-confidence visual candidate is inconclusive unless the expanded state is independently observed. Negative no-op outcomes require a high-confidence semantic control.
- Submenus are traversed recursively to a bounded depth of eight; each branch is restored after inspection.
- Navigation links are not clicked.
- Back controls are recorded and tested when a visible, identifiable back control is exposed. If none exists, the result is `not_exposed`.
- A visible close/dismiss control is tested first; Escape is the fallback when no explicit close control is exposed. The method and result are recorded.
- A successful click with no observable menu opening is a negative finding only when no navigation links were visible either before or after. Otherwise the result is inconclusive.
- Selector failures, automation errors, ambiguous controls, hidden/custom controls without discoverable semantics, and unverified state changes are inconclusive, never automatic defects.
- Positive, negative, and inconclusive outcomes are stored separately.

## Scoring and model boundary

Raw navigation interaction captures remain diagnostic-only and are not sent to NIM as images. A separate human-reviewed issue record may be supplied to the `fixed-factors-v25-nav5` adapter. The adapter adds five points to `layout_mobile` only when touch expansion, independent capture evidence, screenshot/DOM corroboration, human-confirmed visitor impact, and explicit root-cause deduplication all pass. A DOM-only hierarchy, failed or inconclusive touch probe, or viewport-scaling observation alone never scores. The base pinned v25 evaluator and its factor weights remain unchanged. The existing `layout_mobile` cap applies, and crossing a qualification band requires review rather than silent promotion.

## Regression coverage

`tests/test_mobile_navigation_interaction_capture.py` uses real Chromium fixtures to verify collapsed, expanded, and two-level nested screenshots; custom `div`/SVG controls with inline handlers; icon-only no-op controls remaining inconclusive; explicit close and Escape dismissal; positive, negative, and inconclusive outcomes; diagnostic-only boundaries; and no-toggle handling.

Latest Phase 1 regression run: https://github.com/benspilker-yahoo/website-lead-hunting/actions/runs/51957283834 — 65 current-regression tests and 26 browser contracts passed. The Phase 1 regression workflow compiles the collector and runs the browser test in its Chromium-enabled job. The reusable assessment workflow also compiles the collector and includes the test in its preflight suite.
