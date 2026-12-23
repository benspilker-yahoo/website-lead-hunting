# Reusable website OCR assessment

The reusable runner accepts a public website URL at runtime. It is not tied to the nine-site audit cohort or to a named business.

## Run locally

Install the workflow dependencies, Tesseract OCR, and the pinned evaluator checkout, then run:

```bash
export NVIDIA_NIM_API_KEY="..."
python tools/run_website_ocr_assessment.py \
  --url https://example.com/ \
  --business "Example Company" \
  --location "Indianapolis, Indiana" \
  --replicates 3 \
  --run-dir artifacts/example/capture \
  --output artifacts/example/report.json \
  --evaluator-root evaluator-v25
```

Only `--url` is required. Business name and location are optional context. The runner captures the twelve-view desktop/mobile set, builds OCR/DOM/CV evidence, performs local hero-image captioning where dependencies/model availability permit, and runs the existing OCR text rubric and coverage-adjusted diagnostic scoring path.

## GitHub Actions

Run **Reusable website OCR assessment** using workflow dispatch. Supply the URL and optionally a business label/location. The NVIDIA API key is read from the repository Actions secret `NVIDIA_API_KEY`.

## Evidence and safety

- HTTP/HTTPS public URLs only; host resolution and browser requests are checked against public IP space, including redirects and embedded resources.
- The twelve capture views are hashed and recorded in `capture-manifest.json`.
- OCR, DOM, computed styles, mobile geometry, image-region CV metrics, and locally generated image captions are retained in evidence artifacts.
- Screenshot and image bytes remain local to the runner. NIM receives text-only evidence; no image payload is attached.
- Artifacts include `evidence-full.json`, `audit.json`, per-replicate diagnostics, `question-parity.json`, `summary.md`, and the final report.
- Up to three independent NIM replicates are supported.

## Scoring caveat

This reuses the current OCR-specific rubric and coverage-adjusted diagnostic score. It does not claim equivalence to the unavailable screenshot/vision production evaluator, and its score must not be relabeled as a production fixed-factor score. The scoring rubric and aggregation are intentionally unchanged in this implementation. A later rubric adjustment requires separate evidence-quality validation.

## Pilot and cohort policy

Lawson remains the first validation target. The runner itself accepts arbitrary public websites, but this implementation does not automatically launch the nine-site cohort. Validate baseline-versus-enriched evidence, factor-level changes, uncertainty, and repeatability on Lawson before cohort use.
