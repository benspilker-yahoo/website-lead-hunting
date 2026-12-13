from __future__ import annotations

import unittest
import contextlib
import io
import json
import tempfile
from pathlib import Path
from datetime import datetime, timezone

from tools.dispatch_legacy_chatgpt_recoveries import (
    capture_retry_bypasses_rate_gate,
    process,
)


class CaptureRetryRateGateTests(unittest.TestCase):
    def test_capture_failure_without_assessment_can_retry_immediately(self):
        candidate = {
            "last_capture_failure_run_id": "49061038254",
            "last_capture_failure_at": "2026-12-13T03:21:55Z",
        }

        self.assertTrue(capture_retry_bypasses_rate_gate(candidate))

    def test_capture_failure_after_prior_assessment_failure_can_retry_immediately(self):
        candidate = {
            "last_capture_failure_run_id": "49061038254",
            "last_capture_failure_at": "2026-12-13T03:21:55Z",
            "last_assessment_failure_run_id": "49030000000",
            "last_assessment_failure_at": "2026-12-12T21:00:00Z",
        }

        self.assertTrue(capture_retry_bypasses_rate_gate(candidate))

    def test_hourly_gate_remains_after_a_later_chatgpt_failure(self):
        candidate = {
            "last_capture_failure_run_id": "49061038254",
            "last_capture_failure_at": "2026-12-13T03:21:55Z",
            "last_assessment_failure_run_id": "49062000000",
            "last_assessment_failure_at": "2026-12-13T03:30:00Z",
        }

        self.assertFalse(capture_retry_bypasses_rate_gate(candidate))

    def test_hourly_gate_remains_for_equal_or_ambiguous_failure_times(self):
        equal_times = {
            "last_capture_failure_run_id": "49061038254",
            "last_capture_failure_at": "2026-12-13T03:21:55Z",
            "last_assessment_failure_run_id": "49062000000",
            "last_assessment_failure_at": "2026-12-13T03:21:55Z",
        }
        ambiguous = {
            "last_capture_failure_run_id": "49061038254",
            "last_assessment_failure_run_id": "49062000000",
        }

        self.assertFalse(capture_retry_bypasses_rate_gate(equal_times))
        self.assertFalse(capture_retry_bypasses_rate_gate(ambiguous))

    def test_hourly_gate_remains_without_a_capture_failure(self):
        candidate = {
            "last_assessment_failure_run_id": "49062000000",
            "last_assessment_failure_at": "2026-12-13T03:30:00Z",
        }

        self.assertFalse(capture_retry_bypasses_rate_gate(candidate))

    def test_process_bypasses_closed_gate_for_first_queued_capture_failure(self):
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with tempfile.TemporaryDirectory() as directory:
            repo_root = Path(directory) / "repo"
            queue_path = repo_root / "runs" / "legacy" / "queue.json"
            queue_path.parent.mkdir(parents=True)
            queue_path.write_text(json.dumps({
                "queue_key": "test-queue",
                "rate_limit_hours": 1,
                "last_dispatched_at": now,
                "entries": [
                    {
                        "business_name": "First queued capture retry",
                        "candidate_id": "capture-retry",
                        "website_url": "https://example.com",
                        "status": "queued",
                        "last_capture_failure_run_id": "123",
                        "last_capture_failure_at": now,
                    },
                    {
                        "business_name": "Second queued candidate",
                        "candidate_id": "second-candidate",
                        "website_url": "https://example.org",
                        "status": "queued",
                    },
                ],
            }), encoding="utf-8")

            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                dispatched = process(queue_path, "owner/repo", "git-chatgpt", "", dry_run=True)

        self.assertTrue(dispatched)
        self.assertIn("Hourly rate gate bypassed for First queued capture retry", output.getvalue())
        self.assertIn("Would dispatch First queued capture retry", output.getvalue())

    def test_process_keeps_gate_for_later_chatgpt_failure(self):
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with tempfile.TemporaryDirectory() as directory:
            repo_root = Path(directory) / "repo"
            queue_path = repo_root / "runs" / "legacy" / "queue.json"
            queue_path.parent.mkdir(parents=True)
            queue_path.write_text(json.dumps({
                "queue_key": "test-queue",
                "rate_limit_hours": 1,
                "last_dispatched_at": now,
                "entries": [{
                    "business_name": "Provider retry",
                    "candidate_id": "provider-retry",
                    "website_url": "https://example.com",
                    "status": "queued",
                    "last_capture_failure_run_id": "123",
                    "last_capture_failure_at": "2026-12-12T20:00:00Z",
                    "last_assessment_failure_run_id": "456",
                    "last_assessment_failure_at": now,
                }],
            }), encoding="utf-8")

            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                dispatched = process(queue_path, "owner/repo", "git-chatgpt", "", dry_run=True)

        self.assertFalse(dispatched)
        self.assertIn("Rate gate closed until", output.getvalue())


if __name__ == "__main__":
    unittest.main()
