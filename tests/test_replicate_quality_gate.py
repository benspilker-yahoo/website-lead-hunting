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

    def test_severity_disagreement_alone_does_not_queue_retry(self):
        rows = [rep(1, {"design_freshness": assessed("none")}),
                rep(2, {"design_freshness": assessed("minor")}),
                rep(3, {"design_freshness": assessed("severe")})]
        gate = build_replicate_quality_gate(rows, retry_evidence_available={"design_freshness": True})
        self.assertEqual(gate["retry_focus_factors"], [])
        self.assertFalse(gate["retry_queued"])
        self.assertEqual(gate["factor_diagnostics"]["design_freshness"]["status"], "normal_variation")

    def test_single_missing_replicate_queues_retry(self):
        rows = [rep(1, {"hero_imagery": assessed("moderate")}),
                rep(2, {"hero_imagery": uncertain()}),
                rep(3, {"hero_imagery": assessed("minor")})]
        gate = build_replicate_quality_gate(rows, retry_evidence_available={"hero_imagery": True})
        self.assertEqual(gate["retry_focus_factors"], ["hero_imagery"])

    def test_single_missing_result_without_supporting_evidence_is_not_retried(self):
        rows = [rep(1, {"hero_imagery": assessed("moderate")}),
                rep(2, {"hero_imagery": uncertain()}),
                rep(3, {"hero_imagery": assessed("minor")})]
        gate = build_replicate_quality_gate(rows, retry_evidence_available={"hero_imagery": False})
        self.assertFalse(gate["retry_queued"])
        self.assertEqual(gate["factor_diagnostics"]["hero_imagery"]["status"], "insufficient_replicate_evidence")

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
        gate = build_replicate_quality_gate(rows, retry_attempted=True,
                                            retry_evidence_available={"hero_imagery": True})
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

    def test_factorwise_complete_means_do_not_replace_three_complete_replicates(self):
        from replicate_quality_gate import finalize_replicate_quality_gate
        core = {
            "hero_imagery": assessed("none"),
            "design_freshness": assessed("minor"),
            "readability": assessed("none"),
            "layout_mobile": assessed("minor"),
            "broken_images": assessed("none"),
        }
        first = dict(core)
        first["design_freshness"] = uncertain()
        second = dict(core)
        third = dict(core)
        third["hero_imagery"] = uncertain()
        retry = {
            "replicate": 4,
            "retry_focus_factors": ["design_freshness", "hero_imagery"],
            "factors": {
                "design_freshness": assessed("minor"),
                "hero_imagery": assessed("none"),
            },
        }
        rows = [rep(1, first), rep(2, second), rep(3, third), retry]
        aggregate = aggregate_factor_replicates(
            rows, retry_focus_factors=["design_freshness", "hero_imagery"])
        gate = build_replicate_quality_gate(
            rows, retry_attempted=True,
            retry_evidence_available={"design_freshness": True, "hero_imagery": True})
        result = finalize_replicate_quality_gate(gate, aggregate)
        coverage = result["evidence_completeness"]["whole_replicate_completeness"]
        self.assertEqual(coverage["complete_baseline_replicate_count"], 1)
        self.assertEqual(coverage["required_complete_baseline_replicates"], 3)
        self.assertFalse(coverage["conditional_retry_counts_as_baseline"])
        self.assertFalse(result["evidence_completeness"]["scoring_eligible"])

    def test_complete_fourth_replicate_replaces_incomplete_baseline_slot(self):
        core = {
            "hero_imagery": assessed("minor"),
            "design_freshness": assessed("minor"),
            "readability": assessed("none"),
            "layout_mobile": assessed("moderate"),
            "broken_images": assessed("none"),
        }
        first = dict(core)
        failed = dict(core)
        failed["hero_imagery"] = uncertain()
        third = dict(core)
        replacement = dict(core)
        rows = [rep(1, first), rep(2, failed), rep(3, third),
                {"replicate": 4, "replicate_type": "conditional_quality_retry", "factors": replacement}]
        aggregate = aggregate_factor_replicates(rows)
        self.assertEqual(aggregate["replicates_included"], [1, 3, 4])
        coverage = aggregate["replicate_coverage"]
        self.assertEqual(coverage["complete_baseline_replicate_count"], 3)
        self.assertEqual(coverage["replaced_incomplete_replicate_ids"], [2])
        self.assertEqual(coverage["replacement_replicate_ids"], [4])
        self.assertTrue(coverage["scoring_eligible"])

    def test_optional_gaps_do_not_make_required_evidence_incomplete(self):
        from replicate_quality_gate import finalize_replicate_quality_gate
        factors = {
            "hero_imagery": assessed("none"),
            "design_freshness": assessed("minor"),
            "readability": assessed("none"),
            "layout_mobile": assessed("moderate"),
            "broken_images": assessed("none"),
            "image_quality": uncertain(),
            "interactions": uncertain(),
        }
        rows = [rep(i, factors) for i in range(1, 4)]
        gate = build_replicate_quality_gate(rows)
        aggregate = aggregate_factor_replicates(rows)
        result = finalize_replicate_quality_gate(gate, aggregate)
        completeness = result["evidence_completeness"]
        self.assertEqual(completeness["status"], "complete")
        self.assertEqual(completeness["required_factor_count"], 5)
        self.assertEqual(completeness["assessed_required_factors"], [
            "hero_imagery", "design_freshness", "readability", "layout_mobile", "broken_images"
        ])
        self.assertEqual(completeness["optional_factor_count"], 2)
        self.assertEqual(completeness["optional_unassessed_factors"], ["image_quality", "interactions"])
        self.assertTrue(completeness["scoring_eligible"])

    def test_missing_required_factor_keeps_evidence_incomplete(self):
        from replicate_quality_gate import finalize_replicate_quality_gate
        factors = {
            "hero_imagery": assessed("none"),
            "design_freshness": assessed("minor"),
            "readability": assessed("none"),
            "layout_mobile": uncertain(),
            "broken_images": assessed("none"),
            "image_quality": uncertain(),
            "interactions": uncertain(),
        }
        gate = build_replicate_quality_gate([rep(i, factors) for i in range(1, 4)])
        result = finalize_replicate_quality_gate(gate, {"factors": factors})
        completeness = result["evidence_completeness"]
        self.assertEqual(completeness["status"], "incomplete")
        self.assertEqual(completeness["unresolved_factors"], ["layout_mobile"])
        self.assertFalse(completeness["scoring_eligible"])

    def test_missing_after_retry_does_not_become_clean(self):
        rows = [rep(1, {"interactions": assessed("minor")}),
                rep(2, {"interactions": uncertain()}),
                rep(3, {"interactions": assessed("none")}),
                rep(4, {"interactions": uncertain()})]
        aggregate = aggregate_factor_replicates(rows, retry_focus_factors=["interactions"])
        self.assertEqual(aggregate["factors"]["interactions"]["state"], "uncertain")


if __name__ == "__main__":
    unittest.main()
