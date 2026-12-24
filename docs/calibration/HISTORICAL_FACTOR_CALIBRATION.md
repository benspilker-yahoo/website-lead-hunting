# Historical factor calibration

## Contract

This layer compares new evidence-derived factor severities against historical
factor-point targets. It is diagnostic and does not fit or modify the production
scorer.

- The v25 evaluator's own severity-to-points maps are imported at runtime from the
  pinned evaluator checkout. No duplicate or locally tuned weights are introduced.
- Historical per-replicate factor points are retained separately from averages,
  final scores, adjustments, and each site's aggregation policy.
- New factor predictions are produced only for assessed factors with recognized
  severities. Uncertain, missing, or not-applicable factors are withheld, never
  converted to zero.
- Comparison is paired by site and replicate number. The current workflow reports
  factor-level exact agreement, mean absolute point error, and signed error for the
  current site's replicates only.
- Before comparing a factor, the tool checks whether its historical point values
  are represented by the pinned v25 severity map. Out-of-map targets are flagged
  and excluded, never remapped to a convenient severity or forced into agreement.
  This is important for factors whose historical point scale differs from v25.
- A deterministic 25% site-held-out partition is recorded for future multi-site
  calibration. The single-site workflow does not claim held-out performance. A
  batch of independently assessed held-out sites is required before generalization
  can be measured.
- Historical score aggregation is preserved as metadata. The tool never replaces
  highest-valid-replicate policies with an arithmetic mean.

## Data provenance and privacy

The minimized historical reference contains 122 complete rows from
benspilker-yahoo/website-lead-hunting-operations:scores/SCORING_MASTER.csv,
source file blob 33267a55caa8750427801c8eb077aaabd41484cb on branch git-chatgpt. It contains public
business identity/site URLs, historical replicate factor points and scores,
aggregation metadata, outcomes, and provenance. Contact names, email addresses,
phone numbers, and lead-contact fields are excluded.

Rows with retry-needed status or no factor targets are not imputed. Creative
Stone and Woodwork is absent from this complete factor-target export and remains
an unresolved historical-label gap. Initial inspection found historical point
values outside the pinned v25 severity maps for design freshness and interactions,
and a special hero-imagery value that needs the original audit override to compare.
The report exposes these mapping-compatibility gaps explicitly.

## Run

The assessment workflow invokes the comparison after generating report.json. It
compares only that assessment's replicates with its matching historical record;
the 122-site dataset is the historical reference base, not 122 newly assessed
sites. Cross-site held-out metrics require multiple paired assessment reports and
are intentionally not inferred from a single Lawson report:

    python tools/historical_factor_calibration.py \
      --ledger data/historical-factor-ledger-v1.jsonl \
      --report website-ocr-artifacts/report.json \
      --output website-ocr-artifacts/historical-factor-calibration.json \
      --evaluator-root evaluator-v25

For an unscored run, the report still identifies historical targets and compares
factor predictions wherever evidence is sufficient. Blocked factors are listed
with evidence and excluded from agreement denominators. No aggregate score is
manufactured.

## Interpretation

Use residuals to locate where evidence interpretation differs from historical
factor scoring. Correct evidence collection, cue interpretation, or factor
evidence gates. Do not tune factor weights, severity-point maps, score
thresholds, or aggregation policy to improve agreement. Evaluate authorized
evidence-layer changes on sites excluded from the reference partition.
