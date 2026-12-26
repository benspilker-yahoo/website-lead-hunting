# Hero imagery evidence path

The OCR assessment now creates a local image-to-text stage for the first viewport on desktop and mobile.

- Browser DOM identifies prominent rendered images and CSS background regions.
- The runner crops those exact rendered regions from the existing screenshots.
- Tesseract extracts text embedded in the image, including its word boxes.
- A local CPU BLIP caption model generates a whole-image caption and, for wide banners, overlapping left/right panel captions.
- The text packet sent to NIM contains captions, OCR, alt/source metadata, and measured viewport geometry. It never contains screenshot bytes, base64 image data, or image URLs as image payloads.
- The hero factor is recomputed from the expanded cue inventory and local caption evidence. A missing hero is scored as a real finding; an inconclusive caption remains uncertain rather than being silently treated as clean.

The local caption model is Salesforce/blip-image-captioning-base. Captions are fallible observations; NIM must compare them with the business context and OCR and may use not_visible when they are vague or contradictory. For wide banners, panel captions help expose collages and unrelated image subjects that a single whole-image caption can conceal.

The generated crop files are retained in the workflow artifact for human review. They are not sent to NIM.

## Clean hero evidence gate

A clean hero assessment requires current-run desktop and mobile hero regions, complete local captions and OCR, rendered geometry, and measured alignment between each caption and the page's service context. The relevance cue must cite the exact local captions, and the other observable hero cues (composition, embedded text, overlays, dated controls, and text obstruction) must each be explicitly resolved. Missing evidence remains uncertain.

Stock-photo provenance and aesthetic quality cannot be established from OCR, DOM, or fallible captions alone. The stock-photo cue therefore remains `not_visible` unless independent provenance or human-reference evidence is supplied; it does not block an otherwise evidence-complete assessment of hero presence and relevance.
