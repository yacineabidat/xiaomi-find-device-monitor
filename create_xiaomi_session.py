"""Create xiaomi_state.json after the owner logs in manually."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError, sync_playwright

from xiaomi_classifier import LOGIN_REQUIRED, classify_xiaomi_state


def main() -> int:
    xiaomi_url = os.getenv("XIAOMI_URL", "https://i.mi.com/").strip()
    device_name = os.getenv("DEVICE_NAME", "Redmi Note 14").strip() or "Redmi Note 14"
    session_path = Path(os.getenv("XIAOMI_SESSION_PATH", "xiaomi_state.json"))

    print("A Chromium window will open for manual Xiaomi login.")
    print("Complete Xiaomi 2FA or verification yourself; this script never asks for your password.")
    print(f"Open Find Device and select {device_name}.")

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=False)
            context = browser.new_context(viewport={"width": 1440, "height": 1000})
            page = context.new_page()
            page.goto(xiaomi_url, wait_until="domcontentloaded", timeout=60_000)

            input(
                "When Find Device is open and the correct device is selected, "
                "return here and press Enter to save the session... "
            )
            # Xiaomi may keep authentication material in IndexedDB in addition
            # to cookies/localStorage. Include it in the portable state.
            context.storage_state(path=str(session_path), indexed_db=True)
            try:
                os.chmod(session_path, 0o600)
            except OSError:
                pass
            context.close()

            # Prove the serialized state works in a brand-new isolated browser
            # context before the user uploads it to GitHub.
            verification_context = browser.new_context(
                storage_state=str(session_path),
                viewport={"width": 1440, "height": 1000},
            )
            verification_page = verification_context.new_page()
            verification_page.goto(
                xiaomi_url, wait_until="domcontentloaded", timeout=60_000
            )
            verification_page.wait_for_timeout(3_000)
            verification_text = verification_page.locator("body").inner_text(timeout=10_000)
            verification_status = classify_xiaomi_state(
                verification_text, verification_page.url
            )
            if verification_status == LOGIN_REQUIRED:
                print(
                    "The saved state did not preserve Xiaomi login in a fresh context. "
                    "Log in again in the verification window, open Find Device, then "
                    "press Enter to save the refreshed state."
                )
                input("Press Enter after the verification window is fully authenticated... ")
                verification_context.storage_state(
                    path=str(session_path), indexed_db=True
                )
                try:
                    os.chmod(session_path, 0o600)
                except OSError:
                    pass
            verification_context.close()
            browser.close()
    except (PlaywrightError, OSError) as exc:
        # This helper runs locally. Report the error type, but never inspect or
        # print browser storage, cookies, tokens, or authorization data.
        print(f"Could not create the session ({type(exc).__name__}).")
        return 1

    print(f"Saved {session_path.name}. Keep it private and never commit it to GitHub.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
