"""Pure continuation eligibility rules shared by private queue coordinators."""

from __future__ import annotations

from typing import Any, Callable, Iterable


SUPPORTED_PROVIDERS = {"chatgpt", "duckai"}
QUEUE_PROVIDERS = SUPPORTED_PROVIDERS | {"chatgpt-worker"}
ATTEMPT_LIMIT = 12
PASS_TARGET = 3
MAX_TOTAL_ATTEMPTS = 36
MAX_CONTINUATION_DEPTH = 2


def queue_branch_for_provider(provider: str) -> str:
    """Return the private companion branch used for this provider's queue and results."""
    if provider not in QUEUE_PROVIDERS:
        raise ValueError(f"Unsupported private queue provider: {provider}")
    return provider


def should_queue_continuation(
    provider: str,
    continuation_depth: int,
    conclusion: str | None,
    coordinator_error: bool,
    status: dict[str, Any] | None,
) -> bool:
    """Authorize up to two bounded continuation batches while preserving prior passes."""
    if (
        provider not in SUPPORTED_PROVIDERS
        or continuation_depth >= MAX_CONTINUATION_DEPTH
        or conclusion == "success"
        or coordinator_error
        or not isinstance(status, dict)
    ):
        return False
    try:
        successes = int(status.get("successful_candidates", -1))
        attempts = int(status.get("attempts", -1))
        new_attempts = int(status.get("new_attempts", -1))
    except (TypeError, ValueError):
        return False
    return (
        status.get("continuation_eligible") is True
        and status.get("status") == "failed"
        and 0 <= successes < PASS_TARGET
        and attempts in (ATTEMPT_LIMIT, 2 * ATTEMPT_LIMIT)
        and attempts < MAX_TOTAL_ATTEMPTS
        and new_attempts == ATTEMPT_LIMIT
    )


def process_batch_jobs(
    jobs: Iterable[tuple[str, Any]],
    process: Callable[[str, Any], dict[str, Any]],
    report_failure: Callable[[str, Exception], None] | None = None,
) -> tuple[list[dict[str, Any]], list[tuple[str, Exception]]]:
    """Attempt every target in a batch and return successes plus per-target errors."""
    completed: list[dict[str, Any]] = []
    failures: list[tuple[str, Exception]] = []
    for job_id, row in jobs:
        try:
            completed.append(process(job_id, row))
        except Exception as error:
            failures.append((job_id, error))
            if report_failure is not None:
                report_failure(job_id, error)
    return completed, failures
