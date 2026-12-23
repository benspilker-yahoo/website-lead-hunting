# Nine-site ground-truth audit — v2.0.0

**Status:** Capture/OCR pending; NIM gated on fixed-rubric parity.  
**Baseline:** v1.0.0 is immutable.

## Capture contract
Capture twelve views per site: desktop and mobile top, mid, lower, bottom, scroll sequence, plus desktop/mobile bottom text-detail views. Target viewports are 1440×900 and 390×844.

Run local Tesseract OCR and preserve parent view, crop IDs/bounds, OCR text, word confidence/coordinates, overlap-deduplication metadata, screenshot hashes and capture manifest.

## Image privacy
Image inspection stays local. NIM receives only textual OCR, DOM measurements, numeric CV descriptors and optional local image-caption text. No screenshot, crop, or image bytes may enter a NIM request.

## NIM comparability gate
The existing Beech Grove OCR workflow uses an OCR-specific rubric and `coverage_adjusted_diagnostic_v1` score. It is not a drop-in evaluator for the fixed-factor production score.

Before the nine-site NIM run:
1. Pin evaluator commit and verify factor definitions, prompt and aggregation.
2. Adapt evidence input/transport only; do not change factor definitions or scoring.
3. Record prompt/rubric/evaluator hashes and model identity.
4. Prove one-site parity with the frozen scoring contract.
5. Then run three NIM replicates per site and retain raw outputs, usage, cue answers, factor outputs and aggregation.

If text-only input cannot preserve the fixed evaluator contract, record that limitation rather than sending images or substituting a diagnostic score.

## Scope
Evidence collection and comparability validation only. No rubric, threshold, factor or aggregation changes.
