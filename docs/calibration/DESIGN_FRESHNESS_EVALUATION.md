# Design freshness evidence evaluation

## Purpose

The OCR/DOM/CV path now evaluates design freshness from six independent evidence
dimensions without sending screenshots or image bytes to NIM and without changing
v25 factor weights, point maps, score thresholds, or aggregation.

The collector is descriptive. It supplies measured evidence to the text-only
evaluator; it does not assign age or a score from raw CSS counts.

## Six dimensions

1. Visual hierarchy and composition: heading/body scale, section geometry,
   image placement, and visible content grouping.
2. Typography: computed font families, sizes, weights, line heights, letter
   spacing, text transforms, and heading/body relationships.
3. Component consistency: repeated control and section style signatures,
   including background, border, radius, shadow, and padding.
4. Layout conventions: grid/flex/positioning descriptions, widths, spacing,
   document geometry, and desktop/mobile overflow.
5. Color and visual consistency: computed foreground/background/border palette,
   contrast samples, and gradient/image background treatments.
6. Contemporary presentation patterns: the combined behavior of hierarchy,
   components, composition, and responsive layout—not the presence of one
   framework or CSS technique.

Each viewport includes a measured style profile with distributions and counts.
The evaluator is instructed to cite the exact viewport, named page area, and
measured properties when identifying either a dated pattern or affirmative
modern evidence.

## Decision safeguards

- Plain links, simple controls, serif fonts, low CSS diversity, gradients,
  grid/flex use, or any single color are not automatically dated or modern.
- The runner no longer converts plain navigation links and unstyled sections
  into automatic dated-design YES answers. These are neutral measurements for
  contextual interpretation.
- A dated-design finding must describe a concrete pattern that materially
  weakens the presentation. Independent patterns must be distinguished from
  repeated measurements of the same pattern.
- A clean/zero finding requires affirmative modern evidence: at least three
  distinct modern-evidence cues, evidence across at least two named areas, and
  usable measurements in at least four of the six dimensions. Every cue must
  cite Area: and Measurement: in its evidence note.
- Insufficient dimensions, missing measurements, or unsupported aesthetic
  claims remain uncertain. They are not converted to clean.
- Existing severity-to-points mapping, factor weights, total score thresholds,
  and aggregation policy are unchanged.

## Validation

The isolated Design freshness evidence tests workflow compiles the assessment
path and tests evidence collection, positive/negative evidence gates, and the
rule that ungrounded CSS simplicity cannot become a dated-design finding.


## HTTP/HTTPS and TLS transport health

Every direct website assessment independently probes both HTTP and HTTPS for the requested host/path. Each protocol is retried after failure. The report preserves tested URLs, response status, redirect chain, final URL/scheme, server metadata, and per-attempt error category/type/detail.

Classifications distinguish `https_reachable`, `https_downgraded_to_http`, `tls_error`, `http_only_https_unavailable`, and `transport_unverified`. A timeout, DNS issue, or single failed attempt is not treated as proof of HTTP-only or a TLS error. This is diagnostic evidence only; scoring weights, factor points, thresholds, and aggregation remain unchanged. Response bodies are not retained.
