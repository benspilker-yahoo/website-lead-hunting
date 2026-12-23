# Website fact extraction and image inventory

This is an independent lead-hunting implementation. It does not import Phase 1 queue, worker, publishing, or candidate-generation code. The borrowed Phase 1 files remain reference-only.

## Run

```bash
python tools/fetch_source_facts.py https://example.com --max-pages 8 --output facts.json
python tools/image_inventory.py facts.json --probe-metadata --output images.json
python -m unittest tests.test_source_fact_extractor -v
```

The crawler starts at the supplied official website, stays on the same hostname (ignoring a leading www), prioritizes About/Services/Products/Contact/Locations links, and reviews no more than eight successful HTML pages. Failed fetches are preserved in `unsupported_or_missing`; no absence is inferred from an inaccessible page.

Facts retain their source page URL and a short evidence locator. The page record also retains headings, excerpt, forms, and raw asset discoveries. Form absence means only “not detected in fetched markup,” not proof that no form exists in an embedded app or after JavaScript rendering.

The inventory deduplicates absolute asset URLs, expands srcset variants, and preserves discovery page, asset kind, alt text, and discovery method. Optional HEAD metadata probing is best-effort. It does not download image bodies, assess subject relevance, or send image bytes anywhere. CSS background discovery currently covers inline style declarations; external stylesheets and runtime/lazy JavaScript sources are future extensions.

## Relationship to Phase 1 references

The output follows the useful concepts from Phase 1 `source_facts` and `image_review`: page provenance, facts/contact/form structure, source assets, and per-asset discovery/metadata. This is a lead-hunting-specific schema and is not claimed to be byte-compatible with the Phase 1 evidence schema.
