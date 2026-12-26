from __future__ import annotations

import unittest
from pathlib import Path


class FocusedFactorRecheckRetryContractTests(unittest.TestCase):
    def test_malformed_or_incomplete_focused_responses_are_retried_boundedly(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "tools/run_website_ocr_assessment.py").read_text(encoding="utf-8")
        self.assertIn("for focused_attempt in range(3):", source)
        self.assertIn('request_kind="focused_required_factor_evidence"', source)
        self.assertIn("review.parse_json_object(", source)
        self.assertIn("focused_errors.append(error)", source)
        self.assertIn('"retry_errors":focused_errors', source)
        self.assertIn('"status":"retrying" if focused_attempt<2 else "failed"', source)
        self.assertIn('"attempts":min(3,len(focused_errors)+1)', source)

    def test_retry_does_not_weaken_evidence_or_scoring_contract(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "tools/run_website_ocr_assessment.py").read_text(encoding="utf-8")
        scoring = (root / "tools/evidence_aware_scoring.py").read_text(encoding="utf-8")
        self.assertIn('"Area:" in note and "Measurement:" in note', source)
        self.assertIn("design_freshness", scoring)
        self.assertIn("no_affirmative_modern_design_evidence", scoring)
        self.assertIn("REQUIRED_FACTORS", scoring)


if __name__ == "__main__":
    unittest.main()
