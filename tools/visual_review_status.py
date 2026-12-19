#!/usr/bin/env python3
"""Classify one isolated provider visual-review attempt."""
from __future__ import annotations

from collections.abc import Mapping


PASS = "passed"
FAIL = "failed"
RETRY = "retry-needed"

IDENTITY_ERRORS = (
    "candidate_id does not match the source candidate",
    "website_url does not match the source candidate",
    "candidate context must list exactly six",
)
TRANSIENT_RUNNER_MARKERS = (
    "duck.ai service returned temporarily unavailable",
    "chatgpt did not confirm all uploaded images",
    "response remained empty",
    "could not find composer",
    "timed out",
    "timeout",
    "net::err_",
    "err_connection",
    "connection reset",
    "connection refused",
    "xvfb failed to start",
    "target page, context or browser has been closed",
)
PERMANENT_RUNNER_MARKERS = (
    "captcha",
    "human verification",
    "modulenotfounderror",
    "no module named",
    "module not found",
    "no such file or directory",
    "invalid argument",
    "permission denied",
    "syntaxerror",
)
AUTHENTICATION_REQUIRED_MARKERS = (
    "sign in to continue",
    "sign-in gate",
    "requires sign-in",
    "authentication required",
)


def classify_attempt(
    *,
    source_artifact_available: bool,
    preparation_ok: bool,
    process_exit_code: int | None,
    result: Mapping | None,
    provider: str = "ChatGPT",
    preparation_error: str | None = None,
    runner_log_text: str = "",
) -> dict:
    """Return a durable status and whether another fresh-session attempt is useful.

    Missing source files, invalid candidate identity, deterministic prompt-size
    errors, and recognized permanent setup errors are failures. Provider
    transport, blank/invalid output, image-upload confirmation failures, and
    unclassified runner exits may be retried in a fresh browser session.
    """
    if not source_artifact_available:
        return {"status": FAIL, "retryable": False,
                "failure_class": "source_artifact_unavailable",
                "error": "Lead-hunt source artifact is unavailable."}
    if not preparation_ok:
        return {"status": FAIL, "retryable": False,
                "failure_class": "screenshots_unavailable_or_invalid",
                "error": preparation_error or "Candidate screenshots could not be prepared."}

    if isinstance(result, Mapping) and result.get("status") == PASS and process_exit_code == 0:
        review = result.get("review")
        if isinstance(review, Mapping) and review.get(
                "visual_verdict", review.get("model_reported_visual_verdict")) == "uncertain":
            return {
                "status": RETRY,
                "retryable": True,
                "failure_class": "uncertain_visual_evidence",
                "retry_scope": "fresh_screenshots_only",
                "error": "The visual assessment returned an uncertain verdict. Another model session with the same screenshots cannot resolve this; retry only after fresh screenshots or evidence are available.",
            }
        return {"status": PASS, "retryable": False, "failure_class": None, "error": None}

    errors = result.get("errors", []) if isinstance(result, Mapping) else []
    if isinstance(errors, str):
        errors = [errors]
    errors = [str(error) for error in errors] if isinstance(errors, list) else []
    log_lower = runner_log_text.lower()
    error_text = " ".join(errors).lower()
    authentication_marker = next(
        (marker for marker in AUTHENTICATION_REQUIRED_MARKERS
         if marker in log_lower or marker in error_text),
        None,
    )
    if authentication_marker:
        return {
            "status": FAIL,
            "retryable": False,
            "failure_class": "chatgpt_authentication_required",
            "error": "ChatGPT requires sign-in; a fresh guest session cannot recover this state.",
        }
    identity_error = next((error for error in errors
                           if any(marker in error for marker in IDENTITY_ERRORS)), None)
    if identity_error:
        return {"status": FAIL, "retryable": False,
                "failure_class": "candidate_or_screenshot_identity_mismatch",
                "error": identity_error}

    if ("duck.ai" in log_lower and "message is " in log_lower
            and "characters; limit each message to" in log_lower):
        return {"status": FAIL, "retryable": False,
                "failure_class": "prompt_message_too_long",
                "error": "Duck.ai evidence message exceeds the configured character limit; reduce the serialized context before retrying."}

    if errors:
        if any("screenshots were not confirmed uploaded" in error for error in errors):
            failure_class = "screenshot_upload_unconfirmed"
        elif any("no parseable" in error for error in errors):
            failure_class = "blank_or_unparseable_response"
        else:
            failure_class = "invalid_scorecard"
        return {"status": RETRY, "retryable": True, "failure_class": failure_class,
                "error": "; ".join(errors)}

    permanent_marker = next((marker for marker in PERMANENT_RUNNER_MARKERS if marker in log_lower), None)
    if permanent_marker:
        return {"status": FAIL, "retryable": False,
                "failure_class": "nonrecoverable_runner_error",
                "error": f"Runner reported a nonrecoverable error ({permanent_marker})."}
    transient_marker = next((marker for marker in TRANSIENT_RUNNER_MARKERS if marker in log_lower), None)
    if process_exit_code in {124, 130, 137, 143} or transient_marker:
        duckai_navigation_timeout = (
            provider.strip().lower() == "duck.ai"
            and "duck.ai" in log_lower
            and "timeout" in log_lower
            and ("page.goto" in log_lower or "err_connection_timed_out" in log_lower)
        )
        if transient_marker == "duck.ai service returned temporarily unavailable" or duckai_navigation_timeout:
            return {"status": RETRY, "retryable": True,
                    "failure_class": "provider_temporary_unavailability",
                    "error": ("Duck.ai could not be reached from the runner." if duckai_navigation_timeout
                              else "Duck.ai returned a temporary service-unavailable response.")}
        failure_class = (
            "duckai_interrupted_or_unavailable"
            if provider.strip().lower() == "duck.ai"
            else "chatgpt_interrupted_or_unavailable"
        )
        return {"status": RETRY, "retryable": True,
                "failure_class": failure_class,
                "error": (f"{provider} runner reported a transient failure ({transient_marker})."
                          if transient_marker else
                          f"{provider} runner was interrupted or timed out (exit {process_exit_code}).")}
    return {"status": RETRY, "retryable": True,
            "failure_class": "unclassified_runner_failure",
            "error": (f"Runner exited with status {process_exit_code} without a recognized "
                      "permanent or recoverable diagnostic; a bounded fresh-session retry is warranted.")}
