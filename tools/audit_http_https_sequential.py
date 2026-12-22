#!/usr/bin/env python3
"""Sequential HTTP/HTTPS certificate audit for the eight confirmed source domains."""

from __future__ import annotations

import csv
import json
import socket
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SITES = [
    {"business": "Campbell's Kidz Learning Center", "city": "Baton Rouge, LA", "domain": "campbellskidzlearningcenter.com"},
    {"business": "Auto Healers", "city": "Champaign, IL", "domain": "autohealers.com"},
    {"business": "Cribbs Inc.", "city": "Baton Rouge, LA", "domain": "cribbsinc.com"},
    {"business": "Instant Mini Storage 4U", "city": "Bakersfield, CA", "domain": "instantministorage4u.com"},
    {"business": "J Stephens Plumbing", "city": "Charleston, SC", "domain": "jstephensplumbing.com"},
    {"business": "NBC Wellness Center", "city": "Aurora, IL", "domain": "nbcwellnesscenter.com"},
    {"business": "Piedmont Landscape Management", "city": "Athens, GA", "domain": "piedmontlandscapemanagement.com"},
    {"business": "Reynolds Landscape Contractors", "city": "Athens, GA", "domain": "reynoldslandscapecontractors.com"},
]

TIMEOUT_SECONDS = 20
RETRIES = 2
DELAY_BETWEEN_REQUESTS_SECONDS = 2
USER_AGENT = "HometownRedesign-HTTP-HTTPS-Audit/1.0 (+sequential diagnostic check)"


def probe(url: str) -> dict[str, Any]:
    """Make one GET request and capture response or transport/certificate error."""
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT},
        method="GET",
    )
    opener = urllib.request.build_opener()

    for attempt in range(1, RETRIES + 1):
        try:
            with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
                body = response.read(4096)
                return {
                    "url": url,
                    "status": response.status,
                    "final_url": response.geturl(),
                    "content_bytes_sampled": len(body),
                    "content_type": response.headers.get("Content-Type", ""),
                    "error_type": "",
                    "error": "",
                    "attempts": attempt,
                    "serves_content": 200 <= response.status < 300 and len(body) > 0 and response.geturl().lower().startswith(url.split(":", 1)[0] + "://"),
                }
        except urllib.error.HTTPError as exc:
            # An HTTP status (including 404/500) is not a TLS certificate failure.
            try:
                body = exc.read(4096)
            except Exception:
                body = b""
            return {
                "url": url,
                "status": exc.code,
                "final_url": exc.geturl(),
                "content_bytes_sampled": len(body),
                "content_type": exc.headers.get("Content-Type", "") if exc.headers else "",
                "error_type": "HTTP_STATUS",
                "error": str(exc),
                "attempts": attempt,
                "serves_content": 200 <= exc.code < 300 and len(body) > 0 and exc.geturl().lower().startswith(url.split(":", 1)[0] + "://"),
            }
        except ssl.SSLCertVerificationError as exc:
            return {
                "url": url, "status": "", "final_url": "", "content_bytes_sampled": 0,
                "content_type": "", "error_type": "TLS_CERTIFICATE_VERIFICATION",
                "error": str(exc), "attempts": attempt, "serves_content": False,
            }
        except ssl.SSLError as exc:
            return {
                "url": url, "status": "", "final_url": "", "content_bytes_sampled": 0,
                "content_type": "", "error_type": "TLS_ERROR_NOT_CONFIRMED_CERTIFICATE",
                "error": str(exc), "attempts": attempt, "serves_content": False,
            }
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            # urllib commonly wraps TLS exceptions inside URLError.reason.
            if isinstance(reason, ssl.SSLCertVerificationError):
                return {
                    "url": url, "status": "", "final_url": "", "content_bytes_sampled": 0,
                    "content_type": "", "error_type": "TLS_CERTIFICATE_VERIFICATION",
                    "error": str(reason), "attempts": attempt, "serves_content": False,
                }
            if isinstance(reason, ssl.SSLError):
                return {
                    "url": url, "status": "", "final_url": "", "content_bytes_sampled": 0,
                    "content_type": "", "error_type": "TLS_ERROR_NOT_CONFIRMED_CERTIFICATE",
                    "error": str(reason), "attempts": attempt, "serves_content": False,
                }
            if attempt < RETRIES:
                time.sleep(1.5 * attempt)
                continue
            return {
                "url": url, "status": "", "final_url": "", "content_bytes_sampled": 0,
                "content_type": "", "error_type": type(reason).__name__,
                "error": str(reason), "attempts": attempt, "serves_content": False,
            }

    raise RuntimeError("Probe retry loop exited unexpectedly")


def classify(http: dict[str, Any], https: dict[str, Any]) -> tuple[str, str]:
    # Any confirmed TLS-layer failure qualifies when HTTP serves real content.
    # Connection refusal, timeout, DNS, and other transport failures do not.
    tls_error = https["error_type"] in {
        "TLS_CERTIFICATE_VERIFICATION",
        "TLS_ERROR_NOT_CONFIRMED_CERTIFICATE",
    }
    if http["serves_content"] and tls_error:
        return "HTTP_ONLY_TLS_PROBLEM", "100"
    if https["serves_content"]:
        return "HTTPS_WORKING", ""
    if http["serves_content"]:
        return "HTTP_WORKING_HTTPS_UNAVAILABLE_OR_OTHER_ERROR", ""
    return "INCONCLUSIVE_OR_BOTH_UNAVAILABLE", ""


def main() -> None:
    output_dir = Path("artifacts/http-https-audit")
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / "http-https-audit-results.csv"
    json_path = output_dir / "http-https-audit-results.json"

    results: list[dict[str, Any]] = []
    total_requests = len(SITES) * 2

    print(f"Starting sequential audit: {len(SITES)} sites, {total_requests} probes.")
    print("No parallel requests are created; each HTTP/HTTPS probe completes before the next starts.")

    for index, site in enumerate(SITES, start=1):
        print(f"\n[{index}/{len(SITES)}] {site['business']} — {site['domain']}")
        http = probe(f"http://{site['domain']}/")
        print(f"  HTTP:  status={http['status']} error={http['error_type']} content={http['serves_content']}")
        time.sleep(DELAY_BETWEEN_REQUESTS_SECONDS)

        https = probe(f"https://{site['domain']}/")
        print(f"  HTTPS: status={https['status']} error={https['error_type']} content={https['serves_content']}")

        classification, score = classify(http, https)
        row = {
            **site,
            "http_status": http["status"],
            "http_final_url": http["final_url"],
            "http_serves_content": http["serves_content"],
            "http_only": bool(http["serves_content"] and https["error_type"] in {"TLS_CERTIFICATE_VERIFICATION", "TLS_ERROR_NOT_CONFIRMED_CERTIFICATE"}),
            "http_error_type": http["error_type"],
            "http_error": http["error"],
            "https_status": https["status"],
            "https_final_url": https["final_url"],
            "https_serves_content": https["serves_content"],
            "https_error_type": https["error_type"],
            "https_error": https["error"],
            "classification": classification,
            "technical_problem_score_override": score,
            "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        results.append(row)
        print(f"  RESULT: {classification}; score override={score or 'none'}")
        # A gap between sites as well as between protocols keeps the sequence gentle.
        if index < len(SITES):
            time.sleep(DELAY_BETWEEN_REQUESTS_SECONDS)

    fields = list(results[0].keys())
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(results)
    json_path.write_text(json.dumps(results, indent=2), encoding="utf-8")

    qualified = [r["domain"] for r in results if r["technical_problem_score_override"] == "100"]
    print(f"\nCompleted {len(results)} sites sequentially.")
    print(f"HTTP content + confirmed TLS-layer failure: {len(qualified)}")
    print("Qualified domains:", ", ".join(qualified) if qualified else "(none)")
    print(f"CSV: {csv_path}")
    print(f"JSON: {json_path}")


if __name__ == "__main__":
    main()
