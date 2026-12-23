"""Resolve immutable job/lock run directories without trusting customer slugs."""
from __future__ import annotations

from pathlib import Path


def resolve_run_path(private_root: Path, job_id: str, lock_id: str) -> Path:
    """Return the sole direct-child results directory matching this job and lock.

    Customer folder names and queue result_slug values have differed historically.
    The run directory is keyed by immutable UUIDs, so it is the authoritative locator.
    Ambiguous matches and symlinks fail closed.
    """
    results_root = private_root / "results"
    if results_root.is_symlink() or not results_root.is_dir():
        raise FileNotFoundError("private results directory is missing or unsafe")
    run_name = f"run-{job_id}-lock-{lock_id}"
    matches: list[Path] = []
    for customer_dir in results_root.iterdir():
        if customer_dir.is_symlink() or not customer_dir.is_dir():
            continue
        candidate = customer_dir / run_name
        if candidate.is_symlink():
            raise ValueError(f"candidate run directory is a symlink: {candidate}")
        if candidate.is_dir():
            matches.append(candidate)
    if len(matches) != 1:
        raise FileNotFoundError(
            f"expected exactly one run directory for job {job_id} and lock {lock_id}; found {len(matches)}"
        )
    return matches[0]
