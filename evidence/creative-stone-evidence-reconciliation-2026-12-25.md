# Creative Stone evidence reconciliation — 2026-12-25

## Scope

Evidence-only reconciliation. This document does not alter `fixed-factors-v25`, factor weights, point maps, thresholds, labels, or scores. It does not initiate another three-replicate assessment.

## Sources inspected

1. Historical candidate ledger record for `creativestoneandwoodwork.com`, captured 2026-12-16T11:25:46Z. The record identifies source run `direct-creativestoneandwoodwork-com-49769461997`, historical assessment key `b11577b99d862c28886331d17bbf1410b7f6188edc076c20dcad169afd7449c8`, and three passed replicates.
2. Historical visual-review cross-check from run `direct-creativestoneandwoodwork-com-49580567596`.
3. Current baseline OCR/DOM assessment run [51843138567](https://github.com/benspilker-yahoo/website-lead-hunting/actions/runs/51843138567), artifact `website-ocr-assessment-51843138567`.
4. Fresh capture-only run [51847312360](https://github.com/benspilker-yahoo/website-lead-hunting/actions/runs/51847312360), artifact `creative-stone-fresh-png-captures-51847312360`.

## Historical result reconciliation

- Historical design-freshness factor points: 60, 60, 60 across the three replicates.
- Historical average score: 81.67; selected final score: 100; outcome: High.
- Historical visual review: High, score 100.
- The visual-review notes documented mobile horizontal overflow/content clipping across header/navigation, hero, gallery/portfolio, and services; they also recommended modernizing the visual identity, typography, decorative treatments, spacing, and gallery presentation.
- The historical scoring ledger is a record of the previous outcome, not a calibrated design-freshness reference label for the current v25 evaluator. It must not be copied into current scoring.

## Current evidence reconciliation

The current baseline assessment artifact reports a physical mobile capture width of 390px but a CSS layout viewport of 1160px, with a visual scale factor of approximately 0.3362. It explicitly classifies the capture as `scaled_desktop_layout`; the absence of horizontal overflow does not establish responsive reflow. The computed 16px median text size therefore rendered at approximately 5.4 physical pixels in that capture.

The fresh capture-only workflow uses `tools/capture_direct_site.py`, which creates a separate mobile browser context through `tools/mobile_emulation.py`. That context uses Android-style mobile emulation (390×844 viewport, mobile form factor, touch emulation, and a mobile user agent). By contrast, the baseline assessment evidence above was collected by resizing a desktop browser context to 390px. These are not equivalent capture conditions.

The fresh PNGs visually show a collapsed mobile navigation and vertically stacked service cards. The earlier baseline screenshot shows desktop navigation and a desktop-width content arrangement scaled into the narrow capture. Because the browser contexts differ, this visual difference cannot yet be interpreted as a website change or proof that the historical mobile defect was fixed.

## Evidence status

| Question | Status | Reason |
|---|---|---|
| Historical 60-point design-freshness entries verified? | Verified | Three exact historical ledger replicate values are present. |
| Historical visual-review rationale recovered? | Verified | Cross-check preserves concrete mobile and dated-presentation observations. |
| Exact historical Dec 16 PNG bytes recovered? | Not recovered | The historical run/artifact is not accessible from this repository's Actions artifact endpoint. |
| Current desktop/mobile PNGs recovered? | Verified | Capture-only run 51847312360 uploaded both PNGs and a manifest. |
| Current mobile layout directly comparable with baseline? | No | Desktop-resized viewport and Android-style mobile emulation are different browser conditions. |
| Current design-freshness score established? | No | This is evidence reconciliation only; no calibrated reference comparison has been completed. |

## Required next evidence step

Standardize the assessment capture path to use the same explicit mobile emulation profile as the capture-only workflow, and record the mobile user agent, viewport metadata, CSS layout viewport, device scale factor, and key element geometry alongside each screenshot. Then produce paired desktop and mobile captures from one consistent browser configuration and compare the resulting evidence against the historical visual-review observations.

Until that capture-parity check is complete, treat the new mobile screenshot as a fresh device-emulated view, not as proof that the historical layout issue disappeared. Preserve the historical ledger values as provenance only. Do not change v25 scoring or force a design-freshness result.
