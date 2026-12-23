# Lawson evidence coverage and paired-reference validation

## What the post-capture audit adds

Every successful assessment now emits `evidence-gap-matrix.json`. It expands the 41-cue parity inventory into one row per cue, retaining the candidate capability label, evidence presence, available capture/DOM sources, reference state, and a concrete next-evidence recommendation.

The matrix deliberately separates **answer coverage** from **evidence validity**. A model can return an answer for every question while several answers remain weakly grounded, partially observable, or dependent on semantic vision. Do not interpret 100% answer coverage as 100% evidence coverage.

The workflow also emits `interaction-audit.json`. This is a read-only browser audit: it inventories visible controls, accessible names, link semantics, focusability, target dimensions, and a bounded Tab-key focus sequence. It does not click links or buttons, open menus, submit forms, or invoke purchases/destructive actions. Requests retain the same public-host guard used by the assessment capture.

These audits are supplementary evidence. They do not change the OCR diagnostic score or silently convert uncertain factors into clean scores.

## Lawson reference comparison

The runner already accepts an explicit `--reference-report` containing the original image-based evaluator's cue answers. When supplied, its parity builder compares matching cue IDs and reports agreement separately from answer coverage.

A valid comparison must use:
- the same Lawson URL and the same captured desktop/mobile views;
- the original pinned v25 vision evaluator and its original question inventory;
- matching cue IDs, not a hand-translated subset;
- factor-level severities and the fixed-factor score reported separately from the OCR coverage-adjusted diagnostic;
- explicit missing-evidence and abstention counts.

Do not use an unrelated historical score as a reference. If no paired vision report with per-cue answers is supplied, the result must remain `awaiting_reference`; agreement is not measurable. The prior report's hard-coded historical-score line is normalized to unavailable by the post-capture audit rather than presenting an unsupported 100/100/100 baseline.

## Remaining evidence work

The new matrix identifies the next collector work by capability:
- calibrated design and DOM-style rules;
- multi-section and color-region comparisons;
- WCAG contrast sampling;
- interaction and scroll-sequence checks;
- local semantic image analysis / embeddings;
- calibrated local CV and OCR/geometry alignment.

Semantic image analysis must remain local. Only concise text descriptors may be included in NIM prompts; no screenshot or image bytes are sent to NIM.

## Expansion gate

Keep the nine-site cohort paused until Lawson has a paired vision reference and the comparison reports cue-level and factor-level agreement, repeatability across three OCR replicates, explicit abstentions, and privacy verification. Perfect agreement is not required; unsupported certainty is.
