#!/usr/bin/env python3
"""Send one tiny prompt through the same anonymous Playwright ChatGPT session."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

from playwright_runner.browser_session import (
    assistant_turns,
    find_chat_composer,
    send_prompt,
    stabilize_response,
    wait_for_valid_response,
)
from playwright_runner.diagnostics import enable_network_logging, save_failure_diagnostics
from playwright_runner.recovery import click_new_chat_button_if_visible


PROMPT = "Reply with exactly: OK"


def visible(page, text: str) -> bool:
    try:
        return page.get_by_text(text, exact=True).first.is_visible()
    except Exception:
        return False


def user_turns(page):
    selectors = [
        "[data-testid^='conversation-turn-'][data-turn='user']",
        "[data-message-author-role='user']",
        "[data-message-role='user']",
    ]
    for selector in selectors:
        locator = page.locator(selector)
        try:
            if locator.count() > 0:
                return locator
        except Exception:
            continue
    return page.locator(selectors[0])


def submitted_user_turn(page, baseline_count: int) -> bool:
    expected = " ".join(PROMPT.split())
    deadline = time.time() + 15
    while time.time() < deadline:
        messages = user_turns(page)
        try:
            if messages.count() > baseline_count:
                latest = " ".join(messages.last.inner_text(timeout=1000).split())
                if expected in latest:
                    return True
        except Exception:
            pass
        page.wait_for_timeout(300)
    return False


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=Path("chatgpt-smoke-artifacts"))
    parser.add_argument("--url", default="https://chatgpt.com/")
    parser.add_argument("--timeout-ms", type=int, default=45_000)
    parser.add_argument("--wait-seconds", type=int, default=70)
    parser.add_argument("--headed", action="store_true", help="Run visible Chromium under an Xvfb display")
    args = parser.parse_args()

    out = args.output_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    report_path = out / "smoke-test.json"
    screenshot_path = out / "chatgpt-smoke.png"
    network_path = out / "chatgpt-network.log"
    report = {
        "provider": "ChatGPT",
        "session": "fresh anonymous Playwright profile",
        "browser_mode": "headed Playwright under Xvfb" if args.headed else "headless Playwright",
        "prompt": PROMPT,
        "message_submitted": False,
        "assistant_reply_received": False,
        "status": "not_started",
        "new_chat_fallback_clicked": False,
    }
    context = None
    page = None
    exit_code = 1
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(out / "profile"),
            headless=not args.headed,
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = context.pages[0] if context.pages else context.new_page()
        try:
            enable_network_logging(page, network_path, enabled=True)
            page.goto(args.url, wait_until="domcontentloaded", timeout=args.timeout_ms)
            composer = None
            if visible(page, "Sign in to continue"):
                report["status"] = "sign_in_required_before_send"
                report["new_chat_fallback_clicked"] = click_new_chat_button_if_visible(page)
                composer = find_chat_composer(page, timeout_ms=8_000, provider="ChatGPT")
                report["composer_available_after_new_chat"] = composer is not None
                if composer is None:
                    raise RuntimeError("ChatGPT requires sign-in; New chat did not expose an anonymous composer.")
            else:
                composer = find_chat_composer(page, timeout_ms=12_000, provider="ChatGPT")
            if composer is None:
                raise RuntimeError("No ChatGPT composer was available for the smoke prompt.")

            messages_before = assistant_turns(page, provider="ChatGPT")
            before_count = messages_before.count()
            before_last_text = ""
            if before_count:
                try:
                    before_last_text = messages_before.last.inner_text().strip()
                except Exception:
                    pass
            user_before = user_turns(page).count()
            send_prompt(page, composer, PROMPT, provider="ChatGPT")
            report["message_submitted"] = submitted_user_turn(page, user_before)
            if not report["message_submitted"]:
                report["status"] = "send_not_confirmed"
                raise RuntimeError("The send control was activated, but no matching user message appeared in the conversation.")

            report["status"] = "waiting_for_assistant"
            messages_after = assistant_turns(page, provider="ChatGPT")
            reply = wait_for_valid_response(
                page,
                messages_after,
                before_count=before_count,
                before_last_text=before_last_text,
                wait_seconds=args.wait_seconds,
                provider="ChatGPT",
            )
            if reply:
                reply = stabilize_response(
                    page,
                    messages_after,
                    post_response_wait_seconds=1,
                    response_settle_seconds=2,
                    max_settle_wait_seconds=8,
                    provider="ChatGPT",
                ) or reply
            report["assistant_reply"] = reply
            report["assistant_reply_received"] = bool(reply)
            report["status"] = "passed" if reply.strip() == "OK" else ("unexpected_reply" if reply else "no_reply_after_send")
            page.screenshot(path=str(screenshot_path), full_page=True)
            exit_code = 0 if report["status"] == "passed" else 1
        except Exception as exc:
            report["error"] = f"{type(exc).__name__}: {exc}"
            try:
                save_failure_diagnostics(
                    page,
                    screenshot_path,
                    metadata=report,
                    html_path=out / "chatgpt-smoke.html",
                )
            except Exception:
                pass
            if report["status"] == "not_started":
                report["status"] = "runner_error"
        finally:
            if context is not None:
                context.close()

    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if exit_code:
        print(f"Smoke test failed: {report['status']}", file=sys.stderr)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
