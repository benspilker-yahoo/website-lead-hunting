import json
import tempfile
import unittest
from pathlib import Path
from historical_screenshot_reconciliation import build_inventory


class HistoricalScreenshotReconciliationTests(unittest.TestCase):
    def fixture(self, root):
        root = Path(root)
        ledger = root / "candidate.jsonl"
        ledger.write_text(json.dumps({
            "candidate_id": "direct-example-1",
            "business_name": "Example",
            "canonical_url": "https://example.test",
            "source_run_key": "49769461997",
            "review_workflow_run_id": "49778044455",
            "captured_at_utc": "2026-12-16T11:25:46+00:00",
            "source_ledger": "scores/NIM_SCORING_MASTER.csv",
            "source_ledger_branch": "git-chatgpt",
            "source_ledger_blob_sha": "abc",
            "screenshots": {
                "desktop": {"path": "screenshots/old-desktop.png"},
                "mobile": {"path": "screenshots/old-mobile.png"}
            },
            "historical_cross_checks": {
                "chatgpt_high_medium_visual_review": {
                    "visual_verdict": "high", "visual_score": 100,
                    "major_issues": "mobile clipping",
                    "recommended_redesign_focus": "replace dated decorative treatments"
                }
            }
        }) + "\\n", encoding="utf-8")
        return ledger

    def test_missing_historical_images_are_explicit_and_never_substituted(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ledger = self.fixture(root)
            current = root / "current"
            (current / "screenshots").mkdir(parents=True)
            (current / "screenshots" / "desktop.png").write_bytes(b"desktop-current")
            (current / "screenshots" / "mobile.png").write_bytes(b"mobile-current")
            result = build_inventory(
                ledger, root / "historical", current,
                {"screenshots": {"desktop": "screenshots/desktop.png",
                                 "mobile": "screenshots/mobile.png"}}
            )
            self.assertEqual(result["comparison_status"], "blocked_missing_historical_or_current_images")
            self.assertEqual(result["viewport_pairs"]["desktop"]["status"], "historical_screenshot_missing")
            self.assertIsNone(result["viewport_pairs"]["desktop"]["historical_sha256"])
            self.assertEqual(result["historical_provenance"]["capture_run_id"], "49769461997")
            self.assertEqual(result["historical_provenance"]["review_workflow_run_id"], "49778044455")
            self.assertFalse(result["scoring_mutation"])

    def test_matching_historical_and_current_pairs_are_hash_verified(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ledger = self.fixture(root)
            old = root / "historical" / "screenshots"
            new = root / "current" / "screenshots"
            old.mkdir(parents=True)
            new.mkdir(parents=True)
            for name, data in (("old-desktop.png", b"d"), ("old-mobile.png", b"m"),
                               ("desktop.png", b"d2"), ("mobile.png", b"m2")):
                (old if name.startswith("old-") else new).joinpath(name).write_bytes(data)
            result = build_inventory(
                ledger, root / "historical", root / "current",
                {"screenshots": {"desktop": "screenshots/desktop.png",
                                 "mobile": "screenshots/mobile.png"}}
            )
            self.assertEqual(result["comparison_status"], "ready")
            self.assertEqual(result["viewport_pairs"]["mobile"]["status"], "ready_for_visual_comparison")
            self.assertFalse(result["viewport_pairs"]["mobile"]["byte_identical"])

    def test_path_traversal_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ledger = self.fixture(root)
            data = json.loads(ledger.read_text())
            data["screenshots"]["desktop"]["path"] = "../outside.png"
            ledger.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                build_inventory(ledger, root / "historical", root / "current")


if __name__ == "__main__":
    unittest.main()
