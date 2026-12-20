#!/usr/bin/env python3
"""Smoke-test ChatGPT through the production anonymous Playwright runner."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


PROMPT = "Reply with exactly: OK"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=Path("chatgpt-smoke-artifacts"))
    parser.add_argument("--runner-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--prompt", default=PROMPT)
    parser.add_argument("--prompt-file", type=Path)
    parser.add_argument("--context-file", type=Path)
    parser.add_argument("--expected-replies", default="OK", help="Comma-separated exact replies accepted as success")
    parser.add_argument("--accept-any-response", action="store_true", help="Pass when the runner receives any nonempty response")
    parser.add_argument("--duckai-style-prompt", action="store_true", help="Use the runner's Duck.ai rubric/context/final-scorecard message sequence")
    parser.add_argument("--image-file", action="append", type=Path, default=[])
    parser.add_argument("--url", default="https://chatgpt.com/")
    parser.add_argument("--timeout-ms", type=int, default=120_000)
    parser.add_argument("--wait-seconds", type=int, default=70)
    args = parser.parse_args()

    out = args.output_dir.resolve()
    runner_root = args.runner_root.resolve()
    runner_path = runner_root / "tools" / "chatgpt_file_playwright_anonymous_ci.py"
    if not runner_path.is_file():
        parser.error(f"Production ChatGPT runner not found: {runner_path}")
    out.mkdir(parents=True, exist_ok=True)
    prompt = args.prompt_file.read_text(encoding="utf-8").strip() if args.prompt_file else args.prompt
    prompt_path = out / "prompt.txt"
    response_path = out / "response.md"
    metadata_path = out / "metadata.json"
    screenshot_path = out / "chatgpt-response.png"
    error_screenshot_path = out / "chatgpt-error.png"
    network_path = out / "chatgpt-network.log"
    runner_log_path = out / "runner.log"
    prompt_path.write_text(prompt + "\n", encoding="utf-8")
    expected_replies = [item.strip() for item in args.expected_replies.split(",") if item.strip()]
    image_files = [path.resolve() for path in args.image_file]
    missing_images = [str(path) for path in image_files if not path.is_file()]
    if missing_images:
        parser.error("Image file(s) not found: " + ", ".join(missing_images))

    command = [
        sys.executable,
        str(runner_path),
        "--stage-name", "chatgpt_anonymous_smoke_test",
        "--input-file", str(prompt_path),
        "--output-file", str(response_path),
        "--metadata-output-file", str(metadata_path),
        "--success-screenshot", str(screenshot_path),
        "--error-screenshot", str(error_screenshot_path),
        "--network-log",
        "--network-log-file", str(network_path),
        "--user-data-dir", str(out / "profile"),
        "--url", args.url,
        "--wait-seconds", str(args.wait_seconds),
        "--timeout-ms", str(args.timeout_ms),
        "--post-response-wait-seconds", "2",
        "--response-settle-seconds", "2",
        "--max-settle-wait-seconds", "30",
        "--allow-retry",
        "--refresh-before-retry",
    ]
    for image_path in image_files:
        command.extend(["--image-file", str(image_path)])
    if args.context_file:
        command.extend(["--context-file", str(args.context_file.resolve())])
    if args.duckai_style_prompt:
        command.append("--duckai-style-prompt")
    completed = subprocess.run(command, cwd=runner_root, text=True, capture_output=True, check=False)
    runner_log_path.write_text(
        "$ " + " ".join(command) + "\n\n" + completed.stdout + completed.stderr,
        encoding="utf-8",
    )

    response = response_path.read_text(encoding="utf-8").strip() if response_path.is_file() else ""
    metadata = json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.is_file() else {}
    expected_reply_received = response in expected_replies
    passed = completed.returncode == 0 and (
        expected_reply_received or (args.accept_any_response and bool(response))
    )
    report = {
        "provider": "ChatGPT",
        "session": "fresh anonymous profile through production Playwright runner",
        "browser_mode": "production Playwright runner under Xvfb",
        "runner": "tools/chatgpt_file_playwright_anonymous_ci.py",
        "prompt": prompt,
        "prompt_chars": len(prompt),
        "expected_replies": expected_replies,
        "accept_any_response": args.accept_any_response,
        "duckai_style_prompt": args.duckai_style_prompt,
        "sent_message_count": metadata.get("message_count"),
        "sent_message_chars": metadata.get("message_chars"),
        "image_files": [path.name for path in image_files],
        "image_count": len(image_files),
        "message_submitted": completed.returncode == 0 or bool(response),
        "assistant_reply_received": bool(response),
        "assistant_reply": response,
        "new_chat_fallback_clicked": bool(metadata.get("new_chat_button_clicked")),
        "status": "passed" if passed else "runner_error" if completed.returncode else "unexpected_reply",
        "runner_exit_code": completed.returncode,
        "metadata": metadata,
    }
    if not passed:
        log_tail = runner_log_path.read_text(encoding="utf-8", errors="replace")[-3000:]
        report["error"] = log_tail.strip() or "Production runner returned no response."

    report_path = out / "smoke-test.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
