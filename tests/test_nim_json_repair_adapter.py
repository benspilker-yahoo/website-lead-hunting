import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import nim_text_evidence_adapter as adapter


def evidence_schema(value):
    if not isinstance(value, dict):
        return False
    answers = value.get("answers")
    evidence = value.get("evidence")
    return (
        isinstance(answers, dict)
        and answers.get("mobile_navigation") == "yes"
        and isinstance(evidence, dict)
        and isinstance(evidence.get("mobile_navigation"), str)
        and evidence["mobile_navigation"].startswith("DOM:")
    )


def test_actual_adapter_requests_separate_repair_and_preserves_findings(monkeypatch, capsys):
    # The response contains all original findings and evidence, but is truncated
    # before its JSON containers close. Local sanitization must not complete it.
    original = (
        '{"answers":{"mobile_navigation":"yes"},'
        '"evidence":{"mobile_navigation":'
        '"DOM: Services disclosure exposes the nested panel."'
    )
    expected = {
        "answers": {"mobile_navigation": "yes"},
        "evidence": {
            "mobile_navigation": "DOM: Services disclosure exposes the nested panel."
        },
    }
    calls = []

    def fake_post_text(api_key, prompt, max_tokens=8192, state=None, assets=None,
                       request_kind="primary_assessment"):
        calls.append({
            "api_key": api_key,
            "prompt": prompt,
            "max_tokens": max_tokens,
            "request_kind": request_kind,
        })
        return {"model": "test/nim-repair"}, json.dumps(expected)

    monkeypatch.setattr(adapter, "_post_text", fake_post_text)
    monkeypatch.setattr(adapter, "CURRENT_API_KEY", "controlled-test-key", raising=False)

    parsed = adapter._parse_json(original, evidence_schema)

    assert len(calls) == 1
    assert calls[0]["request_kind"] == "json_format_repair"
    assert calls[0]["api_key"] == "controlled-test-key"
    assert calls[0]["max_tokens"] == 4096
    assert original in calls[0]["prompt"]
    assert "syntax/serialization recovery only" in calls[0]["prompt"]
    assert evidence_schema(parsed)
    assert parsed == expected  # No answer or evidence finding changed.
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert any(event.get("event") == "nim_json_repair_succeeded" for event in events)


def test_actual_adapter_rejects_repair_that_fails_original_evidence_predicate(monkeypatch, capsys):
    original = (
        '{"answers":{"mobile_navigation":"yes"},'
        '"evidence":{"mobile_navigation":'
        '"DOM: Services disclosure exposes the nested panel."'
    )
    altered = {
        "answers": {"mobile_navigation": "no"},
        "evidence": {"mobile_navigation": "DOM: Services disclosure exposes the nested panel."},
    }

    def fake_post_text(api_key, prompt, max_tokens=8192, state=None, assets=None,
                       request_kind="primary_assessment"):
        assert request_kind == "json_format_repair"
        return {"model": "test/nim-repair"}, json.dumps(altered)

    monkeypatch.setattr(adapter, "_post_text", fake_post_text)
    monkeypatch.setattr(adapter, "CURRENT_API_KEY", "controlled-test-key", raising=False)

    with pytest.raises(ValueError, match="could not be recovered"):
        adapter._parse_json(original, evidence_schema)

    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert any(event.get("event") == "nim_json_repair_rejected" for event in events)
