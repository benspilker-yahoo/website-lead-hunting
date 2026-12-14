# ChatGPT lead-hunting dashboard

The public `website-lead-hunting` Actions workflow builds this private report on the `git-chatgpt` branch of `website-lead-hunting-operations` at `observability/chatgpt/index.html`. It uses the existing `PRIVATE_RESULTS_TOKEN` secret for the matching private repository only.

The workflow refreshes on manual dispatch, after a campaign/config CSV update, after changes to the dashboard builder/workflow, and after the listed lead-hunt and assessment workflows complete. It does not currently have a scheduled hourly trigger. The output includes a self-contained HTML report, a JSON snapshot, and CSV exports for category-city progress, lead-hunt batch timing, provider visual assessments, and assessment-workflow failures.

The assessment table starts from private candidate ledgers and `CHATGPT_VISUAL_REVIEW_BATCH.json` records, then joins provider replicate score records. It shows failed and retry-needed candidates even when no valid replicate was saved. Missing replicate slots are kept distinct from the candidate's execution and retry state. Workflow-level planning, artifact-download, review-job, or merge failures are written under `runs/_assessment_workflow_failures/` and included in a separate dashboard table.

The campaign headline excludes checkpoints identified as E2E/test/pilot fixtures and prioritizes active or paused production campaigns. It shows the checkpoint timestamp and marks data at least 24 hours old as stale. Provider-specific score aggregation remains authoritative in the scoring records; displayed replicate means are descriptive.

The campaign checkpoint supplies the category rows and city snapshot. Category rows retain their source index, including duplicate labels. A query with a final ledger status counts as processed; failed queries remain separately visible with their reason. Batch durations use query-ledger timestamps, which remain available after public Actions artifacts expire.

Download `observability/chatgpt/index.html` from the private operations branch and open it locally. GitHub's file viewer displays HTML source instead of running the report as a private website.
