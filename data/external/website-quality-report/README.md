# Website Quality Report source data

- Source: https://websitequalityreport.com/downloads.php
- Raw public export: `raw/public_dataset.csv`
- Acquisition: downloaded from the publisher's public download page using a Playwright Chromium browser session.
- Dataset scope: point-in-time scan records for public websites; consult the publisher's methodology before interpreting metrics.
- Important limitation: the publisher says the public export removes business names and phone numbers. Website URL and other scan fields may still be present.
- Intended handling: preserve the raw file unchanged. Put all filtering, classification, enrichment, and current-business verification in derived files under `analysis/`; do not overwrite the raw export.
- Interpretation: technical quality metrics are discovery signals, not visual-design labels and not proof that a business is active or that a site is commercially unsuccessful.
- Attribution and context: The Website Quality Report, produced by Trevor Hunter / FOCUS. The publisher describes the report as a point-in-time research dataset and cautions against using it to shame individual businesses or assign blame to vendors.

## Active prospect list

- **Authoritative working list:** `expanded-prospect-review-list.csv` (69 records).
- This 69-site list supersedes the earlier 76-site prospect list for all lead-hunting, outreach, scoring, and downstream processing.
- Do not use the earlier 76-site snapshot as an active prospect list. It is superseded because reachability checks and user-confirmed corrections identified sites that should not remain in the working set.
- The original public export at `raw/public_dataset.csv` remains preserved and unchanged. Audit results, the manual-review queue, and the excluded-sites file are supporting records—not alternate active prospect lists.
- The active list includes Doctor P Plumbing and WBM Services based on the user's independent reachability checks. WBM Services has a `technical_problem_score` of 100 based on the user's report of an HTTPS security/TLS problem. Davis Accounting Firm is excluded pending any future recheck.
