# Independent local image inspection

```bash
python tools/inspect_image_assets.py images.json --output image-evidence.json
python tools/inspect_image_assets.py images.json --caption --limit 40 --output image-evidence.json
```

The inspector fetches public image assets one at a time (8 MB maximum each), decodes them locally with Pillow, and emits dimensions, aspect ratio, megapixels, mean color/brightness/saturation, and an edge-strength proxy. It ranks likely hero candidates using dimensions, aspect ratio, discovery type, and alt text. This ranking is only a triage heuristic.

Optional `--caption` uses the local Salesforce BLIP image-captioning model through Transformers. Model download/runtime dependencies are optional and errors are recorded per asset; no image bytes are attached to the output or sent to NIM. Captions are fallible and must be treated as evidence with uncertainty, not ground truth.

This is independent of Phase 1. The extractor/inventory/inspector run before Phase 1 and do not read Phase 1 outputs. The inspector does not change NIM scoring or rubric weights. It provides local text/measurement evidence for the future lead-hunting assessment.
