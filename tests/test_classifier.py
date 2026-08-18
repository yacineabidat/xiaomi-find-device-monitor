import unittest

from xiaomi_classifier import (
    LOCATED,
    LOGIN_REQUIRED,
    NOT_LOCATED,
    UNKNOWN,
    build_location_fingerprint,
    classify_xiaomi_state,
)


class XiaomiClassifierTests(unittest.TestCase):
    def test_couldnt_locate(self) -> None:
        self.assertEqual(
            classify_xiaomi_state("Couldn't locate", "https://i.mi.com/"),
            NOT_LOCATED,
        )

    def test_located_just_now(self) -> None:
        self.assertEqual(
            classify_xiaomi_state("Located just now", "https://i.mi.com/"),
            LOCATED,
        )

    def test_xiaomi_login_url(self) -> None:
        self.assertEqual(
            classify_xiaomi_state(
                "Welcome", "https://account.xiaomi.com/pass/serviceLogin"
            ),
            LOGIN_REQUIRED,
        )

    def test_french_xiaomi_login_button(self) -> None:
        self.assertEqual(
            classify_xiaomi_state(
                "Se connecter avec Compte Xiaomi", "https://i.mi.com/"
            ),
            LOGIN_REQUIRED,
        )

    def test_unrelated_page(self) -> None:
        self.assertEqual(
            classify_xiaomi_state("Cloud home", "https://i.mi.com/"), UNKNOWN
        )

    def test_random_text_change_is_not_location(self) -> None:
        self.assertEqual(
            classify_xiaomi_state("Battery changed from 40% to 39%", "https://i.mi.com/"),
            UNKNOWN,
        )

    def test_failure_wins_over_generic_map_evidence(self) -> None:
        self.assertEqual(
            classify_xiaomi_state(
                "Couldn't locate", "https://i.mi.com/", map_evidence=True
            ),
            NOT_LOCATED,
        )

    def test_semantic_map_evidence_can_confirm_location(self) -> None:
        self.assertEqual(
            classify_xiaomi_state("Find Device", "https://i.mi.com/", map_evidence=True),
            LOCATED,
        )

    def test_relative_time_does_not_change_fingerprint(self) -> None:
        first = build_location_fingerprint("Phone Located just now 2 minutes ago")
        second = build_location_fingerprint("Phone Located just now 7 minutes ago")
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
