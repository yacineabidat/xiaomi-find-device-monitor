"""Pure Xiaomi Find Device state classification helpers.

This module deliberately has no Playwright dependency, so its behavior can be
tested without opening a browser or contacting Xiaomi.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from urllib.parse import urlparse

NOT_LOCATED = "NOT_LOCATED"
LOCATED = "LOCATED"
LOGIN_REQUIRED = "LOGIN_REQUIRED"
UNKNOWN = "UNKNOWN"

VALID_STATES = {NOT_LOCATED, LOCATED, LOGIN_REQUIRED, UNKNOWN}

# Keep Xiaomi UI wording here. Environment variables can override each list;
# monitor.py uses "||" as the separator between configured phrases.
DEFAULT_NOT_LOCATED_PHRASES = (
    "Couldn't locate",
    "Could not locate",
    "Unable to locate",
    "Location unavailable",
    "Impossible de localiser",
    "Localisation impossible",
    "Localisation indisponible",
)

DEFAULT_SUCCESS_PHRASES = (
    "Last located",
    "Located just now",
    "Location updated",
    "Location found",
    "Device located",
    "Last known location",
    "Dernière localisation",
    "Localisé à l'instant",
    "Position mise à jour",
)

DEFAULT_LOGIN_PHRASES = (
    "Sign in to your Xiaomi Account",
    "Sign in to your Mi Account",
    "Log in to your Mi Account",
    "Verify your identity",
    "Security verification",
    "Verification code",
    "Sign in",
    "Se connecter au compte Xiaomi",
    "Se connecter avec Compte Xiaomi",
    "Se connecter avec un compte Xiaomi",
    "Vérifiez votre identité",
    "Vérification de sécurité",
)

DEFAULT_LOCATE_BUTTON_PHRASES = (
    "Locate again",
    "Relocate",
    "Find Location",
    "Locate",
    "Localiser à nouveau",
    "Relocaliser",
    "Trouver l'emplacement",
)

DEFAULT_FIND_DEVICE_PHRASES = (
    "Find device",
    "Find Device",
    "Localiser l'appareil",
)


def normalize_text(value: str) -> str:
    """Return case-folded text with whitespace collapsed."""

    return " ".join((value or "").casefold().split())


def _contains_any(normalized_text: str, phrases: Sequence[str]) -> bool:
    return any(normalize_text(phrase) in normalized_text for phrase in phrases if phrase)


def _url_requires_login(current_url: str) -> bool:
    try:
        parsed = urlparse(current_url or "")
    except ValueError:
        return False

    host = (parsed.hostname or "").casefold()
    path = (parsed.path or "").casefold()
    if host == "account.xiaomi.com" or host.endswith(".account.xiaomi.com"):
        return True
    return any(token in path for token in ("/servicelogin", "/signin", "/login", "/verify"))


def classify_xiaomi_state(
    page_text: str,
    current_url: str,
    *,
    map_evidence: bool = False,
    not_located_phrases: Sequence[str] = DEFAULT_NOT_LOCATED_PHRASES,
    success_phrases: Sequence[str] = DEFAULT_SUCCESS_PHRASES,
    login_phrases: Sequence[str] = DEFAULT_LOGIN_PHRASES,
) -> str:
    """Classify a page without treating arbitrary text changes as a location.

    A result is LOCATED only when a strong configured success phrase is present,
    or when the browser separately found a semantic location-marker element and
    no failure phrase is visible.
    """

    text = normalize_text(page_text)

    if _url_requires_login(current_url) or _contains_any(text, login_phrases):
        return LOGIN_REQUIRED

    if _contains_any(text, success_phrases):
        return LOCATED

    if _contains_any(text, not_located_phrases):
        return NOT_LOCATED

    if map_evidence:
        return LOCATED

    return UNKNOWN


def build_location_fingerprint(
    page_text: str,
    success_phrases: Sequence[str] = DEFAULT_SUCCESS_PHRASES,
) -> str:
    """Hash small success-related contexts without storing their clear text."""

    normalized = normalize_text(page_text)
    contexts: list[str] = []
    for phrase in success_phrases:
        needle = normalize_text(phrase)
        start = 0
        while needle and len(contexts) < 8:
            index = normalized.find(needle, start)
            if index < 0:
                break
            contexts.append(normalized[max(0, index - 160) : index + len(needle) + 240])
            start = index + len(needle)

    evidence = " | ".join(contexts) if contexts else "located-with-semantic-map-evidence"
    # Relative time counters should not create a new alert every few minutes.
    evidence = re.sub(
        r"\b\d+\s*(?:seconds?|minutes?|hours?|days?|secondes?|minutes?|heures?|jours?)\s+(?:ago|il y a)\b",
        "<relative-time>",
        evidence,
    )
    return hashlib.sha256(evidence.encode("utf-8")).hexdigest()


def alert_fingerprint(label: str) -> str:
    """Return a non-reversible fingerprint for a non-location alert type."""

    return hashlib.sha256(label.encode("utf-8")).hexdigest()
