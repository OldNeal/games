import unittest

from app.logic.word_config import CONFIGS


class WordConfigTests(unittest.TestCase):
    def test_defaults_and_groups(self):
        shared = {
            "score_limit": 5,
            "title": "all",
            "allow_skip": True,
            "skip_limit": 3,
            "start_access": "creator",
            "end_access": "admin",
        }
        expected = {
            "whoami": shared,
            "crocodile": shared | {"check_clues": True, "violation": "change"},
        }
        for game, defaults in expected.items():
            with self.subTest(game=game):
                config = CONFIGS[game]
                self.assertEqual(config.config({}), defaults)
                self.assertEqual(config.updated({}, {}), defaults)
                grouped = {key for _, items in config.GROUPS.values() for key in items}
                self.assertEqual(grouped, defaults.keys())
                self.assertEqual(config.SETTINGS["skip_limit"].display(0), "Без ограничений")

    def test_inheritance_and_partial_update(self):
        for game, config in CONFIGS.items():
            with self.subTest(game=game):
                rules = config.new_party_config({"skip_limit": 0, "old_key": 1})
                self.assertEqual(rules, config.DEFAULTS | {"skip_limit": 0})
                patch = {"title": "lotm", "score_limit": 100, "allow_skip": False}
                changed = config.updated(rules, patch)
                self.assertEqual(config.config({"config": changed}), rules | patch)
                self.assertEqual(rules["score_limit"], 5)

    def test_access_and_violation_choices(self):
        for config in CONFIGS.values():
            for access in ("creator", "admin", "managers", "players", "any"):
                patch = {"start_access": access, "end_access": access}
                self.assertEqual(config.updated({}, patch), config.DEFAULTS | patch)
        crocodile = CONFIGS["crocodile"]
        for violation in ("change", "warn", "penalty"):
            patch = {"violation": violation, "check_clues": False}
            self.assertEqual(crocodile.updated({}, patch), crocodile.DEFAULTS | patch)

    def test_invalid_changes(self):
        for game, config in CONFIGS.items():
            for patch in (
                [], {"unknown": 1}, {"allow_skip": 1}, {"score_limit": True},
                {"score_limit": 0}, {"score_limit": 101}, {"skip_limit": -1},
                {"title": "unknown"}, {"start_access": "all"}, {"end_access": "owner"},
            ):
                with self.subTest(game=game, patch=patch), self.assertRaises(ValueError):
                    config.updated({}, patch)
        with self.assertRaises(ValueError):
            CONFIGS["crocodile"].updated({}, {"violation": "ignore"})
        for patch in ({"check_clues": True}, {"violation": "warn"}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                CONFIGS["whoami"].updated({}, patch)
