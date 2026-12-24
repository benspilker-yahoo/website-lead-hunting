import unittest
from http_tls_health import classify_transport_results, select_capture_url, apply_critical_transport_override

def probe(reachable=False, category=None, stable=False, final_scheme=None):
    return {"reachable": reachable, "error_category": category, "stable_failure": stable,
        "failure_categories_observed": [category] * (2 if stable else 1) if category else [],
        "final_scheme": final_scheme}

class HttpTlsHealthTests(unittest.TestCase):
    def test_https_success(self):
        result = classify_transport_results(probe(True, final_scheme="http"), probe(True, final_scheme="https"))
        self.assertEqual(result["status"], "https_reachable")
    def test_http_only_confirmed_after_stable_https_failure(self):
        result = classify_transport_results(probe(True, final_scheme="http"), probe(False, "connection_refused", True))
        self.assertEqual(result["status"], "http_only_https_unavailable")
        self.assertTrue(result["http_only_confirmed"])
    def test_certificate_failure_is_tls_error(self):
        result = classify_transport_results(probe(True, final_scheme="http"), probe(False, "tls_certificate_error", True))
        self.assertEqual(result["status"], "tls_error")
        self.assertTrue(result["tls_error_confirmed"])
    def test_transient_failure_is_unverified(self):
        result = classify_transport_results(probe(True, final_scheme="http"), probe(False, "timeout", False))
        self.assertEqual(result["status"], "transport_unverified")
    def test_repeated_timeout_is_not_proof_of_http_only(self):
        result = classify_transport_results(probe(True, final_scheme="http"), probe(False, "timeout", True))
        self.assertEqual(result["status"], "transport_unverified")
    def test_https_redirect_downgrade_is_explicit(self):
        result = classify_transport_results(probe(True, final_scheme="http"), probe(True, final_scheme="http"))
        self.assertEqual(result["status"], "https_downgraded_to_http")
    def test_capture_falls_back_to_http_when_https_is_unavailable(self):
        health = {"classification": {"https_reachable": False, "http_reachable": True},
                  "tested_urls": {"http": "http://example.test/"}}
        self.assertEqual(select_capture_url("https://example.test/", health), "http://example.test/")
    def test_capture_keeps_https_when_it_is_reachable(self):
        health = {"classification": {"https_reachable": True, "http_reachable": True},
                  "tested_urls": {"http": "http://example.test/"}}
        self.assertEqual(select_capture_url("https://example.test/", health), "https://example.test/")

    def test_http_only_overrides_even_withheld_normal_score_to_100(self):
        normal = {"score": None, "score_status": "withheld_insufficient_evidence",
                  "partial_score": 42.5, "blocked_factors": ["image_quality"]}
        result = apply_critical_transport_override(normal, {
            "status": "http_only_https_unavailable", "http_only_confirmed": True})
        self.assertEqual(result["score"], 100)
        self.assertEqual(result["score_status"], "critical_transport_failure_override")
        self.assertIsNone(result["pre_override_score"])
        self.assertEqual(result["partial_score"], 42.5)
        self.assertTrue(result["critical_transport_override"]["applied"])

    def test_tls_error_overrides_low_normal_score_to_100(self):
        result = apply_critical_transport_override({"score": 58, "score_status": "eligible"}, {
            "status": "tls_error", "tls_error_confirmed": True})
        self.assertEqual(result["score"], 100)
        self.assertEqual(result["pre_override_score"], 58)
        self.assertEqual(result["critical_transport_override"]["reason"], "confirmed_tls_error")

    def test_no_override_for_downgrade_or_unverified_transport(self):
        for classification in (
            {"status": "https_downgraded_to_http"},
            {"status": "transport_unverified"},
            {"status": "https_reachable"},
        ):
            result = apply_critical_transport_override({"score": 62}, classification)
            self.assertEqual(result["score"], 62)
            self.assertFalse(result["critical_transport_override"]["applied"])

if __name__ == "__main__":
    unittest.main()
