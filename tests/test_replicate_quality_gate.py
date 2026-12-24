import unittest

from replicate_quality_gate import build_replicate_quality_gate, aggregate_factor_replicates


def rep(number, factors):
    return {"replicate": number, "factors": factors}


def assessed(severity):
    return {"state": "assessed", "severity": severity, "evidence": severity + " evidence"}


def uncertain():
    return {"state": "uncertain", "severity": None, "evidence": "not established"}


class ReplicateQualityGateTests(unittest.TestCase):
    def test_normal_one_level_variation_is_accepted_without_retry(self):
        rows = [rep(1, {"design_freshness": assessed("minor")}),
                rep(2, {"design_freshness": assessed("moderate")}),
                rep(3, {"design_freshness": assessed("minor")})]
        gate = build_replicate_quality_gate(rows)
        self.assertFalse(gate["retry_queued"])
        self.assertEqual(gate["factor_diagnostics"]["design_freshness"]["status"], "normal_variation")

    def test_large_factor_disagreement_queues_one_retry(self):
        rows = [rep(1, {"design_freshness": assessed("none")}),
                rep(2, {"design_freshness": assessed("minor")}),
                rep(3, {"design_freshness": assessed("severe")})]
        gate = build_replicate_quality_gate(rows)
        self.assertEqual(gate["retry_focus_factors"], ["design_freshness"])
        self.assertTrue(gate["retry_queued"])

    def test_single_missing_replicate_queues_retry(self):
        rows = [rep(1, {"hero_imagery": assessed("moderate")}),
                rep(2, {"hero_imagery": uncertain()}),
                rep(3, {"hero_imagery": assessed("minor")})]
        gate = build_replicate_quality_gate(rows)
        self.assertEqual(gate["retry_focus_factors"], ["hero_imagery"])

    def test_repeated_missing_evidence_is_systematic_not_retried(self):
        rows = [rep(i, {"image_quality": uncertain()}) for i in range(1, 4)]
        gate = build_replicate_quality_gate(rows)
        self.assertFalse(gate["retry_queued"])
        self.assertEqual(gate["factor_diagnostics"]["image_quality"]["status"], "systematic_evidence_gap")

    def test_aggregate_uses_mean_and_rounds_ties_toward_more_severe(self):
        rows = [rep(1, {"readability": assessed("none")}),
                rep(2, {"readability": assessed("minor")}),
                rep(3, {"readability": assessed("none")})]
        aggregate = aggregate_factor_replicates(rows)
        factor = aggregate["factors"]["readability"]
        self.assertEqual(factor["severity"], "none")
        self.assertAlmostEqual(factor["replicate_aggregation"]["severity_index_mean"], 1 / 3, places=3)

    def test_exact_mean_tie_rounds_toward_more_severe(self):
        rows = [rep(1, {"readability": assessed("none")}),
                rep(2, {"readability": assessed("minor")})]
        aggregate = aggregate_factor_replicates(rows, baseline_count=2)
        self.assertEqual(aggregate["factors"]["readability"]["severity"], "minor")
        self.assertEqual(aggregate["factor_means"]["readability"]["severity_index_mean"], 0.5)

    def test_retry_result_is_reflected_in_gate_status(self):
        rows = [rep(1, {"hero_imagery": assessed("moderate")}),
                rep(2, {"hero_imagery": uncertain()}),
                rep(3, {"hero_imagery": assessed("minor")}),
                {"replicate": 4, "retry_focus_factors": ["hero_imagery"],
                 "factors": {"hero_imagery": assessed("moderate")}}]
        gate = build_replicate_quality_gate(rows, retry_attempted=True)
        self.assertEqual(gate["factor_diagnostics"]["hero_imagery"]["status"], "retry_resolved")
        self.assertEqual(gate["retry_focus_factors"], ["hero_imagery"])

    def test_fourth_retry_only_contributes_to_flagged_factor(self):
        rows = [
            rep(1, {"design_freshness": assessed("none"), "readability": assessed("minor")}),
            rep(2, {"design_freshness": assessed("minor"), "readability": assessed("minor")}),
            rep(3, {"design_freshness": assessed("severe"), "readability": assessed("minor")}),
            rep(4, {"design_freshness": assessed("moderate"), "readability": assessed("severe")}),
        ]
        aggregate = aggregate_factor_replicates(rows, retry_focus_factors=["design_freshness"])
        self.assertEqual(aggregate["factors"]["design_freshness"]["replicate_aggregation"]["valid_replicates"], [1, 2, 3, 4])
        self.assertEqual(aggregate["factors"]["readability"]["replicate_aggregation"]["valid_replicates"], [1, 2, 3])

    def test_final_gate_reports_evidence_completeness_and_confidence(self):
        rows = [rep(i, {"image_quality": uncertain()}) for i in range(1, 4)]
        gate = build_replicate_quality_gate(rows)
        from replicate_quality_gate import finalize_replicate_quality_gate
        result = finalize_replicate_quality_gate(
            gate, {"factors": {"image_quality": uncertain()}})
        self.assertEqual(result["evidence_completeness"]["status"], "incomplete")
        self.assertEqual(result["confidence"]["level"], "low")
        self.assertFalse(result["evidence_completeness"]["scoring_eligible"])

    def test_missing_after_retry_does_not_become_clean(self):
        rows = [rep(1, {"interactions": assessed("minor")}),
                rep(2, {"interactions": uncertain()}),
                rep(3, {"interactions": assessed("none")}),
                rep(4, {"interactions": uncertain()})]
        aggregate = aggregate_factor_replicates(rows, retry_focus_factors=["interactions"])
        self.assertEqual(aggregate["factors"]["interactions"]["state"], "uncertain")


if __name__ == "__main__":
    unittest.main()
