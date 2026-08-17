"""Safely reconstruct the ephemeral Playwright session file in GitHub Actions."""

from __future__ import annotations

import base64
import binascii
import json
import os
import sys
from pathlib import Path


def main() -> int:
    encoded = os.getenv("XIAOMI_SESSION_B64", "")
    destination = Path(os.getenv("XIAOMI_SESSION_PATH", "xiaomi_state.json"))
    if not encoded:
        print("XIAOMI_SESSION_B64 is missing.")
        return 2

    try:
        payload = base64.b64decode(encoded, validate=True)
        parsed = json.loads(payload.decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError):
        print("XIAOMI_SESSION_B64 is not a valid Base64 Playwright storage-state file.")
        return 2

    if not isinstance(parsed, dict) or not isinstance(parsed.get("cookies", []), list):
        print("Decoded Xiaomi session does not have the expected Playwright format.")
        return 2

    destination.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    descriptor = os.open(destination, flags, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as session_file:
            session_file.write(payload)
    except Exception:
        try:
            destination.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    os.chmod(destination, 0o600)
    print("Xiaomi session file prepared without printing its contents.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
