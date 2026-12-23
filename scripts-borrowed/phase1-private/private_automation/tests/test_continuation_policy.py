from __future__ import annotations

import sys
import unittest
import json
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from continuation_policy import process_batch_jobs, queue_branch_for_provider, should_queue_continuation
from queue_generation_batch import enqueue
from run_private_batch import load_provider_job_record, save_continuation_job


class ShouldQueueContinuationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.status = {
            "continuation_eligible": True,
            "status": "failed",
            "successful_candidates": 2,
            "attempts": 12,
            "new_attempts": 12,
        }

    def test_both_providers_can_continue(self) -> None:
        for provider in ("duckai", "chatgpt"):
            with self.subTest(provider=provider):
                self.assertTrue(should_queue_continuation(provider, 0, "failure", False, self.status))

    def test_provider_queue_writes_use_matching_companion_branch(self) -> None:
        self.assertEqual(queue_branch_for_provider("duckai"), "duckai")
        self.assertEqual(queue_branch_for_provider("chatgpt"), "chatgpt")
        self.assertEqual(queue_branch_for_provider("chatgpt-worker"), "chatgpt-worker")
        with self.assertRaises(ValueError):
            queue_branch_for_provider("unknown")

    def test_generation_intake_requires_valid_batch_and_nonempty_rows(self) -> None:
        with self.assertRaises(ValueError):
            enqueue([], "33333333-3333-4333-8333-333333333333")
        with self.assertRaises(ValueError):
            enqueue([{"website": "https://example.test"}], "not-a-uuid")

    def test_generation_intake_deduplicates_websites_case_insensitively(self) -> None:
        rows = [
            {"website": "https://example.test/", "business": "Example", "category": "Service"},
            {"website": "https://EXAMPLE.TEST", "business": "Example duplicate", "category": "Service"},
        ]
        with patch("queue_generation_batch.save_private_batch", return_value=["job-1"]) as save:
            job_ids = enqueue(rows, "33333333-3333-4333-8333-333333333333")
        self.assertEqual(job_ids, ["job-1"])
        self.assertEqual(len(save.call_args.args[0]), 1)

    def test_generation_job_ids_are_stable_for_replayed_batch(self) -> None:
        rows = [
            {"website": "https://one.example/", "business": "One", "category": "Service"},
            {"website": "https://two.example", "business": "Two", "category": "Service"},
        ]
        batch_id = "33333333-3333-4333-8333-333333333333"
        saved = []

        def record_commit(provider, jobs, batch, slug_map, message):
            saved.append((provider, jobs, batch, slug_map, message))

        def fake_git(*args, **_kwargs):
            if args[0] == "show":
                if not saved:
                    raise RuntimeError("Batch not present yet")
                return json.dumps(saved[0][2])
            return "a" * 40

        with (
            patch("run_private_batch.load_provider_slug_map", return_value={}),
            patch("run_private_batch.run_git", side_effect=fake_git),
            patch("run_private_batch.commit_provider_queue_records", side_effect=record_commit),
        ):
            first_ids = enqueue(rows, batch_id)
            second_ids = enqueue(rows, batch_id)

        self.assertEqual(first_ids, second_ids)
        self.assertEqual(len(set(first_ids)), 2)
        self.assertEqual(saved[0][0], "chatgpt-worker")
        self.assertEqual(saved[0][1], saved[1][1])
        self.assertEqual(saved[0][2], saved[1][2])

    def test_parent_job_is_loaded_from_provider_branch_first(self) -> None:
        record = {"job_id": "job-1", "provider": "chatgpt", "result_slug": "example"}
        with patch("run_private_batch.run_git") as run_git:
            run_git.side_effect = ["", '{"job_id":"job-1","provider":"chatgpt","result_slug":"example"}']
            self.assertEqual(load_provider_job_record("chatgpt", "job-1"), record)
        self.assertEqual(run_git.call_args_list[1].args, ("show", "origin/chatgpt:private_automation/queue/jobs/job-1.json"))

    def test_parent_job_lookup_falls_back_to_legacy_main(self) -> None:
        record = {"job_id": "job-1", "provider": "duckai", "result_slug": "example"}
        with patch("run_private_batch.run_git") as run_git:
            run_git.side_effect = ["", RuntimeError("missing on provider branch"), '{"job_id":"job-1","provider":"duckai","result_slug":"example"}']
            self.assertEqual(load_provider_job_record("duckai", "job-1"), record)
        self.assertEqual(run_git.call_args_list[2].args, ("show", "origin/main:private_automation/queue/jobs/job-1.json"))

    def test_parent_job_lookup_rejects_a_record_for_another_provider(self) -> None:
        with patch("run_private_batch.run_git") as run_git:
            run_git.side_effect = ["", '{"job_id":"job-1","provider":"duckai"}', RuntimeError("missing on main")]
            with self.assertRaisesRegex(RuntimeError, "Could not load the private chatgpt job record"):
                load_provider_job_record("chatgpt", "job-1")

    def test_continuation_record_is_saved_to_provider_branch(self) -> None:
        def fake_run_git(*args, **_kwargs):
            if args[0] == "show":
                return '{"existing.test":"existing-test"}'
            if args[0] == "rev-parse":
                return "a" * 40
            return ""

        parent_job = {
            "result_slug": "example-test",
            "row": {"website": "https://example.test"},
        }
        with (
            patch("run_private_batch.ACTIVE_PROVIDER", "chatgpt"),
            patch("run_private_batch.run_git", side_effect=fake_run_git),
            patch("run_private_batch.commit_provider_queue_records") as commit,
        ):
            child_id = save_continuation_job(parent_job, "parent-1", self.status, 1234)

        provider, jobs, batch, slug_map, message = commit.call_args.args
        self.assertEqual(provider, "chatgpt")
        self.assertEqual(jobs[0]["job_id"], child_id)
        self.assertEqual(jobs[0]["provider"], "chatgpt")
        self.assertEqual(jobs[0]["continuation"]["parent_job_id"], "parent-1")
        self.assertEqual(jobs[0]["continuation"]["depth"], 1)
        self.assertEqual(batch["continuation_of"], "parent-1")
        self.assertEqual(slug_map, {"existing.test": "existing-test"})
        self.assertIn("continuation", message)

    def test_second_continuation_carries_attempt_24_and_increases_depth(self) -> None:
        parent_job = {
            "result_slug": "example-test",
            "row": {"website": "https://example.test"},
            "continuation": {"parent_job_id": "parent-1", "depth": 1},
        }
        status = {**self.status, "attempts": 24, "new_attempts": 12}
        with (
            patch("run_private_batch.ACTIVE_PROVIDER", "duckai"),
            patch("run_private_batch.run_git", side_effect=lambda *args, **_kwargs: '{"existing.test":"existing-test"}' if args[0] == "show" else "a" * 40 if args[0] == "rev-parse" else ""),
            patch("run_private_batch.commit_provider_queue_records") as commit,
        ):
            child_id = save_continuation_job(parent_job, "parent-2", status, 456)

        self.assertEqual(commit.call_args.args[1][0]["continuation"]["depth"], 2)
        self.assertEqual(commit.call_args.args[1][0]["continuation"]["attempts"], 24)
        self.assertTrue(child_id)

    def test_rejects_noneligible_workflow_states(self) -> None:
        cases = (
            ("unknown", 0, "failure", False, self.status),
            ("duckai", 2, "failure", False, self.status),
            ("duckai", 0, "success", False, self.status),
            ("duckai", 0, "failure", True, self.status),
            ("duckai", 0, "failure", False, None),
        )
        for args in cases:
            with self.subTest(args=args):
                self.assertFalse(should_queue_continuation(*args))

    def test_requires_explicit_failed_status_and_continuation_marker(self) -> None:
        for key, value in (("status", "passed"), ("continuation_eligible", False)):
            altered = {**self.status, key: value}
            self.assertFalse(should_queue_continuation("duckai", False, "failure", False, altered))

    def test_requires_fewer_than_three_passes_and_exactly_twelve_attempts(self) -> None:
        for key, value in (("successful_candidates", 3), ("successful_candidates", -1), ("attempts", 11), ("attempts", 13), ("attempts", 20), ("attempts", 36), ("new_attempts", 11)):
            altered = {**self.status, key: value}
            with self.subTest(key=key, value=value):
                self.assertFalse(should_queue_continuation("duckai", 0, "failure", False, altered))

    def test_second_continuation_can_follow_failed_24_candidate_batch(self) -> None:
        status = {**self.status, "attempts": 24, "new_attempts": 12}
        self.assertTrue(should_queue_continuation("duckai", 1, "failure", False, status))

    def test_malformed_counts_are_rejected(self) -> None:
        for key, value in (("attempts", "ten"), ("successful_candidates", None)):
            altered = {**self.status, key: value}
            self.assertFalse(should_queue_continuation("duckai", False, "failure", False, altered))

    def test_failed_target_does_not_prevent_later_batch_targets(self) -> None:
        attempted = []

        def process(job_id, _row):
            attempted.append(job_id)
            if job_id == "first":
                raise RuntimeError("first target failed")
            return {"job_id": job_id, "completed": True}

        completed, failures = process_batch_jobs(
            [("first", {}), ("second", {})], process
        )
        self.assertEqual(attempted, ["first", "second"])
        self.assertEqual([item["job_id"] for item in completed], ["second"])
        self.assertEqual([job_id for job_id, _error in failures], ["first"])


if __name__ == "__main__":
    unittest.main()
