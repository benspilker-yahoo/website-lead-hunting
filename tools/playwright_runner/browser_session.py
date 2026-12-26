from __future__ import annotations

import json
import re
import time
from pathlib import Path
from urllib.parse import urlsplit


def first_visible_locator(page, selectors: list[str], timeout_ms: int):
    # Keep selector probing quick; we loop repeatedly in callers, so long
    # per-selector waits only add latency without improving reliability.
    per_selector_timeout = min(700, max(250, int(timeout_ms / max(1, len(selectors)))))
    for selector in selectors:
        locator = page.locator(selector).first
        try:
            locator.wait_for(state="visible", timeout=per_selector_timeout)
            return locator
        except Exception:
            continue
    return None


def dismiss_blocking_modals(page) -> None:
    modal_selectors = [
        "#modal-moonshine-nux-v2",
        "[data-testid='modal-moonshine-nux-v2']",
    ]
    close_selectors = [
        "button[aria-label='Close']",
        "button:has-text('Close')",
        "button:has-text('Got it')",
        "button:has-text('Continue')",
        "button:has-text('Skip')",
        "button:has-text('Done')",
    ]
    for modal_selector in modal_selectors:
        modal = page.locator(modal_selector).first
        try:
            if modal.count() == 0 or not modal.is_visible():
                continue
        except Exception:
            continue
        try:
            page.keyboard.press("Escape")
            page.wait_for_timeout(200)
        except Exception:
            pass
        for close_selector in close_selectors:
            try:
                btn = modal.locator(close_selector).first
                if btn.count() > 0 and btn.is_visible():
                    try:
                        btn.click(timeout=1500)
                    except Exception:
                        handle = btn.element_handle()
                        if handle is not None:
                            handle.evaluate("(el) => el.click()")
                    page.wait_for_timeout(250)
                    break
            except Exception:
                continue


def find_chat_composer(page, timeout_ms: int, provider: str = "ChatGPT"):
    if provider == "Duck.ai":
        selectors = [
            "textarea[name='user-prompt']",
            "textarea[aria-label='Ask anything privately']",
            "[data-testid='duckai-chat-input'] textarea",
        ]
    else:
        selectors = [
            "#prompt-textarea",
            "[data-testid='prompt-textarea']",
            "textarea[data-testid='prompt-textarea']",
            "form textarea#prompt-textarea",
            "form textarea[placeholder*='Message']",
            "form textarea",
            "textarea[placeholder*='Message']",
            "textarea[aria-label*='Message']",
            "textarea",
            "[contenteditable='true'][id*='prompt']",
            "[contenteditable='true'][data-testid*='prompt']",
            "[contenteditable='true'][data-lexical-editor='true']",
            "[contenteditable='true'][aria-label*='Message']",
            "[contenteditable='true'][role='textbox']",
            "div[contenteditable='true'][role='textbox']",
        ]
    deadline = time.time() + max(1.0, timeout_ms / 1000.0)
    while time.time() < deadline:
        dismiss_blocking_modals(page)
        composer = first_visible_locator(page, selectors, timeout_ms=min(2500, max(1000, timeout_ms)))
        if composer is not None:
            try:
                if composer.is_enabled():
                    return composer
            except Exception:
                return composer
        page.wait_for_timeout(350)
    return None


def assistant_turns(page, provider: str = "ChatGPT"):
    if provider == "Duck.ai":
        selectors = [
            "[id*='-assistant-message-'][data-activeresponse='true']",
            "[id*='-assistant-message-']:not([id^='heading-'])",
            "[data-testid^='duckai-assistant-message-']",
            "[data-testid*='assistant-message']",
        ]
    else:
        selectors = [
            "[data-testid^='conversation-turn-'][data-turn='assistant'] [data-message-author-role='assistant']",
            "[data-testid^='conversation-turn-'][data-turn='assistant']",
            "[data-message-author-role='assistant']",
            # ChatGPT's anonymous mobile shell uses this attribute on message list items.
            "[data-message-role='assistant']",
        ]
    for selector in selectors:
        locator = page.locator(selector)
        try:
            if locator.count() > 0:
                return locator
        except Exception:
            continue
    return page.locator(selectors[0])


def extract_response_text(assistant_messages, before_count: int, before_last_text: str) -> str:
    def _normalize(text: str) -> str:
        cleaned = (text or "").strip()
        cleaned = re.sub(r"^\s*chatgpt\s+said:\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"^\s*chatgpt\s*:\s*", "", cleaned, flags=re.IGNORECASE)
        return cleaned.strip()

    after_count = assistant_messages.count()
    if after_count == 0:
        return ""

    # The ChatGPT anonymous shell may append empty assistant list items after a
    # completed response (for example, for stopped/continuation UI state). Walk
    # newest to oldest and return the latest actual message text instead of
    # treating the final empty list item as an empty response.
    start = min(before_count, after_count - 1) if after_count > before_count else 0
    for index in range(after_count - 1, start - 1, -1):
        try:
            text = _normalize(assistant_messages.nth(index).inner_text())
        except Exception:
            continue
        if text and text != before_last_text and not looks_like_non_answer_text(text):
            return text
    return ""


def looks_like_non_answer_text(text: str) -> bool:
    lowered = (text or "").strip().lower()
    if not lowered:
        return True
    # Duck.ai renders an empty assistant turn as the literal accessible label
    # "Duck.ai said" while the chat stream is still open. Do not mistake that
    # placeholder (or its title-generation status) for a completed response.
    placeholder_text = lowered.replace("…", "...")
    # The active Duck.ai assistant node can expose both its accessible label
    # and title-generation status as one string, e.g. "Duck.ai said\nGenerating
    # title...". Treat that combined empty-turn state as a placeholder too, or
    # the runner returns immediately and rejects it as a missing scorecard.
    placeholder_text = re.sub(r"^duck\.ai said\s*", "", placeholder_text).strip()
    if placeholder_text in {"", "generating title", "generating title..."}:
        return True
    blocked_markers = [
        "i hit an internal automation issue while generating a response",
        "please send your message again",
        "new session started",
    ]
    return any(marker in lowered for marker in blocked_markers)


def set_composer_text(composer, text: str) -> None:
    handle = composer.element_handle()
    if handle is None:
        raise RuntimeError("Failed to resolve composer element.")
    handle.evaluate(
        """(el, value) => {
            const isEditable = el.getAttribute('contenteditable') === 'true' || el.isContentEditable;
            if (isEditable) {
                el.focus();
                el.textContent = '';
                const lines = value.split('\\n');
                for (let i = 0; i < lines.length; i++) {
                    if (i > 0) el.appendChild(document.createElement('br'));
                    el.appendChild(document.createTextNode(lines[i]));
                }
                el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: value }));
                el.dispatchEvent(new Event('change', { bubbles: true }));
                return;
            }
            el.focus();
            el.value = value;
            el.dispatchEvent(new Event('input', { bubbles: true }));
            el.dispatchEvent(new Event('change', { bubbles: true }));
        }""",
        text,
    )


def attach_image_files(page, image_paths: list[Path], timeout_ms: int = 15000,
                       provider: str = "ChatGPT") -> list[dict]:
    """Attach one or more local images through ChatGPT's visible composer file input."""
    image_paths = [path.expanduser().resolve() for path in image_paths]
    if not image_paths:
        return []
    for image_path in image_paths:
        if not image_path.is_file():
            raise FileNotFoundError(f"Image attachment does not exist: {image_path}")
        if image_path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
            raise ValueError("ChatGPT image attachments must be PNG, JPEG, or WebP files")

    uploaded: list[dict] = []
    for image_path in image_paths:
        if provider == "Duck.ai":
            attachment_inputs = page.locator("[data-testid='image-root']")
            baseline_count = attachment_inputs.count()
            file_inputs = page.locator("input[type='file'][name='upload']")
            if file_inputs.count() == 0:
                file_inputs = page.locator("input[type='file']")
            if file_inputs.count() == 0:
                raise RuntimeError("Duck.ai did not expose a file input for image attachments")

            # Record upload transport metadata without recording image bytes, request
            # bodies, cookies, or query-string credentials. UI preview alone is not
            # treated as proof that the server accepted the image.
            transport = {}
            def on_upload_request(request):
                if request.method.upper() not in {"POST", "PUT", "PATCH"}:
                    return
                parsed = urlsplit(request.url)
                try:
                    payload_bytes = len(request.post_data_buffer or b"")
                except Exception:
                    payload_bytes = None
                transport[id(request)] = {
                    "method": request.method.upper(),
                    "host": parsed.hostname or "",
                    "path": parsed.path,
                    "resource_type": request.resource_type,
                    "request_body_bytes": payload_bytes,
                    "response_status": None,
                    "finished": False,
                    "failure": None,
                }
            def on_upload_response(response):
                item = transport.get(id(response.request))
                if item is not None:
                    item["response_status"] = response.status
            def on_upload_finished(request):
                item = transport.get(id(request))
                if item is not None:
                    item["finished"] = True
            def on_upload_failed(request):
                item = transport.get(id(request))
                if item is not None:
                    item["failure"] = request.failure or "unknown"
            page.on("request", on_upload_request)
            page.on("response", on_upload_response)
            page.on("requestfinished", on_upload_finished)
            page.on("requestfailed", on_upload_failed)
            try:
                file_inputs.last.set_input_files([str(image_path)], timeout=timeout_ms)
                deadline = time.time() + max(1, timeout_ms / 1000)
                confirmed = None
                expected_label = f"Open {image_path.name}"
                while time.time() < deadline:
                    attachments = page.locator("[data-testid='image-root']")
                    try:
                        for index in range(baseline_count, attachments.count()):
                            item = attachments.nth(index)
                            label = item.get_attribute("aria-label") or ""
                            if label == expected_label and item.is_visible():
                                confirmed = item
                                break
                    except Exception:
                        pass
                    if confirmed is not None:
                        break
                    page.wait_for_timeout(250)
                if confirmed is None:
                    raise RuntimeError(f"Duck.ai did not confirm attached image {image_path.name}")
                page.wait_for_timeout(1000)
            finally:
                page.remove_listener("request", on_upload_request)
                page.remove_listener("response", on_upload_response)
                page.remove_listener("requestfinished", on_upload_finished)
                page.remove_listener("requestfailed", on_upload_failed)
            transport_events = list(transport.values())
            transmitted = any(
                item.get("finished") and item.get("response_status") is not None
                and 200 <= item["response_status"] < 300
                and (item.get("request_body_bytes") or 0) > 0
                for item in transport_events
            )
            uploaded.append({
                "status": "uploaded",
                "filename": image_path.name,
                "uploaded_filename": image_path.name,
                "bytes": image_path.stat().st_size,
                "confirmation": "duckai-image-root",
                "transport_status": "confirmed" if transmitted else "unverified",
                "transport_requests": transport_events,
            })
            page.wait_for_timeout(300)
            continue

        attachment_inputs = page.locator("input[name='imageAttachments']")
        baseline_count = 0
        if attachment_inputs.count():
            try:
                baseline_count = len(json.loads(attachment_inputs.first.evaluate("el => el.value") or "[]"))
            except Exception:
                baseline_count = 0

        file_inputs = page.locator("input[type='file']")
        if file_inputs.count() == 0:
            plus_selectors = [
                "button[data-testid='composer-plus-btn']",
                "button[aria-label*='Attach']",
                "button[aria-label*='attach']",
                "button[aria-label*='Upload']",
                "button[aria-label*='upload']",
            ]
            clicked = False
            for selector in plus_selectors:
                candidate = page.locator(selector).first
                try:
                    if candidate.count() and candidate.is_visible() and candidate.is_enabled():
                        candidate.click(timeout=2000)
                        clicked = True
                        break
                except Exception:
                    continue
            if not clicked:
                raise RuntimeError("Could not find a visible ChatGPT attachment control")
            deadline = time.time() + max(1, timeout_ms / 1000)
            while time.time() < deadline and file_inputs.count() == 0:
                page.wait_for_timeout(250)

        if file_inputs.count() == 0:
            raise RuntimeError("ChatGPT did not expose a file input after opening the attachment menu")
        input_count = file_inputs.count()
        selected = file_inputs.nth(input_count - 1)
        selected.set_input_files([str(image_path)], timeout=timeout_ms)

        deadline = time.time() + max(1, timeout_ms / 1000)
        confirmed = None
        while time.time() < deadline:
            try:
                attachment_inputs = page.locator("input[name='imageAttachments']")
                pending_inputs = page.locator("input[name='pendingImageUploads']")
                if attachment_inputs.count():
                    attachments = json.loads(attachment_inputs.first.evaluate("el => el.value") or "[]")
                    pending = (json.loads(pending_inputs.first.evaluate("el => el.value") or "[]")
                               if pending_inputs.count() else [])
                    if len(attachments) > baseline_count:
                        item = attachments[baseline_count]
                        if (isinstance(item, dict) and item.get("fileId") and not pending):
                            confirmed = item
                            break
            except Exception:
                pass
            page.wait_for_timeout(250)
        if confirmed is None:
            raise RuntimeError(f"ChatGPT did not confirm uploaded image {image_path.name} in its composer")

        uploaded.append({"status": "uploaded", "filename": image_path.name,
                         "uploaded_filename": confirmed.get("name"),
                         "bytes": image_path.stat().st_size, "file_id": confirmed.get("fileId"),
                         "width": confirmed.get("width"), "height": confirmed.get("height"),
                         "file_input_count": input_count})
        page.wait_for_timeout(500)
    return uploaded


def attach_image_file(page, image_path: Path, timeout_ms: int = 15000) -> dict:
    """Backward-compatible single-image helper."""
    return attach_image_files(page, [image_path], timeout_ms=timeout_ms)[0]


def send_prompt(page, composer, prompt_text: str, provider: str = "ChatGPT") -> None:
    dismiss_blocking_modals(page)
    try:
        composer.click(timeout=3000)
    except Exception:
        composer.click(force=True, timeout=3000)
    if provider == "Duck.ai":
        # Duck.ai uses a React-controlled textarea. Setting its value through
        # element.value plus synthetic events can leave React state empty, so
        # the image attachments are sent without the assessment instructions.
        composer.fill(prompt_text, timeout=5000)
        observed_text = composer.evaluate("el => el.value || el.innerText || ''")
        if observed_text.strip() != prompt_text.strip():
            raise RuntimeError("Duck.ai composer did not retain the complete assessment prompt")
        user_selectors = [
            "[id*='-user-message-']",
            "[data-testid*='duckai-user-message']",
            "[data-testid*='user-message']",
        ]
        baseline_user_count = 0
        active_user_selector = None
        for user_selector in user_selectors:
            try:
                count = page.locator(user_selector).count()
            except Exception:
                count = 0
            if count:
                active_user_selector = user_selector
                baseline_user_count = count
                break

        def duckai_turn_was_submitted() -> bool:
            for user_selector in user_selectors:
                messages = page.locator(user_selector)
                try:
                    if messages.count() <= baseline_user_count:
                        continue
                    sent_text = messages.last.inner_text(timeout=1000).strip()
                    normalize = lambda value: " ".join(value.split())
                    # Duck.ai decorates and reformats rendered user turns, and
                    # long messages with attachments may not round-trip as one
                    # exact text string. A newly added turn containing a
                    # stable prompt prefix is sufficient to confirm submission.
                    prompt_prefix = normalize(prompt_text)[:160]
                    if prompt_prefix and prompt_prefix in normalize(sent_text):
                        return True
                except Exception:
                    continue
            try:
                return not active_user_selector and not composer.input_value().strip()
            except Exception:
                return False

        send_selectors = [
            "[data-testid='duckai-chat-input'] button[aria-label='Ask']",
            "[data-testid='duckai-chat-input'] button[aria-label='Send']",
            "button[aria-label='Ask']",
            "button[aria-label='Send']",
            "button[aria-label*='Send']",
        ]
    else:
        set_composer_text(composer, prompt_text)
        send_selectors = [
            "button[data-testid='send-button']",
            "button[aria-label*='Send']:not([data-testid='composer-plus-btn'])",
            "button[aria-label*='send']:not([data-testid='composer-plus-btn'])",
            "form button:not([data-testid='composer-plus-btn']):has(svg[data-icon='arrow-up'])",
        ]
    deadline = time.time() + 15
    while time.time() < deadline:
        for selector in send_selectors:
            btn = page.locator(selector).first
            try:
                if btn.count() == 0 or not btn.is_visible() or not btn.is_enabled():
                    continue
                btn.click(timeout=2000)
                if provider == "Duck.ai":
                    # Require a new rendered user turn, not merely a matching
                    # older turn or an enabled-looking composer button.
                    deadline = time.time() + 12
                    while time.time() < deadline:
                        if duckai_turn_was_submitted():
                            return
                        page.wait_for_timeout(300)
                    raise RuntimeError(
                        "Duck.ai did not add a new user turn containing the assessment prompt; the message may exceed its limit"
                    )
                return
            except Exception:
                continue
        page.wait_for_timeout(300)
    composer.press("Enter")
    if provider == "Duck.ai":
        deadline = time.time() + 12
        while time.time() < deadline:
            if duckai_turn_was_submitted():
                return
            page.wait_for_timeout(300)
        raise RuntimeError(
            "Duck.ai did not submit the assessment prompt after the Enter fallback; check its message-size limit"
        )


def wait_for_valid_response(
    page,
    assistant_messages,
    before_count: int,
    before_last_text: str,
    wait_seconds: int,
    provider: str = "ChatGPT",
) -> str:
    deadline = time.time() + max(1, wait_seconds)
    while time.time() < deadline:
        if provider == "Duck.ai":
            try:
                body = page.locator("body").inner_text(timeout=1000).lower()
                if "duck.ai is temporarily unavailable" in body:
                    raise RuntimeError("Duck.ai service returned temporarily unavailable.")
            except RuntimeError:
                raise
            except Exception:
                pass
            # Duck.ai may expose transient assistant text (including its
            # hidden "Duck.ai said" label and title-generation status) before
            # the chat stream completes. Do not accept any text while its
            # stop-generation control is visible; otherwise a placeholder can
            # be mistaken for the final response and fail scorecard checks.
            try:
                generating = page.locator(
                    "button[aria-label*='Stop'], button[data-testid*='stop']"
                ).first.is_visible()
            except Exception:
                generating = False
            if generating:
                page.wait_for_timeout(1000)
                continue
        text = extract_response_text(assistant_messages, before_count, before_last_text)
        lowered = text.lower()
        if text and "something went wrong" not in lowered and not looks_like_non_answer_text(text):
            return text
        page.wait_for_timeout(1000)
    return ""


def stabilize_response(
    page,
    assistant_messages,
    post_response_wait_seconds: int,
    response_settle_seconds: int,
    max_settle_wait_seconds: int,
    provider: str = "ChatGPT",
) -> str:
    if post_response_wait_seconds > 0:
        page.wait_for_timeout(post_response_wait_seconds * 1000)
    stable_for = 0
    waited = 0
    previous = ""
    while waited < max_settle_wait_seconds:
        stop_visible = False
        try:
            if provider == "Duck.ai":
                stop_visible = page.locator(
                    "button[aria-label*='Stop'], button[data-testid*='stop']"
                ).first.is_visible()
            else:
                stop_visible = page.locator(
                    "button[data-testid='stop-button'], button:has-text('Stop generating')"
                ).first.is_visible()
        except Exception:
            pass
        try:
            current = assistant_messages.last.inner_text().strip()
        except Exception:
            current = ""
        if current and current == previous and not stop_visible:
            stable_for += 1
        else:
            stable_for = 0
        previous = current
        if stable_for >= max(1, response_settle_seconds):
            break
        page.wait_for_timeout(1000)
        waited += 1
    return previous
