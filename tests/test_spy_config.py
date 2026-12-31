import unittest

from app.logic import spy_config
from app.logic.spy_content import LOCATIONS


class SpyConfigTests(unittest.TestCase):
    def test_locations(self):
        self.assertGreaterEqual(len(LOCATIONS), 150)
        self.assertTrue(all(name.strip() for name in LOCATIONS))
        self.assertEqual(len(LOCATIONS), len({name.strip().casefold() for name in LOCATIONS}))
        self.assertLessEqual(spy_config.SETTINGS["location_count"].max_value, len(LOCATIONS))

    def test_defaults_and_groups(self):
        defaults = {
            "lobby_seconds": 180,
            "min_players": 4,
            "max_players": 12,
            "discussion_seconds": 480,
            "vote_seconds": 90,
            "location_count": 24,
            "allow_guess": True,
        }
        self.assertEqual(spy_config.config({}), defaults)
        self.assertEqual(spy_config.updated({}, {}), defaults)
        grouped = {key for _, items in spy_config.GROUPS.values() for key in items}
        self.assertEqual(grouped, defaults.keys())

    def test_inheritance_and_partial_update(self):
        rules = spy_config.new_party_config({"allow_guess": False, "old_key": 1})
        self.assertEqual(rules, spy_config.DEFAULTS | {"allow_guess": False})
        changed = spy_config.updated(rules, {"min_players": 6})
        self.assertEqual(spy_config.config({"config": changed}), rules | {"min_players": 6})
        self.assertEqual(rules["min_players"], 4)

    def test_invalid_changes(self):
        for changes in (
            [], {"unknown": 1}, {"allow_guess": 1}, {"vote_seconds": True},
            {"location_count": 1}, {"location_count": len(LOCATIONS) + 1},
            {"min_players": 3}, {"min_players": 8, "max_players": 7},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                spy_config.updated({}, changes)