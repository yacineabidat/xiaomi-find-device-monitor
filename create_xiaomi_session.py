"""Create xiaomi_state.json after the owner logs in manually."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError, sync_playwright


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
            context.storage_state(path=str(session_path))
            try:
                os.chmod(session_path, 0o600)
            except OSError:
                pass
            context.close()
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
