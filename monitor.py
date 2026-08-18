"""Run one authenticated Xiaomi Find Device check and exit.

The recurring interval belongs to GitHub Actions. This program intentionally has
no infinite loop and never prints page text, coordinates, addresses, or secrets.
"""

from __future__ import annotations

import json
import os
import random
import re
import smtplib
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from playwright.sync_api import (
    Error as PlaywrightError,
    Page,
    TimeoutError as PlaywrightTimeoutError,
    sync_playwright,
)

from xiaomi_classifier import (
    DEFAULT_FIND_DEVICE_PHRASES,
    DEFAULT_LOCATE_BUTTON_PHRASES,
    DEFAULT_LOGIN_PHRASES,
    DEFAULT_NOT_LOCATED_PHRASES,
    DEFAULT_SUCCESS_PHRASES,
    LOCATED,
    LOGIN_REQUIRED,
    NOT_LOCATED,
    UNKNOWN,
    VALID_STATES,
    alert_fingerprint,
    build_location_fingerprint,
    classify_xiaomi_state,
)


def _bool_env(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().casefold() in {"1", "true", "yes", "on"}


def _int_env(name: str, default: int, minimum: int, maximum: int) -> int:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer.") from exc
    if not minimum <= parsed <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}.")
    return parsed


def _phrases_env(name: str, defaults: tuple[str, ...]) -> tuple[str, ...]:
    value = os.getenv(name)
    if not value:
        return defaults
    phrases = tuple(part.strip() for part in value.split("||") if part.strip())
    if not phrases:
        raise ValueError(f"{name} must contain at least one phrase.")
    return phrases


def _text_env(name: str, default: str) -> str:
    value = os.getenv(name)
    return value if value and value.strip() else default


@dataclass(frozen=True)
class Config:
    xiaomi_url: str
    device_name: str
    session_path: Path
    state_path: Path
    screenshot_path: Path
    page_timeout_ms: int
    result_timeout_ms: int
    jitter_max_seconds: int
    unknown_alert_threshold: int
    click_locate: bool
    screenshot_alerts: bool
    send_test_notification: bool
    alert_on_changed_location: bool
    not_located_phrases: tuple[str, ...]
    success_phrases: tuple[str, ...]
    login_phrases: tuple[str, ...]
    locate_button_phrases: tuple[str, ...]
    find_device_phrases: tuple[str, ...]
    telegram_bot_token: str
    telegram_chat_id: str
    found_message: str
    session_message: str
    unknown_message: str
    working_message: str
    smtp_host: str
    smtp_port: int
    smtp_username: str
    smtp_password: str
    alert_email: str
    smtp_use_ssl: bool

    @classmethod
    def from_env(cls) -> "Config":
        url = os.getenv("XIAOMI_URL", "https://i.mi.com/").strip()
        if not url.startswith("https://"):
            raise ValueError("XIAOMI_URL must use HTTPS.")

        token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        missing = [
            name
            for name, value in (
                ("TELEGRAM_BOT_TOKEN", token),
                ("TELEGRAM_CHAT_ID", chat_id),
            )
            if not value
        ]
        if missing:
            raise ValueError("Missing required environment variable(s): " + ", ".join(missing))

        device_name = os.getenv("DEVICE_NAME", "Redmi Note 14").strip() or "Redmi Note 14"
        smtp_host = os.getenv("SMTP_HOST", "").strip()
        smtp_port = _int_env("SMTP_PORT", 465 if _bool_env("SMTP_USE_SSL", False) else 587, 1, 65535)

        return cls(
            xiaomi_url=url,
            device_name=device_name,
            session_path=Path(os.getenv("XIAOMI_SESSION_PATH", "xiaomi_state.json")),
            state_path=Path(os.getenv("MONITOR_STATE_PATH", "monitor_state.json")),
            screenshot_path=Path(os.getenv("SCREENSHOT_PATH", "diagnostic.png")),
            page_timeout_ms=_int_env("PAGE_TIMEOUT_MS", 45_000, 5_000, 120_000),
            result_timeout_ms=_int_env("LOCATE_RESULT_TIMEOUT_MS", 30_000, 5_000, 120_000),
            jitter_max_seconds=_int_env("JITTER_MAX_SECONDS", 8, 0, 60),
            unknown_alert_threshold=_int_env("UNKNOWN_ALERT_THRESHOLD", 3, 1, 20),
            click_locate=_bool_env("CLICK_LOCATE", True),
            screenshot_alerts=_bool_env("SCREENSHOT_ALERTS", True),
            send_test_notification=_bool_env("SEND_TEST_NOTIFICATION", False),
            alert_on_changed_location=_bool_env("ALERT_ON_CHANGED_LOCATION", False),
            not_located_phrases=_phrases_env("NOT_LOCATED_PHRASES", DEFAULT_NOT_LOCATED_PHRASES),
            success_phrases=_phrases_env("SUCCESS_PHRASES", DEFAULT_SUCCESS_PHRASES),
            login_phrases=_phrases_env("LOGIN_PHRASES", DEFAULT_LOGIN_PHRASES),
            locate_button_phrases=_phrases_env(
                "LOCATE_BUTTON_PHRASES", DEFAULT_LOCATE_BUTTON_PHRASES
            ),
            find_device_phrases=_phrases_env("FIND_DEVICE_PHRASES", DEFAULT_FIND_DEVICE_PHRASES),
            telegram_bot_token=token,
            telegram_chat_id=chat_id,
            found_message=_text_env(
                "FOUND_MESSAGE",
                "🚨 REDMI FOUND\n\nXiaomi Find Device obtained a location. "
                "Open Xiaomi Find Device immediately.",
            ),
            session_message=_text_env(
                "SESSION_MESSAGE",
                "⚠️ Xiaomi session expired. Regenerate xiaomi_state.json and update "
                "XIAOMI_SESSION_B64.",
            ),
            unknown_message=_text_env(
                "UNKNOWN_MESSAGE",
                "⚠️ Xiaomi monitor needs attention - Xiaomi's page structure may have changed.",
            ),
            working_message=_text_env(
                "WORKING_MESSAGE",
                f"Xiaomi monitor is working - {device_name} monitoring active.",
            ),
            smtp_host=smtp_host,
            smtp_port=smtp_port,
            smtp_username=os.getenv("SMTP_USERNAME", "").strip(),
            smtp_password=os.getenv("SMTP_PASSWORD", ""),
            alert_email=os.getenv("ALERT_EMAIL", "").strip(),
            smtp_use_ssl=_bool_env("SMTP_USE_SSL", False),
        )


class Notifier:
    def __init__(self, config: Config) -> None:
        self.config = config

    def _telegram_request(self, method: str, body: bytes, content_type: str) -> bool:
        # The token is necessarily part of Telegram's bot URL. Never print an
        # exception from this request because exceptions may include that URL.
        url = f"https://api.telegram.org/bot{self.config.telegram_bot_token}/{method}"
        request = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": content_type},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=25) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if bool(payload.get("ok")):
                return True
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            pass
        print("Telegram delivery failed; credentials and response details were not logged.")
        return False

    def telegram_text(self, message: str) -> bool:
        body = urllib.parse.urlencode(
            {"chat_id": self.config.telegram_chat_id, "text": message}
        ).encode("utf-8")
        return self._telegram_request(
            "sendMessage", body, "application/x-www-form-urlencoded; charset=utf-8"
        )

    def telegram_photo(self, message: str, photo_path: Path) -> bool:
        try:
            photo = photo_path.read_bytes()
        except OSError:
            return False

        boundary = f"xiaomi-monitor-{random.getrandbits(128):032x}"
        boundary_bytes = boundary.encode("ascii")
        chunks: list[bytes] = []

        def add_field(name: str, value: str) -> None:
            chunks.extend(
                [
                    b"--" + boundary_bytes + b"\r\n",
                    f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("ascii"),
                    value.encode("utf-8"),
                    b"\r\n",
                ]
            )

        add_field("chat_id", self.config.telegram_chat_id)
        add_field("caption", message)
        chunks.extend(
            [
                b"--" + boundary_bytes + b"\r\n",
                b'Content-Disposition: form-data; name="photo"; filename="xiaomi-result.png"\r\n',
                b"Content-Type: image/png\r\n\r\n",
                photo,
                b"\r\n",
                b"--" + boundary_bytes + b"--\r\n",
            ]
        )
        return self._telegram_request(
            "sendPhoto", b"".join(chunks), f"multipart/form-data; boundary={boundary}"
        )

    def email(self, message: str) -> bool:
        values = (
            self.config.smtp_host,
            self.config.smtp_username,
            self.config.smtp_password,
            self.config.alert_email,
        )
        if not all(values):
            return False

        email = EmailMessage()
        email["Subject"] = "Xiaomi Find Device monitor alert"
        email["From"] = self.config.smtp_username
        email["To"] = self.config.alert_email
        email.set_content(message)

        try:
            if self.config.smtp_use_ssl:
                with smtplib.SMTP_SSL(
                    self.config.smtp_host,
                    self.config.smtp_port,
                    timeout=25,
                    context=ssl.create_default_context(),
                ) as client:
                    client.login(self.config.smtp_username, self.config.smtp_password)
                    client.send_message(email)
            else:
                with smtplib.SMTP(
                    self.config.smtp_host, self.config.smtp_port, timeout=25
                ) as client:
                    client.starttls(context=ssl.create_default_context())
                    client.login(self.config.smtp_username, self.config.smtp_password)
                    client.send_message(email)
            return True
        except (OSError, smtplib.SMTPException):
            print("Optional email delivery failed; credentials and server details were not logged.")
            return False

    def notify(self, message: str, photo_path: Path | None = None) -> bool:
        telegram_ok = False
        if photo_path and photo_path.is_file():
            telegram_ok = self.telegram_photo(message, photo_path)
        if not telegram_ok:
            telegram_ok = self.telegram_text(message)
        email_ok = self.email(message)
        return telegram_ok or email_ok


def default_state() -> dict[str, Any]:
    return {"status": UNKNOWN, "unknown_count": 0, "last_alert_fingerprint": ""}


def load_state(path: Path) -> dict[str, Any]:
    state = default_state()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return state

    if raw.get("status") in VALID_STATES:
        state["status"] = raw["status"]
    unknown_count = raw.get("unknown_count")
    if isinstance(unknown_count, int) and 0 <= unknown_count <= 10_000:
        state["unknown_count"] = unknown_count
    fingerprint = raw.get("last_alert_fingerprint")
    if isinstance(fingerprint, str) and re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        state["last_alert_fingerprint"] = fingerprint
    return state


def save_state(path: Path, state: dict[str, Any]) -> None:
    safe_state = {
        "status": state["status"],
        "unknown_count": int(state["unknown_count"]),
        "last_alert_fingerprint": state["last_alert_fingerprint"],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(safe_state, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    os.chmod(temporary, 0o600)
    temporary.replace(path)


def _roots(page: Page) -> list[Any]:
    roots: list[Any] = [page]
    roots.extend(frame for frame in page.frames if frame != page.main_frame)
    return roots


def safe_page_text(page: Page) -> str:
    texts: list[str] = []
    for root in _roots(page):
        try:
            text = root.locator("body").inner_text(timeout=5_000)
            if text:
                texts.append(text)
        except PlaywrightError:
            continue
    return "\n".join(texts)


def detect_map_result_evidence(page: Page) -> bool:
    # These selectors require semantic marker-like attributes and explicitly
    # exclude controls, so a "Find Location" button cannot count as success.
    selectors = (
        '[role="img"][aria-label*="device location" i]',
        '[role="img"][aria-label*="located" i]',
        'img[alt*="device location" i]',
        ':not(button):not(a)[title*="device location" i]',
        ':not(button):not(a)[aria-label*="last located" i]',
    )
    for root in _roots(page):
        for selector in selectors:
            try:
                locator = root.locator(selector)
                for index in range(min(locator.count(), 5)):
                    if locator.nth(index).is_visible():
                        return True
            except PlaywrightError:
                continue
    return False


def classify_page(page: Page, config: Config) -> tuple[str, str, bool]:
    text = safe_page_text(page)
    map_evidence = detect_map_result_evidence(page)
    status = classify_xiaomi_state(
        text,
        page.url,
        map_evidence=map_evidence,
        not_located_phrases=config.not_located_phrases,
        success_phrases=config.success_phrases,
        login_phrases=config.login_phrases,
    )
    return status, text, map_evidence


def _click_visible_phrase(root: Any, phrase: str, roles: tuple[str, ...]) -> bool:
    pattern = re.compile(rf"^\s*{re.escape(phrase)}\s*$", re.IGNORECASE)
    for role in roles:
        try:
            candidates = root.get_by_role(role, name=pattern)
            for index in range(min(candidates.count(), 5)):
                candidate = candidates.nth(index)
                if candidate.is_visible() and candidate.is_enabled():
                    candidate.click(timeout=10_000)
                    return True
        except PlaywrightError:
            continue

    try:
        candidates = root.get_by_text(pattern, exact=True)
        for index in range(min(candidates.count(), 5)):
            candidate = candidates.nth(index)
            if candidate.is_visible():
                candidate.click(timeout=10_000)
                return True
    except PlaywrightError:
        pass
    return False


def click_first_named(page: Page, phrases: tuple[str, ...], roles: tuple[str, ...]) -> bool:
    for root in _roots(page):
        for phrase in phrases:
            if _click_visible_phrase(root, phrase, roles):
                return True
    return False


def navigate_to_find_device(page: Page, config: Config) -> bool:
    current_status, _, _ = classify_page(page, config)
    if current_status in {NOT_LOCATED, LOCATED, LOGIN_REQUIRED}:
        return False
    clicked = click_first_named(page, config.find_device_phrases, ("link", "button"))
    if clicked:
        try:
            page.wait_for_timeout(2_500)
            page.wait_for_load_state("domcontentloaded", timeout=10_000)
        except PlaywrightError:
            pass
    return clicked


def select_device_if_present(page: Page, config: Config) -> bool:
    # A device may appear as an option, button, or plain list item depending on
    # Xiaomi's current UI. An exact name match avoids choosing another device.
    for root in _roots(page):
        if _click_visible_phrase(root, config.device_name, ("option", "button", "listitem")):
            try:
                page.wait_for_timeout(1_500)
            except PlaywrightError:
                pass
            return True
    return False


def wait_for_locate_result(
    page: Page, config: Config, previous_text: str
) -> tuple[str, str, bool]:
    deadline = time.monotonic() + config.result_timeout_ms / 1000
    previous_compact = " ".join(previous_text.split())
    last_result = (UNKNOWN, previous_text, False)
    try:
        page.wait_for_timeout(min(5_000, config.result_timeout_ms))
    except PlaywrightError:
        return last_result

    while time.monotonic() < deadline:
        last_result = classify_page(page, config)
        status, text, _ = last_result
        if status in {LOCATED, LOGIN_REQUIRED}:
            return last_result
        if status == NOT_LOCATED and " ".join(text.split()) != previous_compact:
            return last_result
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        page.wait_for_timeout(int(min(2.0, remaining) * 1000))
    return classify_page(page, config)


def take_private_screenshot(page: Page, path: Path) -> Path | None:
    try:
        page.screenshot(path=str(path), full_page=False)
        os.chmod(path, 0o600)
        return path
    except (PlaywrightError, OSError):
        return None


def apply_alert_rules(
    previous: dict[str, Any],
    current_status: str,
    page_text: str,
    config: Config,
    notifier: Notifier,
    screenshot: Path | None,
) -> dict[str, Any]:
    next_state = {
        "status": current_status,
        "unknown_count": previous["unknown_count"] + 1 if current_status == UNKNOWN else 0,
        "last_alert_fingerprint": previous["last_alert_fingerprint"],
    }

    if current_status == LOCATED:
        location_fp = build_location_fingerprint(page_text, config.success_phrases)
        should_alert = previous["status"] != LOCATED or not previous["last_alert_fingerprint"]
        if config.alert_on_changed_location and previous["last_alert_fingerprint"] != location_fp:
            should_alert = True
        if should_alert:
            # An empty fingerprint makes the next run retry if every delivery
            # channel failed during this run.
            next_state["last_alert_fingerprint"] = ""
            if notifier.notify(config.found_message, screenshot):
                next_state["last_alert_fingerprint"] = location_fp

    elif current_status == LOGIN_REQUIRED:
        fingerprint = alert_fingerprint("xiaomi-login-required-v1")
        if previous["last_alert_fingerprint"] != fingerprint:
            if notifier.notify(config.session_message):
                next_state["last_alert_fingerprint"] = fingerprint

    elif current_status == UNKNOWN:
        fingerprint = alert_fingerprint("xiaomi-repeated-unknown-v1")
        if (
            next_state["unknown_count"] >= config.unknown_alert_threshold
            and previous["last_alert_fingerprint"] != fingerprint
        ):
            if notifier.notify(config.unknown_message, screenshot):
                next_state["last_alert_fingerprint"] = fingerprint

    elif current_status == NOT_LOCATED:
        # Clear alert identity after recovery so a later, distinct problem or a
        # future NOT_LOCATED -> LOCATED transition can alert normally.
        next_state["last_alert_fingerprint"] = ""

    return next_state


def run_check(config: Config) -> int:
    if not config.session_path.is_file():
        print("Xiaomi session file is missing; decode XIAOMI_SESSION_B64 before running.")
        return 2

    previous_state = load_state(config.state_path)
    notifier = Notifier(config)
    status = UNKNOWN
    page_text = ""
    screenshot: Path | None = None
    locate_clicked = False
    page: Page | None = None

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            context = browser.new_context(
                storage_state=str(config.session_path),
                viewport={"width": 1440, "height": 1000},
            )
            page = context.new_page()
            page.set_default_timeout(config.page_timeout_ms)
            page.set_default_navigation_timeout(config.page_timeout_ms)

            page.goto(config.xiaomi_url, wait_until="domcontentloaded")
            page.wait_for_timeout(2_000)

            status, page_text, _ = classify_page(page, config)
            if status != LOGIN_REQUIRED:
                navigate_to_find_device(page, config)
                select_device_if_present(page, config)
                status, page_text, _ = classify_page(page, config)

            if status != LOGIN_REQUIRED and config.click_locate:
                if config.jitter_max_seconds:
                    page.wait_for_timeout(random.randint(0, config.jitter_max_seconds * 1000))
                locate_clicked = click_first_named(
                    page, config.locate_button_phrases, ("button", "link")
                )
                if locate_clicked:
                    status, page_text, _ = wait_for_locate_result(page, config, page_text)
                else:
                    status, page_text, _ = classify_page(page, config)

            if status in {LOCATED, UNKNOWN} and config.screenshot_alerts:
                screenshot = take_private_screenshot(page, config.screenshot_path)

            context.close()
            browser.close()

    except PlaywrightTimeoutError:
        print("Xiaomi page timed out; treating this run as UNKNOWN.")
        status = UNKNOWN
        if page and config.screenshot_alerts:
            screenshot = take_private_screenshot(page, config.screenshot_path)
    except PlaywrightError:
        print("Browser check failed safely; treating this run as UNKNOWN.")
        status = UNKNOWN
        if page and config.screenshot_alerts:
            screenshot = take_private_screenshot(page, config.screenshot_path)
    except OSError:
        print("A local browser file operation failed safely; treating this run as UNKNOWN.")
        status = UNKNOWN

    print(f"Monitor result: {status}")
    print(f"Locate action clicked: {'yes' if locate_clicked else 'no'}")

    next_state = apply_alert_rules(
        previous_state, status, page_text, config, notifier, screenshot
    )
    save_state(config.state_path, next_state)

    if config.send_test_notification:
        if status == UNKNOWN:
            test_message = (
                "Xiaomi monitor test reached Telegram, but the Xiaomi page result was "
                "UNKNOWN. Review the attached private screenshot to refine the selectors."
            )
            notifier.notify(test_message, screenshot)
        elif status == LOGIN_REQUIRED:
            notifier.notify(
                "Xiaomi monitor test reached Telegram, but Xiaomi requires manual login. "
                "Regenerate xiaomi_state.json and update XIAOMI_SESSION_B64."
            )
        else:
            notifier.notify(config.working_message)

    if screenshot:
        try:
            screenshot.unlink(missing_ok=True)
        except OSError:
            print("Temporary screenshot cleanup will be retried by the workflow.")
    return 0


def main() -> int:
    try:
        config = Config.from_env()
    except ValueError as exc:
        print(f"Configuration error: {exc}")
        return 2
    return run_check(config)


if __name__ == "__main__":
    sys.exit(main())
