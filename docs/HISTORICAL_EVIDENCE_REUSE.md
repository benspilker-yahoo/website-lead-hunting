# Historical evidence is calibration-only

Historical assessment records are never injected into a current website's factor
assessment, replicate, evidence-coverage gate, or v25 score.

For every site—including a previously assessed site—the production scoring path
uses only evidence captured or measured during the current run. If any required
factor is not evidence-eligible, the score remains withheld. Historical factor
points must never fill an uncertain factor, turn an evidence gap into a clean
finding, or alter current evidence.

Historical records are retained exclusively for offline calibration and
validation:

- Compare current evidence-derived v25 factor points with historical per-replicate
  points when a normalized domain match exists.
- Use historical rows to measure factor-map compatibility and cross-site
  calibration behavior.
- Prefer complete, provenance-backed NIM scoring-master records over incomplete
  legacy standard-ledger rows for the same domain.
- Preserve source blob SHAs, run identifiers, replicate-level points, and
  historical aggregation metadata.
- Never recompute historical scores or use historical labels as proof of current
  site quality.
- For a new domain with no historical match, still run the full current-evidence
  assessment; report no site-specific historical comparison while retaining
  dataset-level calibration diagnostics.

The historical comparison is a separate artifact produced after the current
assessment report is finalized. It must not rewrite report.json, summary.md,
replicate factors, eligibility, or the score.

The local image evidence pipeline likewise must remain independent of historical
site records. Images are fetched and analyzed locally; image bytes are never sent
to NIM.
