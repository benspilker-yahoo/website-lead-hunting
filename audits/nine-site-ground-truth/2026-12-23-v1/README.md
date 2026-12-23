# Nine-site ground-truth audit — v1.0.0

**Audit date:** 2026-12-23  
**Status:** Initial manual review; browser-rendered and OCR corroboration pending.  
**Repository:** `benspilker-yahoo/website-lead-hunting`  
**Branch:** `duckai-chatgpt`

## Purpose

This versioned ledger compares reviewed live-site claims with the refined independent extractor, records image-inspection coverage, and tracks NIM/OCR evidence availability. It does **not** rerun NIM, change the scoring rubric, or modify historical classifications or scores.

## Source extraction

- [Nine-site extraction run](https://github.com/benspilker-yahoo/website-lead-hunting/actions/runs/51338772390)
- Extractor commit: `1d9d4358b99f234a8e518b3625da1716b8417ce4`
- Cohort: `scores/SCORING_MASTER.csv`, source SHA `33267a55caa8750427801c8eb077aaabd41484cb`
- Extractor schema: `1.2`
- Input artifact SHA-256: `04b60810a3881c800215a5dd212cebb847db3d1902947be0c419bf1724f065b5`
- 9 sites; 47 page attempts; 45 successful HTML pages; 177 normalized facts; 955 image assets discovered; 98 images inspected locally.
- Image bytes sent to NIM: **false**. Image bytes persisted: **false**. NIM assessment performed by this extraction run: **false**.

## Initial findings

| Site | Historical label | Pages | Facts | Assets | Inspected | Key issue |
|---|---:|---:|---:|---:|---:|---|
| Lawson Flooring | High / 100 | 3/4 | 5 | 29 | 5 | Legal/platform emails are false business-contact positives; business email/address in JSON-LD not normalized. |
| Creative Stone and Woodwork | High / 100 | 8/8 | 24 | 101 | 16 | Service claims in source text are not normalized; 24 facts mostly phone/contact URL occurrences. |
| Total Home Design Greenwood | High / 95 | 3/4 | 5 | 29 | 5 | Legal/platform emails are false positives; visible services not normalized. |
| Outer Limits Construction | Medium / 72 | 8/8 | 57 | 19 | 12 | Best text coverage; repeated address/contact occurrences need deduplication. |
| Coomer Roofing | Medium / 57 | 8/8 | 37 | 279 | 2 | Invalid phone candidate retained; only 0.7% of assets inspected. |
| Beyers Concrete Construction | Medium / 57 | 3/3 | 9 | 322 | 15 | Visible service claims absent from normalized facts; only 4.7% of assets inspected. |
| Power Source Indy | Pass / 25 | 8/8 | 32 | 59 | 16 | Facts largely repeated contact/social occurrences, not unique business claims. |
| Beyond 702 Interiors | Pass / 12 | 3/3 | 6 | 64 | 16 | Portfolio assets discovered; semantic review pending; one stale 404 URL. |
| Bestway Contractors | Pass / 12 | 1/1 | 2 | 53 | 11 | Seven discovered service URLs returned 404; JSON-LD contact facts not normalized. |

## Interpretation rules

- `captured_in_page_text`: source text contains the claim, but no dedicated normalized claim record exists.
- `missed_from_normalized_facts`: structured metadata contains the claim but normalized facts omit it.
- `partial`: some evidence exists, but it does not fully represent the visible claim.
- `needs_claim_level_review`: exact URL/snippet adjudication remains necessary.
- `not_assessed` is not a pass. Technical image measurements do not validate image semantics.
- Failed or unvisited URLs are crawl diagnostics, not proof of absent content.
- NIM/OCR errors remain unassigned until matching captures and exact NIM outputs are available.

## Next evidence required

1. Twelve-view browser-rendered desktop/mobile captures for each site.
2. OCR output with crop provenance, confidence and coordinates.
3. Exact NIM input/output, model/prompt version and replicate identifiers.
4. Claim-level adjudication with page URL and source snippets.
5. Semantic image review of representative hero and portfolio assets.

The machine-readable per-site ledger is `nine-site-ground-truth-audit-v1.json`. Future OCR/NIM evidence should be added in a new audit version rather than overwriting the source extraction artifact.
