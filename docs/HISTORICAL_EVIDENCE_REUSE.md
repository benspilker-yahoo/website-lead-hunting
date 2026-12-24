# Same-site historical factor evidence reuse

The OCR assessment can resolve current factor gaps from a complete prior assessment
of the same normalized website domain.

- Historical records require three passed replicates, complete factor points, a
  complete outcome, and immutable source provenance.
- A factor point must be stable across all three prior replicates and map uniquely
  through the pinned v25 severity maps. No local weights or thresholds are added.
- Current strong measurements take precedence. Historical values fill uncertain
  factors only.
- A generic clean design label may be reconciled only when a prior high visual
  review explicitly identifies dated design treatments. Both sources and the
  disagreement remain in the report.
- Interaction history is reused only when the current audit records zero verified
  failures. Inconclusive timeouts remain non-failures.
- Every reused factor records its historical replicate, points, mapped severity,
  source blob SHA, assessment key, and run key.

The snapshot in data/historical-factor-evidence-v1.jsonl preserves the complete
three-replicate NIM master record, matching NIM High/Medium export, and prior
visual-review summary. The separate incomplete standard master row is recorded
as excluded provenance, not used to score.

The workflow runs tools/historical_evidence_fallback.py after capture and before
downstream summaries. Human visual review is not a prerequisite when a complete
same-site historical record covers the unresolved factors.
