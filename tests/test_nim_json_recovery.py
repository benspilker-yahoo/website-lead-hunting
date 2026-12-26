import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from nim_json_recovery import sanitize_json_response, extract_valid_json


def accepts_object(value):
    return isinstance(value, dict) and isinstance(value.get("answers"), dict)


def test_strips_markdown_fences_and_surrounding_prose():
    result = sanitize_json_response('Result follows:\n```json\n{"answers":{"a":"yes"}}\n```', accepts_object)
    assert result["status"] == "recovered"
    assert result["value"] == {"answers": {"a": "yes"}}


def test_removes_trailing_commas_without_changing_values():
    result = sanitize_json_response('{"answers":{"a":"yes",},}', accepts_object)
    assert result["status"] == "recovered"
    assert result["method"] == "trailing_comma_removal"
    assert result["value"]["answers"]["a"] == "yes"


def test_truncated_json_is_not_synthetically_closed():
    result = sanitize_json_response('{"answers":{"a":"yes"', accepts_object)
    assert result["status"] == "failed"
    assert result["method"] == "requires_model_repair"


def test_missing_required_shape_is_not_accepted():
    result = sanitize_json_response('{"other":"value"}', accepts_object)
    assert result["status"] == "failed"


def test_multiple_json_objects_are_ambiguous():
    result = sanitize_json_response('{"answers":{}} then {"answers":{"a":"no"}}', accepts_object)
    assert result["status"] == "failed"


def test_extract_valid_json_rejects_multiple_matches():
    assert extract_valid_json('{"answers":{}} {"answers":{"a":"yes"}}', accepts_object) is None
