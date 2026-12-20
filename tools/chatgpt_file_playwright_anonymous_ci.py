#!/usr/bin/env python3
"""Stage-capable Playwright runner for ChatGPT guest browser execution."""

from __future__ import annotations

import argparse
import importlib
import json
import subprocess
import sys
from pathlib import Path

from playwright_runner.chunk_orchestrator import (
    build_context_chunk_prompt,
    build_final_chunk_prompt,
    run_chunk_plan,
    split_text_into_chunks,
)
from playwright_runner.diagnostics import enable_network_logging, save_failure_diagnostics
from playwright_runner.prompt_contracts import build_prompt_text, extract_json_payload
from playwright_runner.recovery import refresh_chat, start_new_chat_if_available
from playwright_runner.stage_runner import run_stage_once, write_stage_outputs
from playwright_runner.visual_review_prompt import (
    FINAL_CHUNK_DIRECTIVE,
    SINGLE_MESSAGE_REVIEW_DIRECTIVE,
    build_chunked_review_payload,
    compact_chatgpt_candidate_context,
    compact_json_text,
)
from compact_chatgpt_visual_review import compact_instructions
from visual_factor_scoring import mobile_content_overflow_audit


def ensure_package(module_name: str, pip_name: str | None = None):
    target = pip_name or module_name.split(".")[0]
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", target])
        return importlib.import_module(module_name)


def ensure_browser_installed() -> None:
    subprocess.check_call([sys.executable, "-m", "playwright", "install", "chromium"])


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a named Playwright stage against ChatGPT as guest.")
    parser.add_argument("--stage-name", default="generic")
    parser.add_argument("--input-file", required=True)
    parser.add_argument("--instructions-file")
    parser.add_argument("--context-file")
    parser.add_argument("--output-file", required=True)
    parser.add_argument("--parsed-output-file")
    parser.add_argument("--metadata-output-file")
    parser.add_argument("--expect-json", action="store_true")
    parser.add_argument("--expect-review-score", action="store_true")
    parser.add_argument("--fail-if-invalid-json", action="store_true")
    parser.add_argument("--response-mode", default="text", choices=["text", "markdown", "json"])
    parser.add_argument("--url", default="https://chatgpt.com/")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--timeout-ms", type=int, default=60000)
    parser.add_argument("--wait-seconds", type=int, default=60)
    parser.add_argument("--post-response-wait-seconds", type=int, default=10)
    parser.add_argument("--response-settle-seconds", type=int, default=8)
    parser.add_argument("--max-settle-wait-seconds", type=int, default=180)
    parser.add_argument("--user-data-dir", default=".playwright-chatgpt-profile")
    parser.add_argument("--omit-sections", default="")
    parser.add_argument("--start-new-chat", action="store_true")
    parser.add_argument("--refresh-before-send", action="store_true")
    parser.add_argument("--allow-retry", action="store_true")
    parser.add_argument("--refresh-before-retry", action="store_true")
    parser.add_argument("--network-log", action="store_true")
    parser.add_argument("--network-log-file", default="chatgpt_network.log")
    parser.add_argument("--error-screenshot", default="chatgpt_playwright_error.png")
    parser.add_argument("--success-screenshot", help="Save a full-page screenshot after a valid response")
    parser.add_argument("--image-file", action="append", help="Optional local image to attach to this one ChatGPT message; may be repeated")
    parser.add_argument("--chunks", type=int, default=1)
    parser.add_argument("--chunk-mode", choices=["none", "map_reduce", "finalize_on_last_chunk", "legacy"], default="none")
    parser.add_argument(
        "--duckai-style-prompt",
        action="store_true",
        help="Use Duck.ai's rubric/context/final-scorecard message sequence, capped at 4,480 characters per message",
    )
    parser.add_argument(
        "--duckai-single-prompt",
        action="store_true",
        help="Use a condensed Duck.ai v28 rubric and candidate context in one message capped at 4,480 characters",
    )
    parser.add_argument("--dedupe-review-prompt", action="store_true",
                        help="Remove repeated complete sentences and known redundant summaries while retaining unique rubric details and context")
    parser.add_argument("--compact-review-instructions", action="store_true",
                        help="Remove duplicated checklist, Python-owned score math, and repeated output prose while preserving factor-specific rubric criteria")
    parser.add_argument("--no-response-followup", action="store_true",
                        help="Do not send an extra message if the first assistant response is empty or incomplete")
    return parser.parse_args()


def run() -> int:
    args = parse_args()
    playwright_sync_api = ensure_package("playwright.sync_api")
    sync_playwright = playwright_sync_api.sync_playwright

    input_file = Path(args.input_file).expanduser().resolve()
    instructions_file = Path(args.instructions_file).expanduser().resolve() if args.instructions_file else None
    context_file = Path(args.context_file).expanduser().resolve() if args.context_file else None
    output_file = Path(args.output_file).expanduser().resolve()
    parsed_output_file = Path(args.parsed_output_file).expanduser().resolve() if args.parsed_output_file else None
    metadata_output_file = Path(args.metadata_output_file).expanduser().resolve() if args.metadata_output_file else None
    user_data_dir = Path(args.user_data_dir).expanduser().resolve()
    network_log_file = Path(args.network_log_file).expanduser().resolve()
    error_screenshot = Path(args.error_screenshot).expanduser().resolve() if args.error_screenshot else None
    success_screenshot = Path(args.success_screenshot).expanduser().resolve() if args.success_screenshot else None
    image_files = [Path(path).expanduser().resolve() for path in (args.image_file or [])]

    omit_sections = [s.strip() for s in args.omit_sections.split(",") if s.strip()]
    input_text, instructions_text = build_prompt_text(input_file, instructions_file=instructions_file, omit_sections=omit_sections)

    dedupe_review_prompt = bool(args.dedupe_review_prompt and context_file is not None and context_file.exists())
    deduplication_metadata = {}
    instruction_compaction_metadata = {}
    duckai_style_messages = None
    source_context_chars = 0
    compact_context_chars = 0
    if dedupe_review_prompt:
        if args.compact_review_instructions:
            before_chars = len(instructions_text.strip())
            instructions_text = compact_instructions(instructions_text)
            instruction_compaction_metadata = {
                "instruction_compaction_enabled": True,
                "instruction_chars_before_compaction": before_chars,
                "instruction_chars_after_compaction": len(instructions_text),
                "instruction_chars_removed_by_compaction": max(0, before_chars - len(instructions_text)),
            }
        source_context = json.loads(context_file.read_text(encoding="utf-8"))
        source_context_text = json.dumps(source_context, ensure_ascii=False, separators=(",", ":"))
        source_context_chars = len(source_context_text)
        compact_context = compact_chatgpt_candidate_context(
            source_context,
            mobile_overflow=mobile_content_overflow_audit(source_context.get("script_audit") or {}),
        )
        context_text = compact_json_text(compact_context)
        compact_context_chars = len(context_text)
        prompt_text, deduplication_metadata = build_chunked_review_payload(
            instructions_text, context_text, input_text
        )
        instructions_text = (
            FINAL_CHUNK_DIRECTIVE
            if args.chunk_mode != "none" and args.chunks > 1
            else SINGLE_MESSAGE_REVIEW_DIRECTIVE
        )
    else:
        prompt_parts = []
        if context_file is not None and context_file.exists():
            context_text = context_file.read_text(encoding="utf-8").strip()
            if context_text:
                prompt_parts.append("Structured context:\n" + context_text)
        prompt_parts.append(input_text)
        prompt_text = "\n\n".join([p for p in prompt_parts if p]).strip()

    if args.duckai_style_prompt and args.duckai_single_prompt:
        raise ValueError("Choose either Duck.ai-style chunked prompting or the capped single-message prompt.")

    if args.duckai_single_prompt:
        if context_file is None or not context_file.exists():
            raise ValueError("The capped single-message prompt requires a candidate context file.")
        from duckai_file_playwright_anonymous_ci import (
            DUCKAI_MAX_MESSAGE_CHARS,
            build_duckai_single_message_prompt,
            compact_single_message_context,
        )

        source_context = json.loads(context_file.read_text(encoding="utf-8"))
        source_context_text = json.dumps(source_context, ensure_ascii=False, separators=(",", ":"))
        source_context_chars = len(source_context_text)
        compact_context_chars = len(compact_single_message_context(source_context))
        prompt_text = build_duckai_single_message_prompt(source_context, DUCKAI_MAX_MESSAGE_CHARS)
        submitted_prompt_text = prompt_text
        instructions_text = ""
    elif args.duckai_style_prompt:
        if context_file is None or not context_file.exists():
            raise ValueError("Duck.ai-style ChatGPT prompting requires a candidate context file.")
        from duckai_file_playwright_anonymous_ci import (
            DUCKAI_MAX_MESSAGE_CHARS,
            build_duckai_assessment_messages,
            compact_candidate_context as compact_duckai_candidate_context,
        )

        source_context = json.loads(context_file.read_text(encoding="utf-8"))
        source_context_text = json.dumps(source_context, ensure_ascii=False, separators=(",", ":"))
        source_context_chars = len(source_context_text)
        compact_context = compact_duckai_candidate_context(source_context)
        context_text = json.dumps(compact_context, ensure_ascii=False, separators=(",", ":"))
        compact_context_chars = len(context_text)
        duckai_style_messages = build_duckai_assessment_messages(compact_context)
        message_texts = [message for _, message in duckai_style_messages]
        too_long = [len(message) for message in message_texts if len(message) > DUCKAI_MAX_MESSAGE_CHARS]
        if too_long:
            raise ValueError(
                f"Duck.ai-style ChatGPT message exceeded the {DUCKAI_MAX_MESSAGE_CHARS}-character cap: {too_long}"
            )
        prompt_text = "\n\n".join(message_texts)
        instructions_text = ""
        submitted_prompt_text = ""
    else:
        submitted_prompt_text = (
            f"{instructions_text}\n\n{prompt_text}" if instructions_text else prompt_text
        )

    if duckai_style_messages is not None:
        pass
    elif args.duckai_single_prompt:
        message_texts = [submitted_prompt_text]
    elif args.chunk_mode != "none" and args.chunks > 1:
        input_chunks = split_text_into_chunks(
            prompt_text, args.chunks, preserve_words=dedupe_review_prompt
        )
        total_chunks = len(input_chunks)
        message_texts = [
            build_context_chunk_prompt(chunk, index, total_chunks)
            if index < total_chunks
            else build_final_chunk_prompt(chunk, index, total_chunks, instructions_text)
            for index, chunk in enumerate(input_chunks, start=1)
        ]
    else:
        message_texts = [submitted_prompt_text]

    image_manifest = [
        {"filename": path.name, "bytes": path.stat().st_size}
        for path in image_files
        if path.is_file()
    ]
    sent_message_chars = [len(message) for message in message_texts]
    request_manifest = {
        "provider": "ChatGPT",
        "chunk_mode": args.chunk_mode,
        "message_count": len(message_texts),
        "message_chars": sent_message_chars,
        "total_sent_user_chars": sum(sent_message_chars),
        "max_sent_user_message_chars": max(sent_message_chars, default=0),
        "request_payload_chars": len(prompt_text),
        "source_context_chars": source_context_chars,
        "compact_context_chars": compact_context_chars,
        "context_chars_removed": max(0, source_context_chars - compact_context_chars),
        "image_count": len(image_manifest),
        "images": image_manifest,
        "prompt_strategy": (
            "duckai_rubric_then_evidence"
            if duckai_style_messages is not None
            else "duckai_v28_single_message"
            if args.duckai_single_prompt
            else "standard"
        ),
    }
    manifest_path = output_file.parent / "request-manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(request_manifest | deduplication_metadata | instruction_compaction_metadata, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(
        "ChatGPT request size: "
        f"messages={len(message_texts)}, message_chars={sent_message_chars}, "
        f"total_text_chars={sum(sent_message_chars)}, images={len(image_manifest)}"
    )

    if dedupe_review_prompt and args.chunk_mode == "none" and args.chunks == 1:
        prompt_record = output_file.parent / "deduplicated-single-message.txt"
        prompt_record.parent.mkdir(parents=True, exist_ok=True)
        prompt_record.write_text(submitted_prompt_text + "\n", encoding="utf-8")
        (output_file.parent / "single-message-submission-metadata.json").write_text(
            json.dumps(
                {
                    "request_payload_chars": len(prompt_text),
                    "sent_user_message_chars": len(submitted_prompt_text),
                    "image_files": [path.name for path in image_files],
                    "prompt_messages": 1,
                    **deduplication_metadata,
                    **instruction_compaction_metadata,
                },
                indent=2,
                ensure_ascii=False,
            ) + "\n",
            encoding="utf-8",
        )

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(user_data_dir),
            headless=args.headless,
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = context.pages[0] if context.pages else context.new_page()
        try:
            enable_network_logging(page, network_log_file, enabled=args.network_log)
            page.goto(args.url, wait_until="domcontentloaded", timeout=args.timeout_ms)

            if args.refresh_before_send:
                refresh_chat(page, args.timeout_ms)

            started_new_chat = False
            if args.start_new_chat:
                started_new_chat = start_new_chat_if_available(page, args.timeout_ms)

            if duckai_style_messages is not None:
                acknowledgements = []
                chunk_metadata = []
                for index, (label, message) in enumerate(duckai_style_messages, start=1):
                    is_final = index == len(duckai_style_messages)
                    chunk_response, stage_metadata = run_stage_once(
                        page=page,
                        timeout_ms=args.timeout_ms,
                        prompt_text=message,
                        wait_seconds=args.wait_seconds,
                        post_response_wait_seconds=args.post_response_wait_seconds,
                        response_settle_seconds=args.response_settle_seconds,
                        max_settle_wait_seconds=args.max_settle_wait_seconds,
                        allow_retry=False,
                        stage_name=f"{args.stage_name}_{label.replace(' ', '_')}",
                        error_screenshot=error_screenshot,
                        image_files=image_files if is_final else [],
                        expect_review_score=bool(args.expect_review_score and is_final),
                        provider="ChatGPT",
                        allow_new_chat_fallback=False,
                        allow_response_followup=False,
                    )
                    chunk_metadata.append(stage_metadata)
                    if is_final:
                        response_text = chunk_response
                    else:
                        expected_ack = f"ACK {index}/{len(duckai_style_messages)}"
                        if expected_ack not in chunk_response.upper():
                            raise RuntimeError(
                                f"ChatGPT did not acknowledge {label}; remaining context and screenshots were not sent."
                            )
                        acknowledgements.append(expected_ack)
                run_metadata = {
                    "attempt": 1,
                    "retry_count": 0,
                    "used_retry": False,
                    "page_refreshed": bool(args.refresh_before_send),
                    "thread_reused": not started_new_chat,
                    "new_chat_started": started_new_chat,
                    "chunk_mode": "duckai_rubric_then_evidence",
                    "chunks": len(duckai_style_messages),
                    "chunk_payload_chars": [len(message) for message in message_texts],
                    "total_chunked_payload_chars": sum(map(len, message_texts)),
                    "context_acknowledgements": acknowledgements,
                    "images_attached_on_final_chunk": bool(image_files),
                    "chunk_stage_metadata": chunk_metadata,
                    **request_manifest,
                }
            elif args.chunk_mode != "none" and args.chunks > 1:
                chunk_metadata = {}
                response_text = run_chunk_plan(
                    page=page,
                    prompt_text=prompt_text,
                    instructions_text=instructions_text,
                    chunks=args.chunks,
                    mode=args.chunk_mode,
                    timeout_ms=args.timeout_ms,
                    wait_seconds=args.wait_seconds,
                    post_response_wait_seconds=args.post_response_wait_seconds,
                    response_settle_seconds=args.response_settle_seconds,
                    max_settle_wait_seconds=args.max_settle_wait_seconds,
                    image_files=image_files,
                    expect_review_score=bool(args.expect_review_score),
                    preserve_thread_context=dedupe_review_prompt,
                    chunk_metadata=chunk_metadata,
                )
                final_stage_metadata = chunk_metadata.pop("final_stage_metadata", {})
                run_metadata = {
                    "attempt": 1,
                    "retry_count": 0,
                    "used_retry": False,
                    "page_refreshed": bool(args.refresh_before_send),
                    "thread_reused": not started_new_chat,
                    "new_chat_started": started_new_chat,
                    "chunk_mode": args.chunk_mode,
                    "chunks": args.chunks,
                    "dedupe_review_prompt": dedupe_review_prompt,
                    **deduplication_metadata,
                    "images_attached_on_final_chunk": bool(image_files),
                    "request_payload_chars": len(prompt_text),
                    "total_sent_user_chars": sum(chunk_metadata.get("sent_message_chars", [])),
                    "max_sent_user_message_chars": max(chunk_metadata.get("sent_message_chars", [0])),
                    **request_manifest,
                    **final_stage_metadata,
                    **chunk_metadata,
                }
            else:
                response_text, run_metadata = run_stage_once(
                    page=page,
                    timeout_ms=args.timeout_ms,
                    prompt_text=submitted_prompt_text,
                    wait_seconds=args.wait_seconds,
                    post_response_wait_seconds=args.post_response_wait_seconds,
                    response_settle_seconds=args.response_settle_seconds,
                    max_settle_wait_seconds=args.max_settle_wait_seconds,
                    allow_retry=args.allow_retry,
                    refresh_before_retry=args.refresh_before_retry,
                    allow_response_followup=not args.no_response_followup,
                    stage_name=args.stage_name,
                    error_screenshot=error_screenshot,
                    image_files=image_files,
                    expect_review_score=bool(args.expect_review_score),
                )
                run_metadata["page_refreshed"] = bool(run_metadata.get("page_refreshed")) or bool(args.refresh_before_send)
                run_metadata["thread_reused"] = bool(run_metadata.get("thread_reused", True)) and not started_new_chat
                run_metadata["new_chat_started"] = bool(run_metadata.get("new_chat_started", False)) or started_new_chat
                run_metadata["request_payload_chars"] = len(prompt_text)
                run_metadata["sent_user_message_chars"] = len(submitted_prompt_text)
                run_metadata["chunks"] = 1
                run_metadata["dedupe_review_prompt"] = dedupe_review_prompt
                run_metadata.update(deduplication_metadata)
                run_metadata.update(instruction_compaction_metadata)
                run_metadata.update(request_manifest)
            run_metadata["final_url"] = page.url

            if args.expect_json and args.fail_if_invalid_json and extract_json_payload(response_text) is None:
                raise RuntimeError(f"Stage {args.stage_name} expected valid JSON but did not receive it.")

            if success_screenshot is not None:
                success_screenshot.parent.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(success_screenshot), full_page=True, timeout=args.timeout_ms)
                try:
                    run_metadata["success_screenshot"] = success_screenshot.relative_to(Path.cwd()).as_posix()
                except ValueError:
                    run_metadata["success_screenshot"] = str(success_screenshot)

            write_stage_outputs(
                response_text=response_text,
                output_file=output_file,
                metadata_output_file=metadata_output_file,
                parsed_output_file=parsed_output_file,
                stage_name=args.stage_name,
                expect_json=bool(args.expect_json),
                run_metadata=run_metadata,
                response_mode=args.response_mode,
            )
        except Exception:
            save_failure_diagnostics(page, error_screenshot)
            raise
        finally:
            context.close()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except Exception as exc:
        msg = str(exc).lower()
        if "executable doesn't exist" in msg or "please run the following command to download new browsers" in msg:
            ensure_browser_installed()
            raise SystemExit(run())
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1)
