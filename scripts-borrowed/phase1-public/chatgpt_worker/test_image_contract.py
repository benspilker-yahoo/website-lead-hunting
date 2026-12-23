from __future__ import annotations

import json
import unittest

from chatgpt_worker.scripts.build_evidence_artifact import (
    EvidenceError,
    _inspect_candidate_image_contract,
    _validate_candidate_image_set,
)


def candidate(slot: str, ids: list[str], hero: str) -> dict[str, object]:
    entries = []
    tags = []
    for image_id in ids:
        url = f"https://images.pexels.com/photos/{image_id}/photo.jpg?auto=compress&w=1400"
        entries.append({
            "image_id": image_id,
            "url": url,
            "section": "hero" if image_id == hero else "gallery",
            "source_type": "pexels",
            "source_page": "https://www.pexels.com/",
            "photo_page": f"https://www.pexels.com/photo/{image_id}/",
            "creator": "Photographer credited on photo page",
            "terms_url": "https://www.pexels.com/license/",
            "license_summary": "Commercial-use terms reviewed",
            "rights_basis": "Pexels license reviewed",
            "attribution_required": False,
            "alt": "Relevant business-category photograph",
        })
        role = ' data-image-role="hero"' if image_id == hero else ""
        tags.append(
            f'<img data-image-id="{image_id}"{role} src="{url}" alt="Relevant photograph">'
        )
    ledger = json.dumps({"version": 1, "images": entries}, separators=(",", ":"))
    source = (
        f'<!doctype html><!-- IMAGE-ASSET-LEDGER: {ledger} -->'
        f'<html><head></head><body>{"".join(tags)}</body></html>'
    )
    return _inspect_candidate_image_contract(source, slot)


class CandidateImageContractTests(unittest.TestCase):
    def test_two_candidates_pass_with_unique_heroes_and_three_exclusive_photos(self):
        _validate_candidate_image_set({
            "forty": candidate("forty", ["a1", "a2", "a3", "s1", "s2", "s3"], "a1"),
            "story": candidate("story", ["b1", "b2", "b3", "s1", "s2", "s3"], "b1"),
        })

    def test_duplicate_hero_is_rejected(self):
        with self.assertRaisesRegex(EvidenceError, "different hero"):
            _validate_candidate_image_set({
                "forty": candidate("forty", ["a1", "a2", "a3", "s1", "s2", "s3"], "a1"),
                "story": candidate("story", ["a1", "b2", "b3", "s1", "s2", "s3"], "a1"),
            })

    def test_fewer_than_three_exclusive_photos_is_rejected(self):
        with self.assertRaisesRegex(EvidenceError, "candidate-exclusive"):
            _validate_candidate_image_set({
                "forty": candidate("forty", ["a1", "a2", "a3", "s1", "s2", "s3"], "a1"),
                "story": candidate("story", ["a1", "a2", "a3", "s1", "s2", "b1"], "b1"),
            })

    def test_missing_terms_evidence_is_rejected(self):
        item = candidate("forty", ["a1", "a2", "a3", "a4", "a5", "a6"], "a1")
        entries = item["entries"]
        entries[1]["terms_url"] = ""
        tags = []
        for entry in entries:
            role = ' data-image-role="hero"' if entry["image_id"] == "a1" else ""
            tags.append(
                f'<img data-image-id="{entry["image_id"]}"{role} src="{entry["url"]}" alt="Relevant photograph">'
            )
        ledger = json.dumps({"version": 1, "images": entries}, separators=(",", ":"))
        source = f'<!doctype html><!-- IMAGE-ASSET-LEDGER: {ledger} --><html><body>{"".join(tags)}</body></html>'
        with self.assertRaisesRegex(EvidenceError, "terms_url"):
            _inspect_candidate_image_contract(source, "forty")

    def test_fewer_than_six_images_is_rejected(self):
        with self.assertRaisesRegex(EvidenceError, "at least six"):
            candidate("forty", ["a1", "a2", "a3", "a4", "a5"], "a1")


if __name__ == "__main__":
    unittest.main()
