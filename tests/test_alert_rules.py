import unittest
from types import SimpleNamespace

from monitor import apply_alert_rules, default_state
from xiaomi_classifier import (
    DEFAULT_SUCCESS_PHRASES,
    LOCATED,
    LOGIN_REQUIRED,
    NOT_LOCATED,
    UNKNOWN,
)


class FakeNotifier:
    def __init__(self, succeeds: bool = True) -> None:
        self.succeeds = succeeds
        self.messages: list[str] = []

    def notify(self, message: str, photo_path=None) -> bool:
        self.messages.append(message)
        return self.succeeds


def config(**overrides):
    values = {
        "success_phrases": DEFAULT_SUCCESS_PHRASES,
        "alert_on_changed_location": False,
        "unknown_alert_threshold": 3,
        "found_message": "found",
        "session_message": "session",
        "unknown_message": "unknown",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class AlertRuleTests(unittest.TestCase):
    def test_not_located_does_not_notify(self) -> None:
        notifier = FakeNotifier()
        state = apply_alert_rules(
            default_state(), NOT_LOCATED, "Couldn't locate", config(), notifier, None
        )
        self.assertEqual(notifier.messages, [])
        self.assertEqual(state["status"], NOT_LOCATED)

    def test_location_transition_alerts_once(self) -> None:
        notifier = FakeNotifier()
        prior = {"status": NOT_LOCATED, "unknown_count": 0, "last_alert_fingerprint": ""}
        first = apply_alert_rules(
            prior, LOCATED, "Located just now", config(), notifier, None
        )
        second = apply_alert_rules(
            first, LOCATED, "Located just now 5 minutes ago", config(), notifier, None
        )
        self.assertEqual(notifier.messages, ["found"])
        self.assertEqual(second["status"], LOCATED)

    def test_failed_location_delivery_retries_next_run(self) -> None:
        failed = FakeNotifier(succeeds=False)
        prior = {"status": NOT_LOCATED, "unknown_count": 0, "last_alert_fingerprint": ""}
        first = apply_alert_rules(
            prior, LOCATED, "Located just now", config(), failed, None
        )
        self.assertEqual(first["last_alert_fingerprint"], "")

        retry = FakeNotifier(succeeds=True)
        apply_alert_rules(
            first, LOCATED, "Located just now", config(), retry, None
        )
        self.assertEqual(retry.messages, ["found"])

    def test_login_required_alerts_once(self) -> None:
        notifier = FakeNotifier()
        first = apply_alert_rules(
            default_state(), LOGIN_REQUIRED, "Sign in", config(), notifier, None
        )
        apply_alert_rules(first, LOGIN_REQUIRED, "Sign in", config(), notifier, None)
        self.assertEqual(notifier.messages, ["session"])

    def test_unknown_alerts_at_threshold(self) -> None:
        notifier = FakeNotifier()
        state = default_state()
        for _ in range(3):
            state = apply_alert_rules(
                state, UNKNOWN, "Ambiguous page", config(), notifier, None
            )
        self.assertEqual(notifier.messages, ["unknown"])
        self.assertEqual(state["unknown_count"], 3)


if __name__ == "__main__":
    unittest.main()
