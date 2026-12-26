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

Only `--url` is required. Business name and location are optional context. The runner captures the twelve-view desktop/mobile set, builds OCR/DOM/CV evidence, performs local hero-image captioning where dependencies/model availability permit, and runs the OCR text rubric and evidence-gated diagnostic path.

## Evidence and safety

- HTTP/HTTPS public URLs only; host resolution and browser requests are checked against public IP space, including redirects and embedded resources.
- The twelve capture views are hashed and recorded in `capture-manifest.json`.
- OCR, DOM, computed styles, mobile geometry, image-region CV metrics, and locally generated image captions are retained in evidence artifacts.
- Original DOM image assets are retrieved locally with public-host and redirect validation, a 12 MiB per-asset limit, content-hash deduplication, and explicit retrieval-gap records. Original image bytes never enter NIM requests.
- Technical quality screening uses full-resolution local assets and records dimensions, upscaling, sharpness, edge density, brightness, saturation, and color concentration as uncalibrated proxies.
- Semantic subject evidence is kept separate (local caption, alt text, business/location context); captions are clues for review, not verified relevance judgments.
- Aesthetic screening is kept separate and descriptive only; no aesthetic rating or factor severity is inferred from brightness, saturation, or edge metrics.
- Screenshot and image bytes remain local to the runner. NIM receives text-only evidence; no image payload is attached.
- Artifacts include `evidence-full.json`, `audit.json`, per-replicate diagnostics, `question-parity.json`, `summary.md`, and the final report.
- Three independent NIM assessments form the baseline. A factor-level quality gate accepts normal variation and queues at most one additional NIM assessment when exactly one baseline result is missing or the ordered severity spread is at least two levels. The retry uses the same twelve-view evidence packet; it does not silently replace any original replicate.
- The fourth assessment contributes only to factors that triggered the retry. Factor severities are averaged in the ordered rubric scale; exact ties round toward the more severe category. The resulting factor-level means are passed to the pinned v25 scorer, which remains the sole owner of score weights and points.
- Repeated missing evidence in two or more baseline replicates is recorded as a systematic evidence gap and does not trigger another request against unchanged evidence. Variation alone never blocks scoring; each required factor needs three valid observations after any retry. Persistent variation is retained as a confidence warning.

## Design-freshness evidence collection

The runner emits `design_freshness_evidence`, a six-dimension evidence inventory:
- Visual hierarchy and composition
- Typography
- Component consistency
- Layout conventions and desktop/mobile geometry
- Color and visual consistency (including measured text-contrast samples)
- Contemporary presentation-pattern inventory

The collector records DOM/computed-style measurements, viewport geometry, sample counts, and evidence notes independently by desktop/mobile viewport. Missing samples remain `insufficient_evidence`. It does not infer a site's age, assign freshness severity, judge aesthetics, or produce a numeric freshness score. A single CSS choice is never treated as inherently dated.

The inventory is passed in the text-only evidence packet and retained in `evidence-full.json` and the final report. It is explicitly marked `not_calibrated`; the existing evidence-aware scoring gate remains in force. No design-freshness factor can become scoreable from this collector alone.

Calibration is a separate next stage: create a human-reviewed reference set spanning clearly dated, contemporary, traditional-but-maintained, minimalist, and inconsistent/recently redesigned sites; record dimension-level labels and supporting observations; then compare automated assessments against those labels before changing any production scoring gate.

## Evidence-aware scoring

- A factor is not scoreable merely because the model returned a severity. Missing factors, `uncertain`, and `not_applicable` states remain explicit.
- A clean `design_freshness=none` requires affirmative, calibrated modern-design evidence across independent areas. No dated cue observed is not proof of a current design.
- `image_quality` remains uncertain until full-resolution local image-quality measurements are calibrated against labeled examples; sharpness, upscaling, edge and color metrics remain screening proxies.
- Semantic relevance and aesthetic quality are independent evidence dimensions and do not inherit technical-quality findings.
- The aggregate diagnostic score is withheld unless all seven required factors have sufficient evidence. A partial diagnostic may be retained for transparency, but is not an overall score or verdict.
- This does not claim equivalence to the unavailable screenshot/vision production evaluator. No v25 factor weights are changed.

## Pilot and cohort policy

Lawson remains the first validation target. The runner itself accepts arbitrary public websites, but this implementation does not automatically launch the nine-site audit cohort. Validate baseline-versus-enriched evidence, factor-level changes, uncertainty, and repeatability on Lawson before cohort use.

## Actionable human visual review and interaction retries

Every assessment now builds `human-visual-review-template.json` from the existing
factor-review packet and functional interaction audit. It provides evidence-linked
review rows for desktop/mobile hero crops, eligible full-resolution content images,
the six design-freshness dimensions, and unresolved interaction checks.

The template deliberately leaves all factor severities and score fields blank.
Reviewers record hero visibility, relevance, composition and text legibility
separately; image technical quality, semantic relevance and aesthetics separately;
and design observations with a named page area and independent-pattern rationale.
It is a review aid, not an automatic calibration label and is not consumed by the
v25 scorer. A completed review must be adjudicated and added to the calibration
annotation dataset before any scoring gate can rely on it.

The safe same-origin anchor audit now retries an inconclusive timeout up to two
additional times, reloading the base page and re-resolving the anchor before each
attempt. It records per-attempt outcomes and the final attempt count. A completed
navigation to the wrong destination remains a verified failure and is not retried;
persistent timeouts remain inconclusive, never clean or failed. Forms, destructive
actions, external navigation and downloads remain excluded.

## Human calibration subsystem

Calibration assets are versioned in the repository:
- `docs/calibration/WEBSITE_FACTOR_CALIBRATION_RUBRIC.md`: seven factor definitions, severity anchors, evidence rules, and proposed acceptance criteria.
- `schemas/website-factor-calibration.schema.json`: structured annotation contract with independent reviewer labels, adjudication, model output, and evidence references.
- `data/calibration/annotations.example.jsonl`: illustrative example only; not counted as a labeled reference.
- `tools/website_factor_calibration.py`: reports per-factor sample coverage, reviewer unanimity, model exact/adjacent agreement, false-clean rate, class counts, and confusion matrices.

Run the calibration report after collecting adjudicated annotations:

```bash
python tools/website_factor_calibration.py \
  --annotations data/calibration/annotations.jsonl \
  --output artifacts/calibration/report.json
```

The tool defaults to 20 distinct sites per factor, at least 5 examples in each observed severity class, two independent reviewers per item, reviewer unanimity of 0.80, exact model agreement of 0.75, adjacent agreement of 0.90, and false-clean rate no greater than 0.05. These are proposed gates requiring human approval. A candidate-ready report is not production certification and never modifies factor weights, evidence gates, or score eligibility.

The Lawson run-19 artifact showed heading/text geometry but no semantic section elements. The design-freshness collector now derives a heading/body hierarchy sample from available measurements and reports vertical content-region proxies separately from actual semantic sections. These remain descriptive evidence, not design-age judgments.

## Fixed-factors-v25 scoring adapter

The reusable runner now delegates score arithmetic, severity points, factor treatment, score caps, evidence bonuses/floors, and High/Medium/Pass classification to the pinned `visual_factor_scoring.normalize_and_score` implementation at commit `cfffb542507a760ae525ee70949b50b8bdbd96c9`. The OCR/DOM evidence path supplies factor assessments and source-backed audit evidence; it does not redefine the scoring weights.

The OCR/DOM evidence gate remains in front of the scorer. Missing or uncertain required factors withhold the score. Replicate aggregation does not convert missing observations into clean findings: a factor requires three valid observations, and a single missing baseline result may be recovered by the one conditional retry. An explicitly not-applicable interactions factor may contribute zero only when the audit confirms there are no safe controls to test, matching the v25 contract. Broken images can never be not-applicable. The runner reports the original score contributions and v25 adjustments for auditability.

This is a scoring-contract integration, not yet proof of vision-model parity. The result remains provisional until paired OCR/DOM versus vision-capable reference assessments are collected and validated on held-out sites. The report preserves each original replicate, factor-level means, severity spread, retry focus, retry outcome, descriptive confidence level, evidence-completeness status, and the aggregate v25 scoring result. The nine-site cohort remains paused; no factor weights or thresholds were tuned to manufacture agreement.

## Interaction evidence and factor review packet

The runner derives interaction applicability from desktop and mobile DOM control inventories. If any links, buttons, inputs, textareas, selects, or summary controls exist, interactions remain uncertain until functional behavior is tested. A non-activating audit cannot label those controls functional or defective. Not applicable is permitted only when both viewport inventories contain zero relevant controls.

Each run emits `factor-review-packet.json` alongside the main evidence. It assigns stable evidence IDs to the six design-freshness dimensions and lists full-resolution image assets with dimensions, technical metrics, captions, and separate semantic/aesthetic evidence. Small unlabeled utility glyphs remain in the raw inventory but are excluded from content-image quality review. The packet intentionally contains no human labels or factor scores.

## Touch-verified nested mobile navigation

The reusable twelve-view capture now runs three independent mobile-navigation interaction captures. Each run reloads the mobile page, uses a fresh screenshot directory, and performs actual Playwright touchscreen taps. The collector records the activated control, exact parent path, control-owned panel ID, visible labels and panel bounds, touch-target geometry in CSS/physical-screen pixels, a 5×5 hit-test grid, and a screenshot for each disclosure state.

Expansion is verified only when the URL remains unchanged and the tapped control exposes its own identifiable, visible controlled panel through a directional visibility or `aria-expanded` transition. A page-wide link delta, unrelated content change, ordinary navigation, or hidden DOM descendants cannot prove expansion. Child labels are taken from the controlled panel subtree, not the entire page.

Each expanded-panel screenshot is OCR-processed locally and reconciled against the DOM labels for that exact panel and parent path. OCR-only, DOM-only, missing screenshot, and partial-match observations remain distinct and cannot be promoted to verified. Repeated observations of the same control/panel/path are deduplicated within each replicate.

Cross-replicate verification requires three completed, independently fingerprinted browser reload captures. The same nested parent path, disclosure label, and controlled panel ID must be present and OCR-reconciled in all three. Missing or conflicting observations remain inconclusive. The reusable assessment carries this structured evidence into the text-only NIM packet; screenshot bytes remain local and are not sent to NIM.

The diagnostic remains mapped to the existing `layout_mobile` factor and is excluded from automatic score aggregation. A single clear submenu is not a defect. The proposed additional five-point contribution for a confirmed nested-navigation usability defect remains inactive until a separate rubric/scorer change is approved and regression-tested.
## Readability severity reconciliation

The OCR rubric now distinguishes defect presence from user impact:
- An isolated footer/legal/utility contrast issue is minor.
- Moderate requires a material problem in prominent content or recurrence across at least two distinct prominent sections.
- Severe requires primary content to be substantially unreadable or unusable.
- Repeated descriptions of one underlying footer defect do not count as multiple affected sections.
- A positive cue without its own evidence note, or an unknown-only evidence set, leaves readability uncertain.

The evidence gate reconciles the model's readability severity to this scope-based classification before v25 scoring. This changes no v25 weights, point values, score bands, or other factor thresholds.

## Hero imagery, image quality, and safe interaction verification

Each assessment now emits `image-evidence-review.json` and includes the same evidence in `factor-review-packet.json`:

- Hero candidates are reported separately for desktop and mobile, with rendered area/box, source and alt text, locally generated whole-image and overlapping left/right panel captions for landscape banners, OCR text/coverage, and crop references.
- Desktop/mobile caption overlap is a consistency diagnostic only. It does not treat caption disagreement as proof of a bad hero because responsive art direction and caption-model variance can explain differences.
- Full-resolution local image assets are inventoried with natural/rendered dimensions, upscaling ratios, CV measurements, semantic caption evidence, and separate aesthetic descriptors.
- Technical flags (for example, substantial upscaling or a relative sharpness outlier) are review prompts, not factor severities. Utility glyphs are distinguished from content-image candidates.
- Hero relevance, stock-photo status, composition, and aesthetics remain explicit human-review questions when captions/measurements cannot establish them.
- All image processing remains local. NIM receives text descriptors only; image bytes are never sent.

The workflow also emits `interaction-functional-audit.json` for desktop and mobile:

- Same-origin destinations are checked with bounded HTTP GET probes; external destinations are not probed.
- Only reversible disclosure controls with explicit `aria-expanded`/ `aria-controls` semantics (or native `details/summary`) may be toggled, and the audit attempts to restore their original state.
- Form controls, submissions, payment/purchase flows, destructive actions, ambiguous controls, and external links are never activated.
- Every skipped or unverified control remains visible in the report. Route reachability is not represented as proof of click-handler behavior.
- The audit never assigns interaction severity. The existing evidence gate and scoring eligibility rules remain in force.

These additions improve evidence traceability; they do not change the pinned v25 evaluator, factor weights, severity points, score bands, or thresholds. The nine-site cohort remains paused pending review and validation.
 
## Read-only interaction audit

In addition to the existing non-activating keyboard audit, each run now records desktop and mobile control semantics: accessible names and label associations, focusability, keyboard focus sequence, visible focus indicators, target dimensions, and malformed/missing link references. It only loads the page and traverses focus with Tab. It does not click controls, open menus, submit forms, or trigger purchases/destructive actions. Consequently, it does not claim to prove functional behavior; interaction scoring remains uncertain whenever controls exist until a separately authorized, safe functional test is available.

Image quality and design freshness remain explicitly uncalibrated until the reference labels exist. Their local measurements and six-dimension evidence inventories are retained for human review; no proxy thresholds are converted into severity in this change.


## Factor evidence bridge (text-only fallback)

The runner now builds `factor-evidence-bridge.json`-equivalent structured content inside the evidence packet before NIM assessment. It indexes desktop/mobile hero captions, OCR coverage and rendered geometry; full-resolution asset dimensions, upscaling and local CV observations; rendered image-region measurements; and the safe interaction audit. The text-only prompt requires factor-specific evidence references and separates hero presence/relevance/composition, technical image quality/semantics/aesthetics, and route reachability/actual interaction behavior.

The first-viewport hero CV selector ranks only the visible intersection of candidate CSS backgrounds with the captured viewport. This prevents a larger below-the-fold background from displacing the actual hero and creating an empty crop.

The bridge is evidence organization, not a classifier: it assigns no factor severity and changes no v25 weights, severity points, score bands, or score eligibility. Image-quality calibration remains an explicit gate; the system must not label uncalibrated sharpness proxies as proven blur or aesthetics. Interaction evidence continues to distinguish route probes from actual activated controls, and untested controls remain unverified. The runner writes the safe interaction audit before NIM so the model can cite its results; the workflow reuses that artifact rather than running a duplicate audit.


## Targeted hero, image-quality, and interaction evidence v2

The text-only fallback now carries explicit site-service context into hero review. Desktop and mobile hero captions are retained by region, and caption tokens are compared with service terms extracted from the page's headings and links. This is a transparent lexical evidence cue only: a match supports relevance review, while a mismatch triggers review rather than an automatic negative label. Responsive caption disagreement remains a diagnostic and is not treated as proof of a fragmented hero.

Image review now emits the versioned `image-technical-screen-v1` protocol per content asset:
- Source resolution is compared with rendered CSS pixel dimensions: at most 1.00x is source-adequate; greater than 1.00x through 1.25x is minor upscaling; greater than 1.25x through 1.80x is material; greater than 1.80x is large.
- Source/rendered aspect-ratio delta above 12% is interpreted with the recorded `object-fit`: `cover` is treated as expected cropping, `fill` as a possible geometric distortion requiring review, and unknown fit as insufficient context. No aspect mismatch alone assigns severity.
- Relative sharpness outliers remain review prompts only. There is no universal Laplacian cutoff, and no blur conclusion is made from a single proxy.
- Brightness, saturation, edge density, and other aesthetic descriptors do not determine aesthetic quality.
- Every measurement reports completeness, and no technical flag assigns a v25 factor severity.

This is a provisional technical screening protocol, not yet calibrated for overall image quality. Human-labeled reference assets spanning sharp, mildly soft, visibly blurred, low-resolution/upscaled, distorted, and visually strong examples are still required to validate the criteria and any future quality interpretation. Do not change scoring weights or severity points to compensate for missing labels.

The safe interaction audit now activates a bounded sample of up to eight unique, low-risk same-origin navigation anchors per viewport. It records the actual browser click result and verifies that navigation reaches the expected same-origin path. A navigation guard blocks top-level navigation to external origins during these tests. Forms are never submitted; links with unsafe action language, downloads, new-window targets, external destinations, and ambiguous controls are skipped. Existing reversible disclosure checks remain. Route GET probes and actual click tests are reported separately, and untested controls remain explicitly unverified. The audit still assigns no interaction severity.

These changes only improve evidence collection and interpretation. The pinned v25 evaluator, factor weights, severity points, score bands, and score eligibility rules remain unchanged. The nine-site cohort remains paused pending validation.


## Evidence bridge delivery, asset eligibility, and interaction outcomes

The compact text-only NIM packet now carries `factor_evidence_bridge` as a top-level field, not only as a nested diagnostic. Before every NIM text request, the runner verifies that the exact serialized bridge and complete compact evidence packet are present in the actual prompt. A missing bridge blocks the request. Each request records the bridge schema version and SHA-256 digest, whether the complete bridge was present, and confirmation that no image bytes were included. This applies to each baseline replicate and any conditional retry.

The bridge is explicit for all three factors:
- Hero imagery: desktop/mobile region captions, service-context alignment, panel-composition observations, OCR coverage, and rendered geometry.
- Image quality: only assets with canonical `review_eligible=true` are presented as content-image candidates, with technical measurements and semantic captions. Technical criteria remain provisional and do not independently assign factor severity.
- Interactions: observed browser click and disclosure outcomes are classified separately as `verified_success`, `verified_failure`, `inconclusive_timeout`, or other `inconclusive`. Timeouts are never counted as verified failures.

Image eligibility now has one source of truth: `image_evidence_review.image_quality.assets[].review_eligible`. The human-review packet copies that decision by `asset_id`, records role and exclusion reason, and emits an eligibility reconciliation containing the local/canonical ID sets. An asset missing from the canonical review fails closed as ineligible; it is not reclassified from dimensions by a second independent rule. The factor bridge carries the same per-asset eligibility and eligible/excluded counts.

The interaction factor receives a dedicated NIM assessment object. The runner preserves that per-replicate assessment while attaching the independent functional audit evidence; the evidence gate no longer overwrites the NIM factor choice with the older non-activating DOM inventory. The interaction prompt uses these rules:
- `verified_success`: the tested same-origin browser action reached its expected destination or disclosure state.
- `verified_failure`: the tested action did not reach its expected destination or produce the expected disclosure state.
- `inconclusive_timeout` / `inconclusive`: no conclusion; never count as a failure.
- Untested controls remain unverified. Forms are never submitted.
- `not_applicable` is allowed only when both viewport inventories contain no relevant controls and no functional test was performed.

The NIM severity assessment is still constrained to the existing interaction severity labels and pinned v25 scoring contract. The new evidence path does not change v25 weights, severity points, or score bands. A timeout alone cannot increase severity, and a small tested sample cannot establish that every untested control works.

The Creative Stone rerun remains a single-site validation with three baseline replicates and the existing conditional-retry rule. The nine-site cohort remains paused until the artifacts show successful per-request bridge delivery, reconciled image asset IDs/eligibility, and the three-way interaction outcome classification in every replicate.


## Navigation quality evidence (DOM + OCR)

The reusable assessment now emits `navigation-quality-evidence.json` and includes the same structured evidence in the text-only NIM packet. It compares desktop and mobile navigation using the complete DOM menu tree (including hidden descendants already present in the document), menu-item nesting depth, disclosure semantics, menu bounds/viewport area, touch-control dimensions, computed menu styling, and OCR from the header/navigation crop.

The collector attempts to open at most one explicitly identified navigation disclosure per viewport: only a button inside a navigation/header with `aria-expanded=false` and `aria-controls` is eligible. It records the expanded DOM tree and attempts to restore the original state. Links, forms, and ambiguous controls are not activated. A missing or inconclusive expansion test remains unknown; the collector does not infer that a dynamic menu is flat when its expanded state was not observable.

The diagnostic reports nested menu depth and item counts, menu density, disclosure controls, OCR labels, and descriptive legacy-style candidates (for example gradients, image-based controls, shadows, bevel-like borders, uppercase labels, and repeated full-width items). These are evidence signals, not a dated-design classifier. A single submenu, a preferred color, uppercase text, one shadow, or minimal styling is not automatically poor UX or proof of an old design. NIM is instructed to assess the combination and explain visitor impact, not simply count style choices.

This is a diagnostic evidence addition only. It does not add a scored factor, modify cue-to-factor mapping, change the pinned v25 evaluator, or create automatic points/deductions. Supported issues may inform existing `layout_mobile`, `readability`, or `design_freshness` cues only under their existing evidence and severity rules. The same underlying issue must not be double-counted.
