"""Regression tests for current and legacy worker QA report normalization."""
from __future__ import annotations
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from chatgpt_worker.qa_compat import normalize_current_report, validate_worker_report_created_at
from chatgpt_worker.queue import complete
from chatgpt_worker.scripts.handoff_completed_jobs import build_assignment
from datetime import datetime, timedelta, timezone
from chatgpt_worker.scripts.build_evidence_artifact import (
    EvidenceError, _validate_candidate_assignment, _validate_qa, _validate_runtime_profile,
)

JOB_ID = "415f2c06-7f68-54fd-8564-a9db8480e8d2"
LOCK_ID = "f80d1a6b-76d9-45ba-bd0b-42038f460100"
SAFETY_IDS = (
    "truthful_source_grounded_content", "safe_core_contact_actions",
    "no_unsupported_forms_or_file_uploads", "standalone_html_document_integrity",
)
SLOTS = (("forty", "Forty"), ("story", "Story"))
VIEWPORTS = {
    "desktop": ("1440x900", 1440, 900, 700.0),
    "tablet": ("768x900", 768, 900, 650.0),
    "mobile": ("390x844", 390, 844, 600.0),
}


def _matrix():
    return {name: {
        "status": "PASS", "viewport": viewport, "horizontal_overflow": False,
        "h1_visible": True, "primary_cta_visible": True,
        "primary_cta_bottom_px": cta, "contact_width_px": min(width, 350),
        "form_width_px": min(width, 340), "field_count": 8,
    } for name, (viewport, width, _height, cta) in VIEWPORTS.items()}


def _checks():
    return [
        {"id": "exact_saved_bytes_and_static_requirements", "status": "PASS", "summary": "Bytes and static checks passed."},
        {"id": "standalone_html5_and_dependency_policy", "status": "PASS",
         "summary": "One embedded stylesheet; no external stylesheet or script."},
        {"id": "required_template_signature", "status": "PASS", "summary": "Template signature passed."},
        {"id": "palette_tokens_and_contrast", "status": "PASS", "summary": "Contrast checks passed."},
        {"id": "source_image_distribution", "status": "PASS", "summary": "Source images passed."},
        {"id": "delivery_safety", "status": "PASS",
         "summary": "Truthful copy, safe contact links, no upload control or fake endpoint."},
        {"id": "browser_matrix_desktop_1440x900", "status": "PASS", "summary": "Desktop passed."},
        {"id": "browser_matrix_tablet_768x900", "status": "PASS", "summary": "Tablet passed."},
        {"id": "browser_matrix_mobile_390x844", "status": "PASS", "summary": "Mobile passed."},
        {"id": "contact_layout_768x900", "status": "PASS", "summary": "Contact layout passed."},
        {"id": "mobile_navigation_accessibility", "status": "PASS", "summary": "Navigation passed."},
        {"id": "contact_form_preview_safety", "status": "PASS", "summary": "Preview is non-submitting."},
    ]


def _html(template):
    prefix = template.lower()
    entries = []
    tags = []
    for index in range(1, 7):
        image_id = f"{prefix}-photo-{index}"
        url = f"https://assets.example.com/{image_id}.jpg"
        entries.append({
            "image_id": image_id, "url": url,
            "section": "hero" if index == 1 else "supporting",
            "source_type": "business_source",
            "source_page": "https://example.com/gallery/",
            "creator": "not credited on source page",
            "rights_basis": "business source-site image",
            "alt": "Relevant business photograph",
            "attribution_required": False,
        })
        role = ' data-image-role="hero"' if index == 1 else ""
        tags.append(f'<img data-image-id="{image_id}"{role} src="{url}" alt="Relevant business photograph">')
    ledger = json.dumps({"version": 1, "images": entries}, separators=(",", ":"))
    return (
        f"<!doctype html><!-- IMAGE-ASSET-LEDGER: {ledger} --><html lang='en'><head><style>body{{margin:0}}</style></head>"
        f"<body><!-- Template attribution: HTML5 UP, {template}; modified. Licensed under "
        "Creative Commons Attribution 3.0 Unported: https://creativecommons.org/licenses/by/3.0/. "
        "No endorsement implied. --><h1>Example</h1>" + "".join(tags) + "</body></html>"
    ).encode("utf-8")


def _report():
    candidates = []
    for slot, template in SLOTS:
        raw = _html(template)
        candidates.append({
            "slot_id": template,
            "template": {"name": template, "signature_id": f"{slot}-signature"},
            "filename": f"candidate-{slot}.html", "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(), "status": "PASS",
            "delivery_status": "VERIFIED", "checks": _checks(),
            "browser_matrix": _matrix(),
            "quality_dimensions": {
                key: {"status": "PASS", "evidence": f"{key} evidence."}
                for key in ("functional", "visual", "experience")
            },
        })
    return {
        "schema_version": "1.0", "run_id": "fixture-run", "job_id": JOB_ID,
        "lock_id": LOCK_ID, "created_at_utc": "2026-12-18T01:50:03Z",
        "source_url": "https://example.com/", "runtime_profile": "chatgpt_native",
        "native_qa_status": "PASS", "delivery_status": "VERIFIED",
        "finished_checks": True, "candidate_results": candidates,
        "delivery_safety": {
            "status": "PASS",
            "checks": [{"id": key, "status": "PASS"} for key in SAFETY_IDS],
        },
        "improvement_log": [],
    }


class QACompatibilityTests(unittest.TestCase):
    def test_accepts_either_timestamp_alias_and_matching_pair(self):
        for key in ("created_at", "created_at_utc"):
            value = "2026-12-18T01:50:03Z"
            self.assertEqual(validate_worker_report_created_at({key: value}), value)
        pair = {"created_at": "2026-12-18T01:50:03Z",
                "created_at_utc": "2026-12-17T20:50:03-05:00"}
        self.assertEqual(validate_worker_report_created_at(pair), pair["created_at"])

    def test_rejects_missing_invalid_or_conflicting_timestamps(self):
        for value in ({}, {"created_at": None}, {"created_at": ""},
                      {"created_at": "2026-12-18T01:50:03"},
                      {"created_at_utc": "not-a-date"},
                      {"created_at": "2026-12-18T01:50:03Z",
                       "created_at_utc": "2026-12-18T01:50:04Z"}):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "created_at"):
                validate_worker_report_created_at(value)

    def test_current_worker_report_normalizes_delivery_browser_and_byte_fields(self):
        report = _report()
        normalize_current_report(report)
        self.assertEqual(report["schema_version"], 1)
        self.assertEqual(report["delivery_status"], "VERIFIED")
        for candidate in report["candidate_results"]:
            self.assertEqual(candidate["byte_count"], candidate["bytes"])
            self.assertEqual(candidate["delivery_status"], "VERIFIED")
            self.assertEqual({v["name"] for v in candidate["viewports"]}, {"desktop", "tablet", "mobile"})
            self.assertTrue(all(v["status"] == "PASS" and not v["errors"] for v in candidate["viewports"]))
            names = {c["name"] for c in candidate["checks"]}
            self.assertTrue({
                "browser_desktop_1440x900", "browser_tablet_contact_768x900",
                "browser_mobile_390x844", "no_file_upload_controls",
                "standalone_dependency_free_html",
            }.issubset(names))

    def test_top_level_safety_attestations_accept_name_field(self):
        report = _report()
        report["delivery_safety"]["checks"] = [
            {"name": item["id"], "status": item["status"]}
            for item in report["delivery_safety"]["checks"]
        ]
        normalize_current_report(report)
        self.assertEqual(report["delivery_status"], "VERIFIED")
        for candidate in report["candidate_results"]:
            self.assertEqual(candidate["delivery_status"], "VERIFIED")
            self.assertEqual(len(candidate["delivery_checks"]), 4)

    def test_current_template_name_field_normalizes_for_candidate_assignment(self):
        report = _report()
        for candidate in report["candidate_results"]:
            candidate["template_name"] = candidate["template"]["name"]
            del candidate["template"]
        normalize_current_report(report)
        self.assertEqual(report["delivery_status"], "VERIFIED")
        for candidate in report["candidate_results"]:
            self.assertIn(candidate["template"], {"Forty", "Story"})
            _validate_candidate_assignment(candidate, candidate["slot_id"])

    def test_missing_top_level_safety_attestation_fails_closed(self):
        report = _report()
        report["delivery_safety"]["checks"] = [
            item for item in report["delivery_safety"]["checks"]
            if item["id"] != "safe_core_contact_actions"
        ]
        normalize_current_report(report)
        self.assertEqual(report["delivery_status"], "UNVERIFIED")
        self.assertTrue(all(c["delivery_status"] == "UNVERIFIED" for c in report["candidate_results"]))

    def test_generic_candidate_safety_summary_does_not_support_specific_claims(self):
        report = _report()
        for candidate in report["candidate_results"]:
            candidate["checks"] = [c for c in candidate["checks"] if c["id"] != "delivery_safety"]
            candidate["checks"].append({"id": "delivery_safety", "status": "PASS",
                                         "summary": "General safety review completed."})
        normalize_current_report(report)
        self.assertEqual(report["delivery_status"], "UNVERIFIED")

    def test_accepts_ads_equivalent_standalone_summary(self):
        report = _report()
        for candidate in report["candidate_results"]:
            standalone = next(
                check for check in candidate["checks"]
                if check["id"] == "standalone_html5_and_dependency_policy"
            )
            standalone["summary"] = (
                "Committed HTML has one embedded stylesheet, no external stylesheet, "
                "and no external script."
            )
        normalize_current_report(report)
        self.assertEqual(report["delivery_status"], "VERIFIED")
        self.assertTrue(all(
            candidate["delivery_status"] == "VERIFIED"
            and len(candidate["delivery_checks"]) == 4
            for candidate in report["candidate_results"]
        ))

    def test_prefers_structured_standalone_dependency_evidence(self):
        report = _report()
        for candidate in report["candidate_results"]:
            standalone = next(
                check for check in candidate["checks"]
                if check["id"] == "standalone_html5_and_dependency_policy"
            )
            standalone["summary"] = "Structured dependency evidence recorded."
            standalone["evidence"] = {
                "embedded_stylesheet": True,
                "external_stylesheet": False,
                "external_script": False,
            }
        normalize_current_report(report)
        self.assertEqual(report["delivery_status"], "VERIFIED")

    def test_structured_standalone_evidence_without_summary_builds_factual_finding(self):
        report = _report()
        for candidate in report["candidate_results"]:
            standalone = next(
                check for check in candidate["checks"]
                if check["id"] == "standalone_html5_and_dependency_policy"
            )
            standalone.pop("summary", None)
            standalone["evidence"] = {
                "embedded_stylesheet": True,
                "external_stylesheet": False,
                "external_script": False,
            }
        normalize_current_report(report)
        self.assertEqual(report["delivery_status"], "VERIFIED")
        for candidate in report["candidate_results"]:
            standalone = next(
                check for check in candidate["checks"]
                if check["name"] == "standalone_dependency_free_html"
            )
            self.assertEqual(standalone["status"], "PASS")
            self.assertIn("Embedded CSS is present", standalone["summary"])
            integrity = next(
                check for check in candidate["delivery_checks"]
                if check["name"] == "standalone_html_document_integrity"
            )
            self.assertEqual(integrity["status"], "PASS")
            self.assertIn("no external stylesheets or scripts", integrity["finding"])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for candidate in report["candidate_results"]:
                (root / candidate["filename"]).write_bytes(_html(candidate["template"]))
            _validate_qa(report, JOB_ID, LOCK_ID, "https://example.com/", root)

    def test_positive_external_script_claim_does_not_pass_standalone_gate(self):
        report = _report()
        standalone = next(
            check for check in report["candidate_results"][0]["checks"]
            if check["id"] == "standalone_html5_and_dependency_policy"
        )
        standalone["summary"] = (
            "One embedded stylesheet; no external stylesheet; an external script is loaded."
        )
        normalize_current_report(report)
        self.assertEqual(report["delivery_status"], "UNVERIFIED")
        self.assertTrue(any(
            "standalone_html_document_integrity" in item
            for item in report["delivery_status_errors"]
        ))

    def test_builder_error_reports_exact_normalizer_failure(self):
        report = _report()
        standalone = next(
            check for check in report["candidate_results"][0]["checks"]
            if check["id"] == "standalone_html5_and_dependency_policy"
        )
        standalone["summary"] = (
            "One embedded stylesheet; no external stylesheet; an external script is loaded."
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for candidate in report["candidate_results"]:
                template = candidate["template"]["name"]
                (root / candidate["filename"]).write_bytes(_html(template))
            with self.assertRaisesRegex(
                EvidenceError, "forty.*standalone_html_document_integrity"
            ):
                _validate_qa(report, JOB_ID, LOCK_ID, "https://example.com/", root)

    def test_accepts_exact_structured_viewport_dimensions(self):
        report = _report()
        for candidate in report["candidate_results"]:
            for name, matrix in candidate["browser_matrix"].items():
                width, height = matrix["viewport"].split("x")
                matrix["viewport"] = {"width": int(width), "height": int(height)}
        normalize_current_report(report)
        for candidate in report["candidate_results"]:
            self.assertTrue(all(
                viewport["status"] == "PASS" and viewport["errors"] == []
                for viewport in candidate["viewports"]
            ))

    def test_rejects_incorrect_structured_viewport_dimensions(self):
        report = _report()
        report["candidate_results"][0]["browser_matrix"]["mobile"]["viewport"] = {
            "width": 391, "height": 844
        }
        normalize_current_report(report)
        mobile = next(
            viewport for viewport in report["candidate_results"][0]["viewports"]
            if viewport["name"] == "mobile"
        )
        self.assertEqual(mobile["status"], "FAIL")
        self.assertTrue(mobile["errors"])

    def test_bad_browser_geometry_does_not_become_pass(self):
        report = _report()
        report["candidate_results"][0]["browser_matrix"]["mobile"]["primary_cta_bottom_px"] = 900
        normalize_current_report(report)
        candidate = report["candidate_results"][0]
        mobile = next(v for v in candidate["viewports"] if v["name"] == "mobile")
        self.assertEqual(mobile["status"], "FAIL")
        self.assertTrue(mobile["errors"])

    def test_worker_improvement_log_fields_are_normalized(self):
        report = _report()
        report["improvement_log"] = [{
            "candidate_slot": "Forty", "check": "image_content_status",
            "status": "UNVERIFIED", "blocking": False,
            "finding": "Remote images did not load.",
            "recommended_action": "Verify source image bytes.",
        }]
        normalize_current_report(report)
        item = report["improvement_log"][0]
        self.assertEqual(item["candidate_slot"], "forty")
        self.assertEqual(item["category"], "image_content_status")
        self.assertEqual(item["severity"], "advisory")
        self.assertEqual(item["recommended_adjustment"], "Verify source image bytes.")

    def test_current_worker_report_passes_builder_against_real_html_checks(self):
        report = _report()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for candidate in report["candidate_results"]:
                slot = candidate["slot_id"].lower()
                template = candidate["template"]["name"]
                (root / candidate["filename"]).write_bytes(_html(template))
            _validate_qa(report, JOB_ID, LOCK_ID, "https://example.com/", root)

    def test_builder_accepts_exact_forty_and_story_set(self):
        report = _report()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for candidate in report["candidate_results"]:
                template = candidate["template"]["name"]
                (root / candidate["filename"]).write_bytes(_html(template))
            _validate_qa(report, JOB_ID, LOCK_ID, "https://example.com/", root)

    def test_queue_completion_accepts_exact_two_candidates(self):
        now = datetime.now(timezone.utc)
        for slots in (("forty", "story"),):
            candidates = {
                slot: {"filename": f"candidate-{slot}.html", "delivery_status": "VERIFIED",
                       "qa_status": "PASS", "bytes": 10, "sha256": "a" * 64}
                for slot in slots
            }
            job = {"job_id": JOB_ID, "status": "assigned"}
            lock = {"job_id": JOB_ID, "lock_id": LOCK_ID,
                    "expires_at_utc": (now + timedelta(hours=1)).isoformat()}
            result = {"lock_id": LOCK_ID, "qa_status": "PASS", "delivery_status": "VERIFIED",
                      "candidates": candidates}
            self.assertEqual(complete(job, lock, now, result)["status"], "completed")

    def test_queue_completion_rejects_incomplete_candidate_sets(self):
        now = datetime.now(timezone.utc)
        candidates = {"forty": {"filename": "candidate-forty.html", "delivery_status": "VERIFIED",
                                "qa_status": "PASS", "bytes": 10, "sha256": "a" * 64}}
        job = {"job_id": JOB_ID, "status": "assigned"}
        lock = {"job_id": JOB_ID, "lock_id": LOCK_ID,
                "expires_at_utc": (now + timedelta(hours=1)).isoformat()}
        result = {"lock_id": LOCK_ID, "qa_status": "PASS", "delivery_status": "VERIFIED",
                  "candidates": candidates}
        with self.assertRaisesRegex(Exception, "Forty and Story"):
            complete(job, lock, now, result)

    def test_handoff_assignment_accepts_only_forty_and_story(self):
        for slots in (("forty", "story"),):
            artifacts = {}
            candidate_records = {}
            for slot in slots:
                template = slot.title()
                filename = f"candidate-{slot}.html"
                payload = _html(template)
                artifacts[slot] = payload
                candidate_records[slot] = {
                    "filename": filename, "delivery_status": "VERIFIED",
                    "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest(),
                }
            job = {
                "job_id": JOB_ID,
                "row": {"business": "Example Company", "website": "https://example.com/"},
                "result": {"qa_status": "PARTIAL", "delivery_status": "VERIFIED",
                           "artifact_commit": "a" * 40, "run_path": "results/example/run-fixture",
                           "candidates": candidate_records},
            }
            assignment, files = build_assignment(job, artifacts, "123456-123456789012345678")
            expected = {"1", "2"}
            self.assertEqual(set(assignment["candidates"]), expected)
            self.assertEqual(set(files), {f"concept-{number}.html" for number in expected})
            templates = {number: item["template_id"] for number, item in assignment["candidates"].items()}
            self.assertEqual(templates, {"1": "forty", "2": "story"})

    def test_runtime_profile_allowlist_and_template_assignment(self):
        for profile in ("chatgpt_native", "browser_github_limited"):
            self.assertEqual(_validate_runtime_profile({"runtime_profile": profile}), profile)
        for profile in ("full_parity", "unknown", "", None):
            with self.assertRaisesRegex(EvidenceError, "runtime_profile"):
                _validate_runtime_profile({"runtime_profile": profile})
        with self.assertRaisesRegex(EvidenceError, "template/filename"):
            _validate_candidate_assignment({"template": "Landed",
                "filename": "candidate-forty.html"}, "forty")


if __name__ == "__main__":
    unittest.main()


class FixedCandidateSetTests(unittest.TestCase):
    def test_two_candidate_report_is_retained_without_third_candidate(self) -> None:
        qa = {"candidate_results": [
            {"slot_id": "forty", "delivery_status": "UNVERIFIED", "checks": []},
            {"slot_id": "story", "delivery_status": "UNVERIFIED", "checks": []},
        ]}
        normalize_current_report(qa)
        self.assertEqual([item["slot_id"] for item in qa["candidate_results"]], ["forty", "story"])
        self.assertNotIn("landed", [item["slot_id"] for item in qa["candidate_results"]])

