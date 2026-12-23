# Independent lead-hunting website evidence

This pipeline runs before Phase 1 and is self-sufficient. Borrowed Phase 1 files are reference-only; no Phase 1 queue, worker, publishing, candidate-generation, or assessment output is an input.

## Run
```bash
python tools/fetch_source_facts.py https://example.com --max-pages 8 --output facts.json
python tools/image_inventory.py facts.json --probe-metadata --output images.json
python -m unittest tests.test_source_fact_extractor -v
```

## Current extraction
- Bounded same-host crawl (maximum 8 pages), prioritizing About, Services, Products, Contact, Locations, Team, and Gallery links.
- Page titles/meta, headings, visible text excerpts, emails, phone numbers, address-tag text, social/contact links, opening-hours-like text, and form fields with source-page provenance.
- Image references from img src/data-src/lazy attributes, srcset, picture/source, video posters, inline CSS URLs, data-background attributes, and up to five external CSS stylesheets per page.
- Per-response byte limits and explicit fetch/style warnings. Failed or unobserved content is not treated as proof of absence.
- Inventory deduplication, srcset expansion, discovery context, alt text, and optional HEAD metadata (content type, length, status, last modified).

## Assessment boundaries
This milestone improves structured evidence collection; it does not change NIM prompts, scoring factors, weights, or thresholds. An inventory is not a semantic image-quality assessment. URL, dimensions, format, alt text, and technical image signals can support candidate selection but cannot prove that a hero image depicts the business or is aesthetically effective.

Image bytes must be inspected locally if visual analysis is added. Only textual descriptions, derived measurements, confidence, and provenance may be passed to NIM—never image bytes or image payloads. The current extractor does not send images to NIM and does not yet claim semantic image understanding. JavaScript-rendered content, runtime currentSrc, consent-gated assets, and dynamically injected forms remain coverage gaps to measure in the next validation milestone.

## CI validation
The GitHub Actions workflow `.github/workflows/website-fact-extractor-tests.yml` compiles the extractor, inventory, and local image inspector, then runs the extractor/inventory and image-inspection unit tests on Python 3.12 with Pillow. This workflow validates code-level behavior only; it does not establish real-site extraction coverage.

## Acceptance gate before NIM integration
Run against representative lead sites (static, CMS, responsive, lazy-loaded, CSS-background-heavy, and JS-heavy). Review missed pages/facts/assets manually; report per-site coverage and failure modes. Do not modify the existing NIM scoring rubric until the evidence package is adequate.
