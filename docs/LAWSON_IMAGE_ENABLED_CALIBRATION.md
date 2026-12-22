# Lawson image-enabled NIM calibration

This experiment isolates the two suspected causes of the Lawson v25 design-freshness miss.

## Controlled design

- Re-captures Lawson Flooring at the same URL and validates the final host.
- Sends actual desktop and mobile screenshot image payloads through the existing image-enabled NIM evaluator request path.
- Runs three independent replicates.
- Uses the pinned `fixed-factors-v25` evaluator and preserves all numeric factor weights and verdict bands.
- Uses an experimental v10 design-freshness cue inventory that evaluates holistic visual age, typography/branding, navigation/controls, section presentation, color/surface treatment, and consistency. It does not require three decorative legacy effects.
- Retains all non-design cue groups from v9.
- Does not apply provider score floors, historical-score offsets, or post-evaluation calibration.
- Saves full raw model responses, per-replicate factor evidence, screenshot captures, and a report as a seven-day Actions artifact.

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
