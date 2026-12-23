from pathlib import Path
import hashlib
import json

import nine_site_twelve_view_adapter as adapter
from nine_site_twelve_view_adapter import VIEWS, SCHEMA_VERSION, sha256, safe_http_url


def test_exact_twelve_view_contract():
    assert len(VIEWS) == 12
    assert len(set(VIEWS)) == 12
    assert VIEWS == (
        "desktop_top", "desktop_mid", "desktop_lower", "desktop_bottom",
        "mobile_top", "mobile_mid", "mobile_lower", "mobile_bottom",
        "desktop_scroll_sequence", "mobile_scroll_sequence",
        "desktop_bottom_text_detail", "mobile_bottom_text_detail",
    )


def test_sha256_is_content_addressed(tmp_path: Path):
    path = tmp_path / "capture.jpg"
    path.write_bytes(b"capture-bytes")
    assert sha256(path) == hashlib.sha256(b"capture-bytes").hexdigest()


def test_url_validation_rejects_non_http_credentials_and_private_hosts(monkeypatch):
    monkeypatch.setattr(adapter, "is_public_host", lambda host: True)
    assert safe_http_url("https://example.org/") == "https://example.org/"
    for value in ("file:///etc/passwd", "https://user:pass@example.org/"):
        try:
            safe_http_url(value)
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted unsafe URL: {value}")


def test_schema_version_is_explicit():
    assert SCHEMA_VERSION == "nine-site-twelve-view-capture-v1"


def test_private_ip_literals_are_rejected():
    for value in ("http://127.0.0.1/", "http://10.0.0.5/", "http://169.254.169.254/"):
        try:
            safe_http_url(value)
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted non-public destination: {value}")
