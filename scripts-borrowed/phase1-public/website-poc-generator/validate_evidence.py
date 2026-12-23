#!/usr/bin/env python3
"""Validate a Website POC evidence package and its cross-record invariants.

Usage: python validate_evidence.py <website-poc-output-root>

The JSON Schema checks record shape when `jsonschema` is installed. This script
always checks the file, digest, candidate, QA, review, and ledger relationships
that JSON Schema cannot express across separate files.
"""
from __future__ import annotations

import hashlib
from html.parser import HTMLParser
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from typing import Any

from validate_candidates import DocumentCheck, has_valid_contact_send_cta


RECORD_TYPES = {
    "renderer_preflight", "run", "source_facts", "generation_context", "candidate_inputs",
    "qa_result", "repairs", "image_review", "visual_review",
    "final_status", "candidate_ledger",
}
REQUIRED_CANDIDATE_FILES = {
    "candidate-inputs.json": "candidate_inputs",
    "static-qa.json": "qa_result",
    "browser-qa.json": "qa_result",
    "repairs.json": "repairs",
    "image-review.json": "image_review",
    "visual-review.json": "visual_review",
    "final-status.json": "final_status",
}
SCORE_WEIGHTS = {
    "first_screen_impact": 20,
    "business_specificity": 20,
    "typography_hierarchy": 15,
    "image_composition": 15,
    "section_rhythm_spacing": 15,
    "mobile_experience": 10,
    "conversion_clarity": 5,
}
MINIMUM_SKILL_STATIC_CHECKS = {
    "ids_unique", "fragment_links_resolve", "contact_form_matches_source",
    "contact_form_send_cta_present", "no_file_upload_controls",
}
SCHEMA_DEFINITIONS = {
    "renderer_preflight": "renderer_preflight",
    "run": "run",
    "source_facts": "source_facts",
    "generation_context": "generation_context",
    "candidate_inputs": "candidate_inputs",
    "qa_result": "qa",
    "repairs": "repairs",
    "image_review": "image_review",
    "visual_review": "visual_review",
    "final_status": "final_status",
    "candidate_ledger": "candidate_ledger",
}
PASS_STATES = {"PASS"}




class DistributedImageInventory(HTMLParser):
    """Static inventory of distinct photos and their hero/supporting sections."""
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, str, bool]] = []
        self.images: list[tuple[str, str, bool]] = []
        self.styles: list[str] = []
        self.in_style = False
        self.section_count = 0

    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        attrs = {k.lower(): (v or "") for k, v in attrs_list}
        parent_section, parent_hero = self.stack[-1][1:] if self.stack else ("document", False)
        marker = f"{attrs.get('id', '')} {attrs.get('class', '')} {attrs.get('role', '')}".strip().lower()
        hero = parent_hero or bool(re.search(r"\b(hero|banner|masthead|splash|intro|top)\b", marker))
        section = parent_section
        if tag in {"section", "article"}:
            self.section_count += 1
            section = f"{tag}-{self.section_count}:{marker}"
        elif re.search(r"\b(section|one|two|services|service-area|gallery|projects|portfolio|about|process|features|testimonials|team|faq|contact)\b", marker):
            self.section_count += 1
            section = f"block-{self.section_count}:{marker}"
        self.stack.append((tag, section, hero))
        if tag == "style":
            self.in_style = True
        if tag in {"img", "source"}:
            for key in ("src", "srcset"):
                raw = attrs.get(key, "").strip()
                if raw:
                    for item in raw.split(","):
                        url = item.strip().split()[0] if item.strip() else ""
                        if url:
                            self.images.append((url, section, hero))
        for match in re.finditer(r"url\(\s*['\"]?([^'\")]+)", attrs.get("style", ""), re.I):
            self.images.append((match.group(1).strip(), section, hero))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break
        if tag == "style":
            self.in_style = False

    def handle_data(self, data: str) -> None:
        if self.in_style:
            self.styles.append(data)

    def finish_css(self) -> None:
        css = "\n".join(self.styles)
        pattern = re.compile(r"([^{}]+)\{[^{}]*?background(?:-image)?\s*:[^{}]*?url\(\s*['\"]?([^'\")]+)", re.I | re.S)
        for selector, url in pattern.findall(css):
            hero = bool(re.search(r"hero|banner|masthead|splash|intro", selector, re.I))
            key = re.sub(r"[^a-z0-9_-]+", "-", selector.strip().lower())[:100] or "css-section"
            self.images.append((url.strip(), key, hero))

    def qualifying(self) -> list[tuple[str, str, bool]]:
        rejected = re.compile(r"(?:\.svg(?:[?#]|$)|(?:^|[/_.-])(?:sprite|favicon|logo|icon|placeholder|avatar|blank|spacer)(?:[/_.-]|$))", re.I)
        result = []
        seen = set()
        for raw, section, hero in self.images:
            url = raw.strip().strip("'\"")
            if not url or url.startswith(("data:", "#", "javascript:")) or rejected.search(url):
                continue
            parts = urlsplit(url)
            if parts.scheme not in {"http", "https"} or not parts.netloc or parts.path.lower().endswith((".svg", ".gif")):
                continue
            canonical = urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, "", ""))
            if canonical in seen:
                continue
            seen.add(canonical)
            result.append((canonical, section, hero))
        return result


class Audit:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.records: list[tuple[Path, dict[str, Any]]] = []

    def error(self, message: str) -> None:
        self.errors.append(message)

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def load_records(self) -> None:
        evidence = self.root / "evidence"
        if not evidence.is_dir():
            self.error("Missing evidence/ directory")
            return
        for path in sorted(evidence.rglob("*.json")):
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                self.error(f"{self.rel(path)}: invalid or unreadable JSON: {exc}")
                continue
            if isinstance(value, dict) and value.get("record_type") in RECORD_TYPES:
                self.records.append((path, value))

    def rel(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.root).as_posix()
        except ValueError:
            return str(path)

    def resolve_record_path(self, value: Any, label: str, must_exist: bool = True) -> Path | None:
        if not isinstance(value, str) or not value.strip():
            self.error(f"{label}: expected a non-empty relative path")
            return None
        p = Path(value)
        if p.is_absolute():
            self.error(f"{label}: path must be relative to output root: {value}")
            return None
        target = (self.root / p).resolve()
        try:
            target.relative_to(self.root)
        except ValueError:
            self.error(f"{label}: path escapes output root: {value}")
            return None
        if must_exist and not target.is_file():
            self.error(f"{label}: referenced file does not exist: {value}")
            return None
        return target

    def check_json_schema(self) -> None:
        schema_path = Path(__file__).with_name("evidence.schema.json")
        try:
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            self.error(f"Cannot load evidence schema: {exc}")
            return
        try:
            from jsonschema import Draft202012Validator  # type: ignore[import-not-found]
        except ImportError:
            self.warn("jsonschema is unavailable; per-record JSON Schema checks are UNVERIFIED")
            return
        # Validate each record against its named definition while retaining the
        # root `$defs` context so nested local references (for example the
        # design-score item schema) resolve correctly.
        for path, record in self.records:
            definition = SCHEMA_DEFINITIONS.get(str(record.get("record_type")))
            if definition is None:
                self.error(f"{self.rel(path)}: no JSON Schema definition for record_type {record.get('record_type')!r}")
                continue
            record_schema = {
                "$schema": schema["$schema"],
                "$defs": schema["$defs"],
                "$ref": f"#/$defs/{definition}",
            }
            validator = Draft202012Validator(record_schema)
            issues = sorted(validator.iter_errors(record), key=lambda e: list(e.absolute_path))
            for issue in issues:
                where = ".".join(map(str, issue.absolute_path)) or "$"
                self.error(f"{self.rel(path)}:{where}: {issue.message}")

    def validate_design_scorecard(self, path: Path, scorecard: Any, review_status: Any) -> None:
        label = self.rel(path)
        if not isinstance(scorecard, dict):
            self.error(f"{label}: skill visual review is missing design_scorecard")
            return
        if scorecard.get("is_advisory") is not True:
            self.error(f"{label}: design scorecard must be explicitly advisory")
        not_scored = scorecard.get("not_scored")
        if not isinstance(not_scored, bool):
            self.error(f"{label}: design_scorecard.not_scored must be boolean")
            return
        if review_status in {"BLOCKED", "UNVERIFIED"} and not_scored is not True:
            self.error(f"{label}: an unverified/blocked visual review must use not_scored=true")
        if review_status == "PASS" and not_scored is not False:
            self.error(f"{label}: a passing visual review must contain a scored design scorecard")
        scores = scorecard.get("scores")
        if not isinstance(scores, dict):
            self.error(f"{label}: design_scorecard.scores must be an object")
            return
        if set(scores) != set(SCORE_WEIGHTS):
            self.error(f"{label}: design_scorecard.scores must contain exactly the seven canonical criterion keys")
        if not_scored:
            if scorecard.get("weighted_total") is not None:
                self.error(f"{label}: unscored design_scorecard.weighted_total must be null")
        points = 0.0
        for key, weight in SCORE_WEIGHTS.items():
            entry = scores.get(key)
            if not isinstance(entry, dict):
                self.error(f"{label}: missing score {key}")
                continue
            score = entry.get("score")
            if entry.get("weight") != weight:
                self.error(f"{label}: {key}.weight must be {weight}")
            if not isinstance(entry.get("finding"), str) or not entry["finding"].strip():
                self.error(f"{label}: {key}.finding must be nonempty")
            if not_scored:
                if score is not None:
                    self.error(f"{label}: unscored {key}.score must be null")
            elif not isinstance(score, (int, float)) or isinstance(score, bool) or not 0 <= score <= 5:
                self.error(f"{label}: {key}.score must be from 0 to 5")
            else:
                points += weight * score / 5
        if not not_scored:
            total = scorecard.get("weighted_total")
            if not isinstance(total, (int, float)) or isinstance(total, bool) or abs(total - points) > 0.02:
                self.error(f"{label}: weighted_total does not match component scores ({points:.2f})")

    def records_of(self, record_type: str) -> list[tuple[Path, dict[str, Any]]]:
        return [(p, r) for p, r in self.records if r.get("record_type") == record_type]

    def evidence_paths_exist(self, value: Any, label: str) -> None:
        if isinstance(value, list):
            for i, item in enumerate(value):
                self.evidence_paths_exist(item, f"{label}[{i}]")
            return
        if not isinstance(value, str) or not value:
            return
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", value):
            return
        self.resolve_record_path(value, label)

    def inspect_path_fields(self, value: Any, label: str) -> None:
        """Resolve evidence and deliverable paths without mistaking URLs for files."""
        if isinstance(value, dict):
            for key, child in value.items():
                key_label = f"{label}.{key}"
                if key in {"path", "html_path", "output_html_path", "evidence_path", "source_facts_path", "generation_context_path"}:
                    if isinstance(child, str) and not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", child):
                        self.resolve_record_path(child, key_label)
                elif key == "evidence_paths":
                    self.evidence_paths_exist(child, key_label)
                else:
                    self.inspect_path_fields(child, key_label)
        elif isinstance(value, list):
            for i, child in enumerate(value):
                self.inspect_path_fields(child, f"{label}[{i}]")

    @staticmethod
    def digest(path: Path) -> str:
        h = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()

    def validate_contact_form_alignment(
        self,
        qa_path: Path,
        qa_record: dict[str, Any],
        inputs_path: Path,
        inputs_record: dict[str, Any],
        html_path: Path,
    ) -> None:
        """Cross-check source form observation, saved markup, and QA statuses."""
        requirements = inputs_record.get("contact_and_form_requirements")
        requirements = requirements if isinstance(requirements, dict) else {}
        source_status = requirements.get("source_contact_form_status")
        if source_status not in {"PRESENT", "ABSENT", "UNVERIFIED"}:
            self.error(
                f"{self.rel(inputs_path)}: contact_and_form_requirements.source_contact_form_status "
                "must be PRESENT, ABSENT, or UNVERIFIED"
            )
            return
        try:
            parser = DocumentCheck()
            parser.feed(html_path.read_text(encoding="utf-8"))
            parser.close()
        except (OSError, UnicodeError, ValueError) as exc:
            self.error(f"{self.rel(html_path)}: cannot inspect contact markup: {exc}")
            return

        has_form = parser.tags["form"] > 0
        has_fields = parser.contact_fields > 0
        has_file_uploads = parser.file_upload_controls > 0
        has_upload_options = has_file_uploads or bool(parser.upload_option_issues)
        has_send = has_valid_contact_send_cta(parser)
        omissions = requirements.get("unidentifiable_controls", [])
        omission_records_valid = isinstance(omissions, list)
        if not omission_records_valid:
            self.error(f"{self.rel(inputs_path)}: unidentifiable_controls must be an array")
            omissions = []
        for index, omission in enumerate(omissions):
            label = f"{self.rel(inputs_path)}.contact_and_form_requirements.unidentifiable_controls[{index}]"
            if not isinstance(omission, dict):
                self.error(f"{label}: expected an object")
                omission_records_valid = False
                continue
            if not isinstance(omission.get("source_position"), str) or not omission["source_position"].strip():
                self.error(f"{label}.source_position: required source position is missing")
                omission_records_valid = False
            if not isinstance(omission.get("evidence"), str) or not omission["evidence"].strip():
                self.error(f"{label}.evidence: required evidence locator/path is missing")
                omission_records_valid = False
            if omission.get("reason") != "OMITTED_UNIDENTIFIABLE":
                self.error(f"{label}.reason: must be OMITTED_UNIDENTIFIABLE")
                omission_records_valid = False
        if omissions:
            if requirements.get("identifiable_fields_preserved") is not True:
                self.error(f"{self.rel(inputs_path)}: documented omissions require identifiable_fields_preserved=true")
                omission_records_valid = False
        policy_exclusions = requirements.get("policy_excluded_controls", [])
        if not isinstance(policy_exclusions, list):
            self.error(f"{self.rel(inputs_path)}: policy_excluded_controls must be an array")
            policy_exclusions = []
        for index, exclusion in enumerate(policy_exclusions):
            label = f"{self.rel(inputs_path)}.contact_and_form_requirements.policy_excluded_controls[{index}]"
            if not isinstance(exclusion, dict):
                self.error(f"{label}: expected an object")
                continue
            if not isinstance(exclusion.get("source_position"), str) or not exclusion["source_position"].strip():
                self.error(f"{label}.source_position: required source position is missing")
            if not isinstance(exclusion.get("evidence"), str) or not exclusion["evidence"].strip():
                self.error(f"{label}.evidence: required evidence locator/path is missing")
            if exclusion.get("reason") != "POLICY_NO_FILE_UPLOAD":
                self.error(f"{label}.reason: must be POLICY_NO_FILE_UPLOAD")
        if policy_exclusions or omissions:
            if requirements.get("identifiable_fields_preserved") is not True:
                self.error(f"{self.rel(inputs_path)}: documented omissions require identifiable_fields_preserved=true")
            if requirements.get("exact_full_form_parity") is not False:
                self.error(f"{self.rel(inputs_path)}: documented omissions require exact_full_form_parity=false")
        if has_upload_options:
            self.error(
                f"{self.rel(html_path)}: file upload options and controls are prohibited in POC candidates"
            )
        unresolved_field = requirements.get("unresolved_field")
        if (
            isinstance(unresolved_field, dict)
            and unresolved_field.get("reproduced") is False
            and not omissions
        ):
            self.error(
                f"{self.rel(inputs_path)}: unresolved source form control must be documented in "
                "unidentifiable_controls with source position, evidence, and OMITTED_UNIDENTIFIABLE"
            )
        if source_status == "PRESENT":
            matches_source = (
                has_form and not has_upload_options
                and (has_fields or (bool(omissions or policy_exclusions) and omission_records_valid))
            )
            expected_form_status = "PASS" if matches_source else "FAIL"
            disclosure = " ".join(" ".join(parser.contact_text).lower().split())
            has_disclosure = "nothing is sent or stored" in disclosure
            expected_send_status = "PASS" if has_send and has_disclosure else "FAIL"
        elif source_status == "ABSENT":
            matches_source = not has_form and not has_fields
            expected_form_status = "PASS" if matches_source else "FAIL"
            expected_send_status = "NOT_REQUIRED"
        else:
            # Unknown source behavior never authorizes inventing a contact form.
            matches_source = not has_form and not has_fields
            expected_form_status = "UNVERIFIED"
            expected_send_status = "UNVERIFIED"
            if not matches_source:
                self.error(
                    f"{self.rel(html_path)}: contains a form/contact fields while the source form is UNVERIFIED"
                )

        checks = {
            item.get("id"): item
            for item in qa_record.get("checks", [])
            if isinstance(item, dict)
        }
        expected = {
            "contact_form_matches_source": expected_form_status,
            "contact_form_send_cta_present": expected_send_status,
            "no_file_upload_controls": "FAIL" if has_upload_options else "PASS",
        }
        for check_id, expected_status in expected.items():
            check = checks.get(check_id)
            if not isinstance(check, dict):
                self.error(f"{self.rel(qa_path)}: missing required check {check_id!r}")
            elif check.get("status") != expected_status:
                self.error(
                    f"{self.rel(qa_path)}: {check_id} must be {expected_status} for "
                    f"source_contact_form_status={source_status}, found {check.get('status')!r}"
                )

    def validate_image_distribution(self, html_path: Path, label: str) -> None:
        try:
            source = html_path.read_text(encoding="utf-8-sig")
            inventory = DistributedImageInventory()
            inventory.feed(source)
            inventory.close()
            inventory.finish_css()
            images = inventory.qualifying()
            hero = {url for url, _section, is_hero in images if is_hero}
            support = {(url, section) for url, section, is_hero in images if not is_hero and section != "document"}
            support_sections = {section for _url, section in support}
            support_urls = {url for url, _section in support}
            if len(images) < 3 or not hero or len(support_urls) < 2 or len(support_sections) < 2:
                self.error(
                    f"{label}: distributed-image release gate failed; found {len(images)} distinct qualifying photo URL(s), "
                    f"{len(hero)} in hero, {len(support_urls)} in supporting content across {len(support_sections)} supporting section(s); "
                    "requires at least 3 distinct photos, including a hero photo and 2 supporting photos across 2 separate sections."
                )
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            self.error(f"{label}: could not validate distributed photographic imagery: {exc}")

    def validate(self) -> None:
        self.load_records()
        self.check_json_schema()
        runs = self.records_of("run")
        if len(runs) != 1:
            self.error(f"Expected exactly one run record; found {len(runs)}")
            return
        run_path, run = runs[0]
        run_id = run.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            self.error(f"{self.rel(run_path)}: missing run_id")
        preflights = self.records_of("renderer_preflight")
        if run.get("execution_mode") == "skill" and len(preflights) != 1:
            self.error(f"skill run requires exactly one renderer_preflight record; found {len(preflights)}")
        elif run.get("execution_mode") == "skill" and preflights:
            preflight_path, preflight = preflights[0]
            if preflight.get("run_id") != run_id:
                self.error(f"{self.rel(preflight_path)}: run_id differs from run.json")
            if run.get("status") == "PASS":
                for key in ("exact_saved_bytes_rendered", "pixels_inspectable_by_assistant", "screenshot_saved"):
                    if preflight.get(key) != "PASS":
                        self.error(f"{self.rel(preflight_path)}: run PASS requires {key}=PASS")
                expected_viewports = {"desktop": (1440, 900), "mobile": (390, 844)}
                for viewport, (width, height) in expected_viewports.items():
                    evidence = preflight.get("viewports", {}).get(viewport, {})
                    if (evidence.get("width"), evidence.get("height")) != (width, height):
                        self.error(f"{self.rel(preflight_path)}: run PASS requires observed {viewport} viewport {width}x{height}")
        for path, record in self.records:
            if record is run:
                continue
            if record.get("run_id") != run_id:
                self.error(f"{self.rel(path)}: run_id does not match evidence/run.json")
        for record_type, label in (("source_facts", "source-facts"), ("generation_context", "generation-context"), ("candidate_ledger", "candidate-ledger")):
            matches = self.records_of(record_type)
            if len(matches) != 1:
                self.error(f"Expected exactly one {label} record; found {len(matches)}")
        if run.get("evidence_index"):
            self.resolve_record_path(run.get("evidence_index"), "run evidence_index")
            if run.get("execution_mode") == "skill" and run.get("evidence_index") != "evidence/index.md":
                self.error("evidence/run.json: skill evidence_index must be evidence/index.md")
        else:
            self.error("evidence/run.json: missing evidence_index")

        for source_path, source_facts in self.records_of("source_facts"):
            supplied = source_facts.get("user_supplied_facts", [])
            if not isinstance(supplied, list):
                self.error(f"{self.rel(source_path)}: user_supplied_facts must be an array of objects")
                continue
            for index, fact in enumerate(supplied):
                if not isinstance(fact, dict):
                    self.error(f"{self.rel(source_path)}: user_supplied_facts[{index}] must be an object; put comparison context in generation-context.json")
                    continue
                for key in ("fact", "provided_by", "evidence_path"):
                    if not isinstance(fact.get(key), str) or not fact[key].strip():
                        self.error(f"{self.rel(source_path)}: user_supplied_facts[{index}].{key} must be a nonempty string")

        deliverables = run.get("deliverables")
        if not isinstance(deliverables, dict):
            self.error("evidence/run.json: deliverables must be an object")
            deliverables = {}
        digest_by_candidate: dict[str, tuple[str, Path]] = {}
        for name, item in deliverables.items():
            if not isinstance(item, dict):
                self.error(f"run deliverable {name!r} must be an object")
                continue
            dpath = self.resolve_record_path(item.get("path"), f"run deliverable {name}.path")
            if dpath is None:
                continue
            actual_digest = self.digest(dpath)
            if run.get("execution_mode") == "skill":
                self.validate_image_distribution(dpath, f"run deliverable {name}")
            expected_digest = item.get("sha256") or item.get("html_sha256")
            if expected_digest != actual_digest:
                self.error(f"run deliverable {name}: digest mismatch (recorded {expected_digest!r}, actual {actual_digest})")
            if item.get("bytes") != dpath.stat().st_size and item.get("html_bytes") != dpath.stat().st_size:
                self.error(f"run deliverable {name}: byte count mismatch")
            if item.get("qa_html_sha256") != actual_digest:
                self.error(f"run deliverable {name}: qa_html_sha256 must identify the tested HTML bytes")
            cid = item.get("candidate_id")
            if not isinstance(cid, str) or not cid:
                self.error(f"run deliverable {name}: missing candidate_id")
            else:
                digest_by_candidate[cid] = (actual_digest, dpath)
                if run.get("status") == "PASS" and item.get("package_status") != "PASS":
                    self.error(f"run deliverable {name}: a passing run requires package_status=PASS")
        if run.get("execution_mode") != "skill":
            self.error("validate_evidence.py performs skill-run cross-record checks; workflow runs use package_website_poc.py schema validation")
            return
        run_candidate_ids = run.get("candidate_ids")
        selected_candidate_ids = set(run_candidate_ids) if isinstance(run_candidate_ids, list) else set()
        if run.get("status") == "PASS" and selected_candidate_ids != set(digest_by_candidate):
            self.error("skill run.json candidate_ids do not match candidate IDs in deliverables")

        by_candidate: dict[str, dict[str, list[tuple[Path, dict[str, Any]]]]] = {}
        for path, record in self.records:
            cid = record.get("candidate_id")
            if isinstance(cid, str) and cid:
                by_candidate.setdefault(cid, {}).setdefault(str(record.get("record_type")), []).append((path, record))
            self.evidence_paths_exist(record.get("evidence_paths"), f"{self.rel(path)}.evidence_paths")
            self.inspect_path_fields(record, self.rel(path))

        for candidate_records in by_candidate.values():
            for qa_path, qa_record in candidate_records.get("qa_result", []):
                if run.get("execution_mode") == "skill" and qa_record.get("delivery_status") != "VERIFIED":
                    self.error(f"{self.rel(qa_path)}: skill QA record requires delivery_status VERIFIED")
                if qa_path.name != "static-qa.json":
                    continue
                check_ids = {item.get("id") for item in qa_record.get("checks", []) if isinstance(item, dict)}
                candidate_id = qa_record.get("candidate_id")
                candidate_records_for_id = by_candidate.get(str(candidate_id), {})
                input_records = [
                    (p, rec) for p, rec in candidate_records_for_id.get("candidate_inputs", [])
                    if p.name == "candidate-inputs.json"
                ]
                html_path = self.resolve_record_path(qa_record.get("html_path"), f"{self.rel(qa_path)}.html_path")
                if len(input_records) == 1 and html_path is not None:
                    self.validate_contact_form_alignment(
                        qa_path, qa_record, input_records[0][0], input_records[0][1], html_path
                    )
                if qa_record.get("status") == "PASS":
                    missing = MINIMUM_SKILL_STATIC_CHECKS - check_ids
                    if missing:
                        self.error(f"{self.rel(qa_path)}: PASS skill static QA omits required checks: {', '.join(sorted(missing))}")
                for check in qa_record.get("checks", []):
                    if isinstance(check, dict) and check.get("blocking") and check.get("status") != "PASS":
                        if qa_record.get("status") == "PASS":
                            self.error(f"{self.rel(qa_path)}: PASS skill static QA has non-passing blocking check {check.get('id')!r}")

        final_passes: dict[str, dict[str, Any]] = {}
        final_deliveries: dict[str, dict[str, Any]] = {}
        final_files = self.records_of("final_status")
        for path, final in final_files:
            cid = final.get("candidate_id")
            if not isinstance(cid, str):
                continue
            if (run.get("execution_mode") == "skill"
                    and final.get("final_status") in {"PASS", "PARTIAL"}
                    and final.get("delivery_status") != "VERIFIED"):
                self.error(f"{self.rel(path)}: skill PASS/PARTIAL final status requires delivery_status VERIFIED")
            fpath = self.resolve_record_path(final.get("html_path"), f"{self.rel(path)}.html_path")
            if fpath is None:
                continue
            digest = self.digest(fpath)
            if final.get("delivery_status") == "VERIFIED" and final.get("final_status") in {"PASS", "PARTIAL"}:
                final_deliveries[cid] = final
            if final.get("html_sha256") != digest:
                self.error(f"{self.rel(path)}: final HTML digest does not match delivered bytes")
            if final.get("html_bytes") != fpath.stat().st_size:
                self.error(f"{self.rel(path)}: final HTML byte count does not match delivered bytes")
            if cid in digest_by_candidate and digest_by_candidate[cid][0] != digest:
                self.error(f"{self.rel(path)}: digest disagrees with run.json deliverable")
            elif cid in digest_by_candidate and digest_by_candidate[cid][1] != fpath:
                self.error(f"{self.rel(path)}: output path disagrees with run.json deliverable")
            if final.get("final_status") == "PASS":
                if cid in selected_candidate_ids:
                    final_passes[cid] = final
                elif run.get("status") == "PASS":
                    self.error(f"{self.rel(path)}: passing candidate is not selected in run.json candidate_ids")
                for filename, rec_type in REQUIRED_CANDIDATE_FILES.items():
                    matches = [(rp, rec) for rp, rec in by_candidate.get(cid, {}).get(rec_type, [])
                               if rp.name == filename]
                    if len(matches) != 1:
                        self.error(f"candidate {cid}: PASS requires exactly one {filename}; found {len(matches)}")
                if final.get("static_qa_status") != "PASS" or final.get("browser_qa_status") != "PASS":
                    self.error(f"candidate {cid}: PASS requires static and browser QA PASS")
                for key in ("repair_status", "image_review_status", "visual_review_status"):
                    if final.get(key) not in {"PASS", "NOT_REQUIRED"}:
                        self.error(f"candidate {cid}: PASS has non-passing {key}={final.get(key)!r}")
                candidate_records = by_candidate.get(cid, {})
                inputs = [(rp, rec) for rp, rec in candidate_records.get("candidate_inputs", []) if rp.name == "candidate-inputs.json"]
                if len(inputs) == 1:
                    input_path, inputs_record = inputs[0]
                    slot = inputs_record.get("slot")
                    template = inputs_record.get("template")
                    expected = {1: ("Forty", "candidate-forty.html"), 3: ("Story", "candidate-story.html")}
                    if run.get("execution_mode") == "skill":
                        if slot not in expected:
                            self.error(f"{self.rel(input_path)}: skill slot must be 1 or 3")
                        else:
                            expected_template, expected_file = expected[slot]
                            if template != expected_template:
                                self.error(f"{self.rel(input_path)}: slot {slot} must use {expected_template}")
                            if final.get("html_path") != expected_file:
                                self.error(f"{self.rel(path)}: slot {slot} must deliver {expected_file}")
                for filename, record_type in REQUIRED_CANDIDATE_FILES.items():
                    found = [(rp, rec) for rp, rec in candidate_records.get(record_type, []) if rp.name == filename]
                    if len(found) != 1:
                        continue
                    rec_path, rec = found[0]
                    if rec.get("run_id") != run_id:
                        self.error(f"{self.rel(rec_path)}: run_id mismatch")
                    if filename in {"static-qa.json", "browser-qa.json"}:
                        if rec.get("status") != "PASS":
                            self.error(f"{self.rel(rec_path)}: PASS candidate requires QA status PASS")
                        if rec.get("html_sha256") != digest:
                            self.error(f"{self.rel(rec_path)}: QA digest does not match delivered bytes")
                        if rec.get("html_path") != final.get("html_path"):
                            self.error(f"{self.rel(rec_path)}: QA html_path disagrees with final-status")
                        if rec.get("blocking_failures"):
                            self.error(f"{self.rel(rec_path)}: PASS candidate QA record has blocking_failures")
                        for check in rec.get("checks", []):
                            if isinstance(check, dict) and check.get("blocking") and check.get("status") != "PASS":
                                self.error(f"{self.rel(rec_path)}: PASS candidate has non-passing blocking check {check.get('id')!r}")
                        if filename == "browser-qa.json":
                            viewports = rec.get("viewports", {})
                            expected_viewports = {"desktop": (1440, 900), "mobile": (390, 844)}
                            for viewport, size in expected_viewports.items():
                                item = viewports.get(viewport) if isinstance(viewports, dict) else None
                                if not isinstance(item, dict):
                                    self.error(f"{self.rel(rec_path)}: PASS browser QA requires {viewport} viewport evidence")
                                elif (item.get("width"), item.get("height")) != size:
                                    self.error(f"{self.rel(rec_path)}: {viewport} viewport must be {size[0]}x{size[1]}")
                    if filename == "repairs.json":
                        after = rec.get("html_sha256_after")
                        if after and after != digest:
                            self.error(f"{self.rel(rec_path)}: repair after-digest does not match delivered bytes")
                        if rec.get("status") != final.get("repair_status"):
                            self.error(f"{self.rel(rec_path)}: repair status disagrees with final-status")
                    if filename == "image-review.json" and rec.get("status") != "PASS":
                        self.error(f"{self.rel(rec_path)}: PASS candidate requires image-review status PASS")
                    if filename == "image-review.json" and rec.get("missing_image_urls"):
                        self.error(f"{self.rel(rec_path)}: PASS candidate image review lists missing image URLs")
                    if filename == "image-review.json" and rec.get("status") != final.get("image_review_status"):
                        self.error(f"{self.rel(rec_path)}: image-review status disagrees with final-status")
                    if filename == "image-review.json" and run.get("execution_mode") == "skill":
                        for image in rec.get("images", []):
                            if not isinstance(image, dict):
                                continue
                            if final.get("final_status") == "PASS":
                                for field in ("relevant", "crop_ok", "alt_accurate"):
                                    if image.get(field) is not True:
                                        self.error(f"{self.rel(rec_path)}: PASS skill candidate image {image.get('url')!r} requires {field}=true")
                                if image.get("resolution_status") != "PASS":
                                    self.error(f"{self.rel(rec_path)}: PASS skill candidate image {image.get('url')!r} requires resolution_status=PASS")
                                source_width = image.get("source_width")
                                rendered_width = image.get("rendered_css_width")
                                if not isinstance(source_width, (int, float)) or not isinstance(rendered_width, (int, float)):
                                    self.error(f"{self.rel(rec_path)}: PASS skill candidate image {image.get('url')!r} requires verified source_width and rendered_css_width")
                                elif source_width < rendered_width:
                                    self.error(f"{self.rel(rec_path)}: PASS skill candidate image {image.get('url')!r} is upscaled ({source_width}px source for {rendered_width}px rendered width)")
                    if filename == "visual-review.json":
                        if rec.get("status") != "PASS":
                            self.error(f"{self.rel(rec_path)}: PASS candidate requires visual-review status PASS")
                        viewports = {x.get("viewport") for x in rec.get("screenshots", []) if isinstance(x, dict)}
                        if viewports != {"desktop", "mobile"}:
                            self.error(f"{self.rel(rec_path)}: PASS visual review requires desktop and mobile screenshots")
                        if rec.get("blocking_defects"):
                            self.error(f"{self.rel(rec_path)}: PASS visual review has blocking defects")
                        for check_id, item in rec.get("checks", {}).items():
                            if isinstance(item, dict) and item.get("passed") is not True:
                                self.error(f"{self.rel(rec_path)}: visual check {check_id!r} did not pass")
                        for shot in rec.get("screenshots", []):
                            if isinstance(shot, dict):
                                shot_label = f"{self.rel(rec_path)} screenshot"
                                self.evidence_paths_exist(shot.get("path"), shot_label)
                                if shot.get("html_sha256") != digest:
                                    self.error(f"{self.rel(rec_path)}: screenshot digest does not match delivered bytes")
                                expected_size = {"desktop": (1440, 900), "mobile": (390, 844)}.get(shot.get("viewport"))
                                if expected_size and (shot.get("width"), shot.get("height")) != expected_size:
                                    self.error(f"{self.rel(rec_path)}: {shot.get('viewport')} screenshot must be {expected_size[0]}x{expected_size[1]}")
                                if rec.get("status") == "PASS":
                                    if shot.get("capture_method") not in {"browser_screenshot", "native_preview_capture"}:
                                        self.error(f"{self.rel(rec_path)}: PASS screenshot requires a supported capture_method")
                                    if shot.get("assistant_inspected") is not True:
                                        self.error(f"{self.rel(rec_path)}: PASS screenshot must be visually inspected by the assistant")
                                    shot_path = self.resolve_record_path(shot.get("path"), shot_label)
                                    if shot_path is not None:
                                        try:
                                            image_bytes = shot_path.read_bytes()
                                        except OSError as exc:
                                            self.error(f"{self.rel(rec_path)}: cannot read screenshot: {exc}")
                                        else:
                                            if shot.get("image_sha256") != hashlib.sha256(image_bytes).hexdigest():
                                                self.error(f"{self.rel(rec_path)}: screenshot image SHA-256 does not match saved bytes")
                                            if len(image_bytes) < 24 or image_bytes[:8] != b"\x89PNG\r\n\x1a\n":
                                                self.error(f"{self.rel(rec_path)}: PASS screenshot must be a readable PNG")
                                            elif expected_size and (int.from_bytes(image_bytes[16:20], "big"), int.from_bytes(image_bytes[20:24], "big")) != expected_size:
                                                self.error(f"{self.rel(rec_path)}: screenshot PNG dimensions do not match its declared viewport")
                        if rec.get("status") != final.get("visual_review_status"):
                            self.error(f"{self.rel(rec_path)}: visual-review status disagrees with final-status")
                    if filename == "final-status.json" and rec.get("final_status") != "PASS":
                        self.error(f"{self.rel(rec_path)}: final-status record must be PASS")
                if final.get("blocking_failures"):
                    self.error(f"candidate {cid}: PASS has blocking_failures")
                for check in final.get("package_checks", []):
                    if isinstance(check, dict) and check.get("blocking") and check.get("status") != "PASS":
                        self.error(f"candidate {cid}: PASS has a failed/blocking package check {check.get('id')!r}")

            # Every digest-bound record for this candidate must identify these delivered bytes.
            for rec_type in ("qa_result", "image_review", "visual_review"):
                for rp, rec in by_candidate.get(cid, {}).get(rec_type, []):
                    if rec.get("html_sha256") != digest:
                        self.error(f"{self.rel(rp)}: HTML digest does not match final delivered bytes for {cid}")
            for rp, rec in by_candidate.get(cid, {}).get("repairs", []):
                after = rec.get("html_sha256_after")
                if after and after != digest:
                    self.error(f"{self.rel(rp)}: repair after-digest does not match final delivered bytes for {cid}")

            # Skill visual reviews require the seven-point weighted advisory scorecard.
            if run.get("execution_mode") == "skill":
                reviews = by_candidate.get(cid, {}).get("visual_review", [])
                for rp, review in reviews:
                    self.validate_design_scorecard(rp, review.get("design_scorecard"), review.get("status"))

        ledger_records = self.records_of("candidate_ledger")
        if len(ledger_records) != 1:
            self.error(f"Expected exactly one candidate ledger; found {len(ledger_records)}")
        else:
            ledger_path, ledger = ledger_records[0]
            if ledger.get("execution_mode") != run.get("execution_mode"):
                self.error(f"{self.rel(ledger_path)}: execution_mode differs from run.json")
            if run.get("execution_mode") == "skill":
                for required_field in ("delivery_status", "delivered_count", "delivered_slots", "quality_incomplete_slots"):
                    if required_field not in ledger:
                        self.error(f"{self.rel(ledger_path)}: skill ledger is missing {required_field}")
                if ledger.get("target_delivery_slots") != 2:
                    self.error(f"{self.rel(ledger_path)}: skill target_delivery_slots must be exactly 2")
                expected = (3, 3, 6)
                observed = (ledger.get("initial_attempt_limit"), ledger.get("continuation_attempt_limit"), ledger.get("max_total_attempts"))
                if observed != expected:
                    self.error(f"{self.rel(ledger_path)}: skill attempt limits must be 3+3 (max 6); found {observed}")
                attempts = ledger.get("attempts", [])
                for attempt in attempts:
                    if isinstance(attempt, dict) and attempt.get("delivery_status") not in {"VERIFIED", "UNVERIFIED"}:
                        self.error(f"{self.rel(ledger_path)}: each skill attempt requires a delivery_status")
                batch_counts = [
                    sum(1 for item in attempts if isinstance(item, dict) and item.get("batch_number") == batch)
                    for batch in (1, 2)
                ]
                if ledger.get("batch_attempts") != batch_counts:
                    self.error(f"{self.rel(ledger_path)}: batch_attempts must be [initial_count, retry_count] {batch_counts}")
                numbers = [x.get("attempt_number") for x in attempts if isinstance(x, dict)]
                if len(numbers) != len(set(numbers)):
                    self.error(f"{self.rel(ledger_path)}: attempt_number values must be unique")
                if len(attempts) > 6 or ledger.get("attempts_used") != len(attempts):
                    self.error(f"{self.rel(ledger_path)}: attempts_used must match the unique ledger entries and be at most 6")
            passing_slots = ledger.get("passing_slots", [])
            if ledger.get("passing_count") != len(passing_slots):
                self.error(f"{self.rel(ledger_path)}: passing_count does not equal passing_slots length")
            passing_slot_nums = [x.get("slot") for x in passing_slots if isinstance(x, dict)]
            if len(passing_slot_nums) != len(set(passing_slot_nums)):
                self.error(f"{self.rel(ledger_path)}: duplicate passing slots")
            for item in passing_slots:
                if not isinstance(item, dict):
                    continue
                cid = item.get("candidate_id")
                if cid not in final_passes:
                    self.error(f"{self.rel(ledger_path)}: ledger passing slot {item.get('slot')} has no PASS final-status record")
                    continue
                final = final_passes[cid]
                if item.get("html_sha256") != final.get("html_sha256") or item.get("html_path") != final.get("html_path"):
                    self.error(f"{self.rel(ledger_path)}: passing slot disagrees with final status for {cid}")

            delivered_slots = ledger.get("delivered_slots", [])
            if ledger.get("delivered_count") != len(delivered_slots):
                self.error(f"{self.rel(ledger_path)}: delivered_count does not equal delivered_slots length")
            delivered_slot_nums = [x.get("slot") for x in delivered_slots if isinstance(x, dict)]
            if len(delivered_slot_nums) != len(set(delivered_slot_nums)):
                self.error(f"{self.rel(ledger_path)}: duplicate delivered slots")
            for item in delivered_slots:
                if not isinstance(item, dict):
                    continue
                cid = item.get("candidate_id")
                if item.get("delivery_status") != "VERIFIED" or cid not in final_deliveries:
                    self.error(f"{self.rel(ledger_path)}: delivered slot {item.get('slot')} has no verified final-status record")
                    continue
                final = final_deliveries[cid]
                if item.get("html_sha256") != final.get("html_sha256") or item.get("html_path") != final.get("html_path"):
                    self.error(f"{self.rel(ledger_path)}: delivered slot disagrees with final status for {cid}")
            quality_incomplete = ledger.get("quality_incomplete_slots", [])
            if len(quality_incomplete) != len(set(quality_incomplete)):
                self.error(f"{self.rel(ledger_path)}: duplicate quality-incomplete slots")
            expected_slots = set(delivered_slot_nums)
            if ledger.get("terminal_status") in {"PASS", "PARTIAL"} and (
                len(expected_slots) != 2 or expected_slots != {1, 3}
                or len(delivered_slots) != len(expected_slots)
            ):
                self.error(f"{self.rel(ledger_path)}: terminal {ledger.get('terminal_status')} requires exactly the verified Forty and Story slots")
            if ledger.get("terminal_status") == "PASS" and (
                set(passing_slot_nums) != expected_slots or len(passing_slots) != len(expected_slots)
            ):
                self.error(f"{self.rel(ledger_path)}: terminal PASS requires every submitted candidate slot to pass")
            if ledger.get("terminal_status") == "PASS" and run.get("status") != "PASS":
                self.error(f"{self.rel(ledger_path)}: ledger PASS requires run.json status PASS")
            if ledger.get("terminal_status") == "PARTIAL" and run.get("status") != "PARTIAL":
                self.error(f"{self.rel(ledger_path)}: ledger PARTIAL requires run.json status PARTIAL")
            if ledger.get("terminal_status") == "PARTIAL":
                expected_incomplete = set(delivered_slot_nums) - set(passing_slot_nums)
                if set(quality_incomplete) != expected_incomplete:
                    self.error(f"{self.rel(ledger_path)}: quality_incomplete_slots must match delivered slots without quality PASS")

        if run.get("status") in {"PASS", "PARTIAL"} and run.get("execution_mode") == "skill":
            expected_package_statuses = {"PASS"} if run.get("status") == "PASS" else {"PASS", "PARTIAL"}
            for filename, item in deliverables.items():
                if not isinstance(item, dict) or item.get("delivery_status") != "VERIFIED":
                    self.error(f"run {run.get('status')} requires verified delivery metadata for {filename}")
                elif item.get("package_status") not in expected_package_statuses:
                    self.error(f"run {run.get('status')} has inconsistent package_status for {filename}")
        if run.get("status") == "PASS":
            if run.get("delivery_status") != "VERIFIED":
                self.error("run PASS requires delivery_status VERIFIED")
            if run.get("execution_mode") == "skill" and run.get("runtime_profile") != "full_parity":
                self.error("run PASS in skill mode requires runtime_profile=full_parity")
            expected_count = len(deliverables)
            if expected_count != 2 or len(final_passes) != expected_count:
                self.error(f"run PASS requires both submitted candidates; found {len(final_passes)} passing records and {expected_count} deliverables")
            if len(digest_by_candidate) != expected_count:
                self.error(f"run PASS candidate digest count must match submitted deliverables; found {len(digest_by_candidate)} vs {expected_count}")
        if run.get("status") == "PARTIAL":
            if run.get("delivery_status") != "VERIFIED":
                self.error("run PARTIAL requires delivery_status VERIFIED")
            if len(deliverables) != 2 or len(final_deliveries) != 2:
                self.error("run PARTIAL requires verified delivery records for both submitted candidates (Forty and Story)")
            if len(ledger_records) == 1 and ledger_records[0][1].get("terminal_status") != "PARTIAL":
                self.error("run PARTIAL requires candidate ledger terminal_status PARTIAL")


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("Usage: validate_evidence.py <website-poc-output-root>")
        return 2
    root = Path(argv[0])
    if not root.is_dir():
        print(f"FAIL: output root is not a directory: {root}")
        return 2
    audit = Audit(root)
    audit.validate()
    for warning in audit.warnings:
        print(f"UNVERIFIED: {warning}")
    for error in audit.errors:
        print(f"FAIL: {error}")
    if audit.errors:
        print(f"Evidence validation failed with {len(audit.errors)} error(s).")
        return 1
    print(f"PASS: cross-record evidence checks passed ({len(audit.records)} normalized record(s)).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
