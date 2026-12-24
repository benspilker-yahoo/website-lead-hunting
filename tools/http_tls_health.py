"""Independent HTTP/HTTPS and TLS transport diagnostics for public website assessment."""
from __future__ import annotations
import socket
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

USER_AGENT = "Mozilla/5.0 (compatible; WebsiteTransportHealth/1.0)"
RETRIES = 2
TIMEOUT_SECONDS = 12

class _RedirectRecorder(urllib.request.HTTPRedirectHandler):
    def __init__(self):
        super().__init__()
        self.chain = []
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.chain.append({"status": code, "url": newurl})
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def _probe_once(url: str, timeout: int = TIMEOUT_SECONDS) -> dict:
    recorder = _RedirectRecorder()
    opener = urllib.request.build_opener(recorder)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,*/*;q=0.8", "Connection": "close"})
    try:
        try:
            response = opener.open(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            final_url = response.geturl()
            return {"reachable": True, "http_status": int(response.code),
                "final_url": final_url, "final_scheme": urlsplit(final_url).scheme.lower(),
                "redirect_chain": recorder.chain,
                "server": str(response.headers.get("Server", ""))[:120],
                "error_category": None, "error_type": None, "error_detail": None}
    except Exception as exc:
        reason = getattr(exc, "reason", exc)
        category, detail = "connection_error", str(reason)[:240]
        if isinstance(reason, ssl.SSLCertVerificationError):
            category = "tls_certificate_error"
        elif isinstance(reason, ssl.SSLError):
            message = str(reason).casefold()
            category = "tls_handshake_error" if any(x in message for x in
                ("handshake", "alert", "wrong version", "protocol")) else "tls_error"
        elif isinstance(reason, (socket.timeout, TimeoutError)):
            category = "timeout"
        elif isinstance(reason, socket.gaierror):
            category = "dns_error"
        elif isinstance(reason, ConnectionRefusedError):
            category = "connection_refused"
        elif isinstance(exc, urllib.error.URLError) and isinstance(reason, str):
            lowered = reason.casefold()
            if "certificate" in lowered or "cert verify" in lowered:
                category = "tls_certificate_error"
            elif any(x in lowered for x in ("ssl", "tls", "handshake")):
                category = "tls_handshake_error"
        return {"reachable": False, "http_status": None, "final_url": None,
            "final_scheme": None, "redirect_chain": recorder.chain, "server": None,
            "error_category": category, "error_type": type(reason).__name__,
            "error_detail": detail}

def _probe_scheme(url: str, retries: int = RETRIES, timeout: int = TIMEOUT_SECONDS) -> dict:
    attempts = []
    for attempt in range(1, retries + 1):
        result = _probe_once(url, timeout=timeout)
        result["attempt"] = attempt
        attempts.append(result)
        if result["reachable"]:
            break
        if attempt < retries:
            time.sleep(0.25)
    successful = next((item for item in attempts if item["reachable"]), None)
    final = successful or attempts[-1]
    categories = [item["error_category"] for item in attempts if item.get("error_category")]
    return {**final, "attempts": attempts, "attempt_count": len(attempts),
        "stable_failure": bool(not successful and len(categories) == retries and len(set(categories)) == 1),
        "failure_categories_observed": categories}

def classify_transport_results(http: dict, https: dict) -> dict:
    tls = {"tls_certificate_error", "tls_handshake_error", "tls_error"}
    if https.get("reachable"):
        status = "https_downgraded_to_http" if https.get("final_scheme") == "http" else "https_reachable"
    elif https.get("stable_failure") and any(x in tls for x in https.get("failure_categories_observed", [])):
        status = "tls_error"
    elif (http.get("reachable") and https.get("stable_failure") and
          set(https.get("failure_categories_observed", [])).issubset({"connection_refused", "connection_reset"})):
        status = "http_only_https_unavailable"
    else:
        status = "transport_unverified"
    meanings = {
        "https_reachable": "HTTPS completed a verified TLS connection and received an HTTP response.",
        "https_downgraded_to_http": "The HTTPS probe redirected to an HTTP final URL; inspect the redirect chain.",
        "tls_error": "HTTPS failed consistently with a TLS/certificate error on independent attempts.",
        "http_only_https_unavailable": "HTTP responded, while HTTPS failed consistently for a non-TLS transport reason.",
        "transport_unverified": "Evidence is insufficient to assert HTTP-only or a TLS failure; inspect per-attempt errors."}
    return {"status": status, "http_reachable": bool(http.get("reachable")),
        "https_reachable": bool(https.get("reachable")),
        "http_only_confirmed": status == "http_only_https_unavailable",
        "tls_error_confirmed": status == "tls_error", "interpretation": meanings[status]}

def assess_http_https(url: str, retries: int = RETRIES, timeout: int = TIMEOUT_SECONDS) -> dict:
    parts = urlsplit(url)
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        raise ValueError("A valid public HTTP or HTTPS URL is required.")
    host, port = parts.hostname, parts.port
    path, query = parts.path or "/", parts.query
    http_netloc = host + (f":{port}" if port and port != 443 else "")
    https_netloc = host + (f":{port}" if port and port != 80 else "")
    http_url = urlunsplit(("http", http_netloc, path, query, ""))
    https_url = urlunsplit(("https", https_netloc, path, query, ""))
    http = _probe_scheme(http_url, retries=retries, timeout=timeout)
    https = _probe_scheme(https_url, retries=retries, timeout=timeout)
    return {"schema_version": "http-https-health-v1", "requested_url": url,
        "tested_urls": {"http": http_url, "https": https_url},
        "classification": classify_transport_results(http, https),
        "probes": {"http": http, "https": https},
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "scoring_effect": "diagnostic_only; existing factor weights, points, thresholds and aggregation unchanged",
        "privacy": "Only response metadata and transport error categories are recorded; response bodies are not retained."}


def select_capture_url(requested_url: str, health: dict) -> str:
    """Use HTTP for visual capture only when HTTPS is unavailable and HTTP responds."""
    classification = health.get("classification") or {}
    if not classification.get("https_reachable") and classification.get("http_reachable"):
        return (health.get("tested_urls") or {}).get("http") or requested_url
    return requested_url


def apply_critical_transport_override(scoring: dict, classification: dict) -> dict:
    """Apply the agreed 100-point critical override only to confirmed transport failures.

    The normal factor score and eligibility are retained for diagnostics. A
    confirmed HTTP-only or TLS failure overrides the aggregate score even when
    normal factor scoring is incomplete or withheld.
    """
    result = dict(scoring or {})
    classification = classification or {}
    if classification.get("http_only_confirmed") is True:
        reason = "confirmed_http_only_https_unavailable"
    elif classification.get("tls_error_confirmed") is True:
        reason = "confirmed_tls_error"
    else:
        result["critical_transport_override"] = {"applied": False}
        return result
    result["pre_override_score"] = result.get("score")
    result["pre_override_score_status"] = result.get("score_status")
    result["score"] = 100
    result["score_status"] = "critical_transport_failure_override"
    result["critical_transport_override"] = {
        "applied": True,
        "score": 100,
        "reason": reason,
        "transport_status": classification.get("status"),
        "basis": "confirmed after independent HTTP/HTTPS retries",
        "factor_diagnostics_preserved": True,
        "normal_factor_score_preserved": result.get("pre_override_score"),
    }
    return result
