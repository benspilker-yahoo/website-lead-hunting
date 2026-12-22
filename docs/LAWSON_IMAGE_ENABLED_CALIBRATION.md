# Lawson image-enabled NIM calibration

This experiment isolates the two suspected causes of the Lawson v25 design-freshness miss.

## Controlled design

- Re-captures Lawson Flooring at the same URL and validates the final host.
- First attempts the image-enabled NIM evaluator path with actual desktop/mobile screenshots. If NIM returns a transient 502/503/504 after the image request's built-in retries, it automatically falls back to the existing OCR/DOM/CV text-only assessment. The fallback sends a plain text string only; screenshots remain local evidence and are never attached to the NIM request.
- Runs three independent replicates in either mode. The OCR-only fallback retries transient 429/500/502/503/504 responses with exponential backoff (honoring Retry-After when present).
- Uses the pinned `fixed-factors-v25` evaluator and preserves all numeric factor weights and verdict bands.
- Uses an experimental v10 design-freshness cue inventory that evaluates holistic visual age, typography/branding, navigation/controls, section presentation, color/surface treatment, and consistency. It does not require three decorative legacy effects.
- Retains all non-design cue groups from v9.
- Does not apply provider score floors, historical-score offsets, or post-evaluation calibration.
- Saves image-attempt diagnostics, OCR/DOM/CV evidence, per-replicate factor evidence, request/retry logs, and a report as a seven-day Actions artifact.

## Interpretation

Compare the three new design-freshness factor severities and evidence against the text-only Lawson run and the historical Duck.ai replicate values (50, 50, 5; mean 35).

- If image-enabled NIM identifies dated visual cues and scores freshness above zero, missing image input was a major cause.
- If image-enabled NIM still returns zero but gives evidence that conflicts with the screenshots, the model's visual recognition is the likely problem.
- If it identifies dated cues but the factor remains zero, inspect cue-to-severity aggregation and parser behavior.
- If the model marks required visual areas `not_visible`, treat the factor/site as uncertain rather than as a clean design.

A zero is not evidence of a modern design unless the model cites visible, current/polished elements and the supplied screenshots cover the relevant major areas.

## Files

- Workflow: `.github/workflows/nim-lawson-image-enabled.yml`
- Runner: `tools/nim_lawson_image_enabled_assessment.py`
- Experimental rubric: `tools/nim_visual_cue_calibration_v10.py`
- Tests: `tests/test_nim_visual_cue_calibration_v10.py`


## NIM availability fallback

The image-enabled attempt keeps its existing four-attempt retry behavior. If it exhausts retries on HTTP 502, 503, or 504, the runner launches `nim_lawson_text_only_assessment.py`. That runner captures the same site, builds OCR/DOM/CV evidence, and submits only a plain-text request body. It asserts that no `image_url` or `data:image` payload is present, uses the v10 design-freshness cue inventory, and runs three independent replicates. Each text-only NIM request retries transient 429/5xx responses up to four attempts with exponential backoff.

The final report identifies which mode completed. A successful text-only fallback is explicitly labeled `ocr_dom_cv_text_only`; it is not represented as a successful image-enabled assessment.
