#!/usr/bin/env python3
"""Reconcile opted-in intake records and publish at most one worker assignment."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)

from chatgpt_worker.git_store import GitJobStore  # noqa: E402

PRIVATE_REPOSITORY = "https://github.com/hometownredesign/git-content-private.git"
PRIVATE_BRANCH = "chatgpt-worker"


@contextmanager
def private_git_auth():
    """Scope the private repository credential to GitJobStore operations only."""
    header = os.environ.get("PRIVATE_GIT_AUTH_HEADER")
    if not header:
        raise RuntimeError("Private queue Git credentials were not provided.")
    keys = ("GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0")
    previous = {key: os.environ.get(key) for key in keys}
    try:
        os.environ["GIT_CONFIG_COUNT"] = "1"
        os.environ["GIT_CONFIG_KEY_0"] = "http.https://github.com/.extraheader"
        os.environ["GIT_CONFIG_VALUE_0"] = header
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def main() -> int:
    now = datetime.now(timezone.utc)
    store = GitJobStore(PRIVATE_REPOSITORY, PRIVATE_BRANCH)
    with private_git_auth():
        intake = store.reconcile_intake(now)
        dispatch = store.dispatch_next(now)
    output = {
        "timestamp_utc": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "intake": intake,
        "dispatch": dispatch,
    }
    print(json.dumps(output, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        # Do not print environment values or Git credential material.
        print(json.dumps({
            "status": "error",
            "error_type": type(error).__name__,
            "error": " ".join(str(error).split())[:500],
        }, sort_keys=True), file=sys.stderr)
        raise SystemExit(1)
