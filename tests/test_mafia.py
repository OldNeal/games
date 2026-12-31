import json
import unittest
from collections import Counter
from unittest.mock import patch

from app.logic import mafia
from app.role_metadata import ROLE_METADATA, RoleMetadata
from app.logic.configuration import SETTINGS, new_party_config
from app.setting_metadata import SettingMetadata, SETTING_METADATA
from pydantic import ValidationError
from app.tg.text.games import GamesText


def game(count=5):
    state = mafia.new(1, 100)
    for uid in range(1, count + 1):
        mafia.join(state, uid, f"Игрок {uid}")
    with patch.object(mafia.random, "shuffle"):
        mafia.start(state, 110)
    return json.loads(json.dumps(state))


class MafiaTests(unittest.TestCase):
    def test_setting_metadata_validation(self):
        data = SETTING_METADATA.model_dump()
        setting = data["types"]["mafia"]["night_seconds"]
        setting["group"] = "missing"
        with self.assertRaises(ValidationError):
            SettingMetadata.model_validate(data)
        setting["group"] = "timers"
        setting["default_value"] = 0
        with self.assertRaises(ValidationError):
            SettingMetadata.model_validate(data)
        setting["default_value"] = True
        with self.assertRaises(ValidationError):
            SettingMetadata.model_validate(data)

    def test_role_metadata_validation(self):
        data = ROLE_METADATA.model_dump()
        doctor = data["roles"]["doctor"]
        self.assertEqual(SETTINGS["doctor_from"].name, doctor["name"])
        self.assertEqual(SETTINGS["doctor_from"].emodzi, doctor["emodzi"])
        doctor["threshold_setting"] = "missing"
        with self.assertRaises(ValidationError):
            RoleMetadata.model_validate(data)
        doctor["threshold_setting"] = "doctor_from"
        doctor["night"] = None
        with self.assertRaises(ValidationError):
            RoleMetadata.model_validate(data)
        data = ROLE_METADATA.model_dump()
        data["deal_order"].append("cop")
        with self.assertRaises(ValidationError):
            RoleMetadata.model_validate(data)

    def test_role_descriptions_follow_game_rules(self):
        rules = mafia.new(1, 100)["config"]
        cop = ROLE_METADATA.roles["cop"]
        self.assertIn("роль игрока", cop.describe(rules, short=True))
        rules["cop_exact_role"] = False
        hint = cop.describe(rules, short=True)
        self.assertIn("сторону игрока", hint)
        self.assertNotIn("роль игрока", hint)
        doctor = ROLE_METADATA.roles["doctor"]
        self.assertIn("Самолечение уже использовано", doctor.describe(rules, short=True, self_healed=True))
        rules["allow_repeat_heal"] = True
        self.assertNotIn("через ночь", doctor.describe(rules, short=True))

    def test_party_configuration(self):
        state = mafia.new(1, 100)
        mafia.configure(state, {"night_seconds": 45, "lobby_seconds": 90, "doctor_from": 0,
                                "early_resolution": False}, 110)
        self.assertEqual(state["deadline"], 190)
        for uid in range(1, 6):
            mafia.join(state, uid, str(uid))
        mafia.start(state, 120)
        self.assertEqual(state["deadline"], 165)
        self.assertNotIn("doctor", [p["role"] for p in state["players"].values()])
        with self.assertRaises(ValueError):
            mafia.configure(state, {"night_seconds": 30}, 125)
        self.assertEqual(mafia.new(1, 100)["config"]["night_seconds"], 120)

    def test_lobby(self):
        state = mafia.new(1, 100)
        mafia.join(state, 1, "Первый")
        with self.assertRaises(ValueError):
            mafia.join(state, 1, "Первый")
        with self.assertRaises(ValueError):
            mafia.start(state, 110)
        with self.assertRaises(ValueError):
            mafia.expire(state, 279)
        mafia.expire(state, 280)
        self.assertEqual(state["status"], "cancelled")

    def test_automatic_start_after_creator_leaves(self):
        state = mafia.new(1, 100)
        mafia.configure(state, {"auto_start": True}, 100)
        for uid in range(1, 6):
            mafia.join(state, uid, str(uid))
        mafia.leave(state, 1, 120)
        with self.assertRaises(ValueError):
            mafia.start(state, 130)
        mafia.expire(state, 280)
        self.assertEqual(state["status"], "night")
        self.assertEqual(state["deadline"], 400)

    def test_host_can_start_without_playing(self):
        state = mafia.new(1, 100)
        for uid in range(2, 6):
            mafia.join(state, uid, str(uid))
        mafia.start(state, 110)
        self.assertEqual(state["status"], "night")

    def test_roles(self):
        for count in range(4, 16):
            state = game(count)
            roles = Counter(p["role"] for p in state["players"].values())
            self.assertEqual(sum(roles[role] for role in mafia.MAFIA_ROLES), count * 30 // 100)
            self.assertEqual(roles["bum"], int(count >= 11))
            self.assertEqual(roles["don"], int(count >= 7))
            self.assertNotIn("guard", roles)
            self.assertEqual(roles["clown"], int(count >= 6))
            self.assertEqual(roles["kamikaze"], int(count >= 8))
            self.assertEqual(roles["maniac"], int(count >= 9))
            self.assertEqual(roles["lover"], int(count >= 5))
            self.assertNotIn("keeper", roles)
            self.assertEqual(roles["cop"], 1)
            self.assertEqual(roles["doctor"], int(count >= 5))
            self.assertEqual(state["deadline"], 230)
        with self.assertRaises(ValueError):
            mafia.join(state, 16, "Лишний")

    def test_night_and_day(self):
        state = game()
        self.assertEqual(mafia.targets(state, 5), [])
        self.assertIn(3, mafia.targets(state, 3))
        mafia.act(state, 1, 5, 120)
        with self.assertRaisesRegex(ValueError, "отменить"):
            mafia.act(state, 1, 4, 121)
        self.assertEqual(state["votes"], {"1": 5})
        mafia.act(state, 2, 1, 122)
        mafia.act(state, 3, 5, 123)
        mafia.act(state, 4, 5, 123)
        self.assertEqual([event["text"] for event in state["events"][:3]], [
            "🕶 Мафия сходила.",
            "🔎 Комиссар сходил.",
            "🩺 Доктор сходил.",
        ])
        self.assertEqual(state["status"], "discussion")
        self.assertEqual(state["deadline"], 183)
        self.assertEqual(mafia.targets(state, 1), [])
        with self.assertRaisesRegex(ValueError, "обсуждение"):
            mafia.act(state, 1, 2, 182)
        self.assertTrue(state["players"]["5"]["alive"])
        private = [e for e in state["events"] if e["to"] is not None]
        self.assertEqual(private, [
            {"text": "🔎 Проверка · Игрок 1 — мафия.", "to": 2},
            {"text": ROLE_METADATA.roles["doctor"].night.saved_notice, "to": 5},
            {"text": ROLE_METADATA.roles["lover"].night.blocked_notice, "to": 5},
        ])
        mafia.expire(state, 183)
        self.assertEqual(state["status"], "day")
        self.assertEqual(state["deadline"], 303)
        self.assertIn(1, mafia.targets(state, 1))
        for uid, target in enumerate([1, 2, 3, 4], 1):
            mafia.act(state, uid, target, 190)
        self.assertEqual(state["phase"], 4)
        self.assertNotIn(5, mafia.targets(state, 3))
        mafia.expire(state, 310)
        mafia.expire(state, 370)
        mafia.expire(state, 490)
        self.assertIn(5, mafia.targets(state, 3))

    def test_doctor_self_heal_once(self):
        state = game()
        mafia.act(state, 1, 3, 120)
        mafia.act(state, 3, 3, 121)
        mafia.expire(state, 230)
        self.assertTrue(state["players"]["3"]["alive"])
        for deadline in (290, 410):
            mafia.expire(state, deadline)
        self.assertNotIn(3, mafia.targets(state, 3))
        mafia.act(state, 3, 4, 420)
        for deadline in (530, 590, 710):
            mafia.expire(state, deadline)
        self.assertNotIn(3, mafia.targets(state, 3))
        self.assertNotIn(4, mafia.targets(state, 3))
        with self.assertRaises(ValueError):
            mafia.act(state, 3, 3, 720)

    def test_commissioner_sees_exact_role(self):
        state = game()
        mafia.act(state, 2, 3, 120)
        mafia.expire(state, 230)
        self.assertIn({"text": "🔎 Проверка · Игрок 3 — доктор.", "to": 2}, state["events"])

    def test_joint_attack(self):
        state = game(7)
        self.assertEqual(mafia.allies(state, 1), [2])
        with patch.dict(state["config"], know_allies=False):
            self.assertEqual(mafia.allies(state, 1), [])
        with self.assertRaises(ValueError):
            mafia.act(state, 1, 2, 120)
        mafia.act(state, 1, 5, 120)
        mafia.act(state, 2, 6, 120)
        mafia.act(state, 4, 5, 121)
        mafia.expire(state, 230)
        self.assertTrue(all(p["alive"] for p in state["players"].values()))
        mafia.expire(state, 290)
        mafia.expire(state, 410)
        mafia.act(state, 1, 5, 420)
        mafia.act(state, 2, 5, 420)
        mafia.act(state, 3, 4, 420)
        mafia.act(state, 4, 6, 420)
        mafia.act(state, 5, 6, 420)
        self.assertFalse(state["players"]["5"]["alive"])
        self.assertTrue(state["players"]["6"]["alive"])

    def test_don_overrides_majority(self):
        state = game(10)
        mafia.act(state, 2, 10, 120)
        mafia.act(state, 3, 10, 121)
        mafia.act(state, 1, 4, 122)
        mafia.expire(state, 230)
        self.assertFalse(state["players"]["4"]["alive"])
        self.assertTrue(state["players"]["10"]["alive"])

    def test_mafia_votes_when_don_misses_turn(self):
        state = game(10)
        mafia.act(state, 2, 10, 120)
        mafia.act(state, 3, 10, 121)
        mafia.expire(state, 230)
        self.assertFalse(state["players"]["10"]["alive"])

    def test_lover_blocks_don_and_visits_target(self):
        state = game(11)
        mafia.act(state, 1, 8, 120)
        mafia.act(state, 2, 9, 121)
        mafia.act(state, 3, 9, 122)
        mafia.act(state, 10, 1, 123)
        mafia.act(state, 6, 1, 124)
        mafia.expire(state, 230)
        self.assertTrue(state["players"]["8"]["alive"])
        self.assertFalse(state["players"]["9"]["alive"])
        self.assertIn({"text": "👁 Посетители · Игрок 1 — Игрок 6.", "to": 10}, state["events"])
        self.assertIn({"text": ROLE_METADATA.roles["lover"].night.blocked_notice, "to": 1}, state["events"])
        self.assertNotIn("Дон · Игрок 1 → Игрок 8", state["history"]["1"])

    def test_lover_repeat_visit(self):
        state = game()
        state["config"]["max_missed_nights"] = 0
        mafia.act(state, 4, 1, 120)
        for deadline in (230, 290, 410):
            mafia.expire(state, deadline)
        state = json.loads(json.dumps(state))
        self.assertNotIn(1, mafia.targets(state, 4))
        self.assertIn(2, mafia.targets(state, 4))
        with self.assertRaisesRegex(ValueError, "недоступен"):
            mafia.act(state, 4, 1, 420)

        repeat = json.loads(json.dumps(state))
        repeat["config"]["allow_repeat_block"] = True
        mafia.act(repeat, 4, 1, 420)
        self.assertEqual(repeat["votes"]["4"], 1)

        for deadline in (530, 590, 710):
            mafia.expire(state, deadline)
        self.assertIn(1, mafia.targets(state, 4))

    def test_lover_blocks_special_actions(self):
        for uid, target in [(4, 1), (5, 5), (10, 8)]:
            state = game(11)
            mafia.act(state, 6, uid, 120)
            mafia.act(state, uid, target, 121)
            mafia.expire(state, 230)
            self.assertFalse(state["players"]["1"].get("checked"))
            self.assertFalse(state["players"]["5"].get("self_healed"))
            self.assertTrue(state["players"]["8"]["alive"])
            self.assertEqual(state["players"][str(uid)]["missed"], 0)
            self.assertEqual([e["to"] for e in state["events"] if e["to"] is not None], [uid])

    def test_lover_blocks_both_day_votes_until_next_night(self):
        state = game(11)
        state["config"]["max_missed_days"] = 1
        mafia.act(state, 6, 1, 120)
        mafia.expire(state, 230)
        mafia.expire(state, 290)
        self.assertEqual(state["day_blocked"], 1)
        self.assertNotIn(1, mafia.waiting_players(state))
        self.assertIn(1, mafia.targets(state, 2))
        self.assertNotIn("Игрок 1,", GamesText.board(state, 120))
        for target in (0, 2):
            with self.assertRaisesRegex(ValueError, "заблокировала"):
                mafia.act(state, 1, target, 300)
        for uid in range(2, 12):
            mafia.act(state, uid, 2, 301)
        self.assertEqual(state["status"], "confirm")
        self.assertTrue(state["players"]["1"]["alive"])
        self.assertEqual(state["players"]["1"]["missed_days"], 0)
        self.assertNotIn(1, mafia.waiting_players(state))
        for choice in (0, 1):
            with self.assertRaisesRegex(ValueError, "заблокировала"):
                mafia.confirm(state, 1, choice, 302)
        for uid in range(3, 12):
            mafia.confirm(state, uid, 0, 303)
        self.assertEqual(state["status"], "night")
        self.assertNotIn("day_blocked", state)
        self.assertIn(4, mafia.targets(state, 1))

    def test_lover_blocks_passive_player(self):
        state = game(11)
        mafia.act(state, 6, 8, 120)
        mafia.expire(state, 230)
        self.assertIn({"text": ROLE_METADATA.roles["lover"].night.blocked_notice, "to": 8}, state["events"])
        mafia.expire(state, 290)
        self.assertEqual(mafia.targets(state, 8), [])
        self.assertIn(8, mafia.targets(state, 1))

    def test_lover_can_be_disabled(self):
        state = mafia.new(1, 100)
        mafia.configure(state, {"lover_from": 0}, 110)
        self.assertNotIn("lover", mafia.roles_for(11, state["config"]))
        self.assertIn("Роль выключена", GamesText.role_description("lover", state["config"]))
        self.assertIn("👁 Бомж", GamesText.lineup(10))
        self.assertIn("💋 Любовница", GamesText.lineup(5))

    def test_inactivity(self):
        state = game()
        for deadline in (230, 290, 410, 530):
            mafia.expire(state, deadline)
        self.assertEqual(state["winner"], "town")
        self.assertTrue(state["players"]["5"]["alive"])
        self.assertFalse(state["players"]["2"]["alive"])
        self.assertFalse(state["players"]["3"]["alive"])

    def test_simultaneous_exits(self):
        state = game(4)
        mafia.leave(state, 4, 120)
        mafia.expire(state, 230)
        mafia.expire(state, 290)
        mafia.expire(state, 410)
        mafia.expire(state, 530)
        self.assertEqual(state["winner"], "town")
        state = game(4)
        with patch.dict(state["config"], max_missed_days=1):
            mafia.expire(state, 230)
            mafia.expire(state, 290)
            mafia.expire(state, 410)
            self.assertEqual(state["winner"], "none")

    def test_leaving_target_does_not_unlock_night_action(self):
        state = game()
        mafia.act(state, 1, 4, 120)
        mafia.act(state, 2, 4, 121)
        mafia.leave(state, 4, 122)
        self.assertEqual(state["votes"], {"1": 4, "2": 4})
        with self.assertRaisesRegex(ValueError, "отменить"):
            mafia.act(state, 1, 5, 122)
        self.assertNotIn(4, mafia.targets(state, 1))
        mafia.leave(state, 5, 123)
        mafia.leave(state, 3, 124)
        self.assertEqual(state["winner"], "mafia")

    def test_don_check_persists_between_nights(self):
        state = game(7)
        mafia.act(state, 3, 1, 120)
        for deadline in (230, 290, 410):
            mafia.expire(state, deadline)
        state = json.loads(json.dumps(state))
        mafia.act(state, 3, 1, 420)
        mafia.expire(state, 530)
        checks = [e["text"] for e in state["events"] if e["to"] == 3]
        self.assertEqual(checks, [
            "🔎 Проверка · Игрок 1 — мирный житель.",
            "🔎 Проверка · Игрок 1 — дон.",
        ])

    def test_mute_settings_for_blocked_and_eliminated_players(self):
        state = game()
        state.update(status="discussion", day_blocked=2)
        state["players"]["3"]["alive"] = False
        self.assertIsNone(mafia.mute_reason(state, 2))
        self.assertIsNone(mafia.mute_reason(state, 3))
        state["config"].update(mute_blocked=True, mute_dead=True)
        self.assertIsNone(mafia.mute_reason(state, 1))
        self.assertEqual(mafia.mute_reason(state, 2), "blocked")
        self.assertEqual(mafia.mute_reason(state, 3), "dead")
        mafia.cancel(state)
        self.assertIsNone(mafia.mute_reason(state, 2))
        self.assertIsNone(mafia.mute_reason(state, 3))

    def test_new_party_uses_updated_role_settings(self):
        inherited = {"guard_from": 8, "lover_from": 11, "bum_from": 5, "night_seconds": 75}
        values = new_party_config(inherited)
        self.assertEqual((values["lover_from"], values["bum_from"]), (5, 11))
        self.assertNotIn("guard_from", values)
        self.assertEqual(values["night_seconds"], 75)
        self.assertEqual(inherited["guard_from"], 8)
        self.assertEqual(new_party_config({**values, "lover_from": 0})["lover_from"], 0)

    def test_clown_wins_only_by_day_vote(self):
        state = game(6)
        self.assertEqual(mafia.targets(state, 5), [])
        mafia.expire(state, 230)
        mafia.expire(state, 290)
        with self.assertRaises(ValueError):
            mafia.act(state, 5, 5, 300)
        mafia.act(state, 1, 5, 301)
        mafia.expire(state, 410)
        mafia.confirm(state, 1, 1, 411)
        mafia.expire(state, 440)
        self.assertTrue(state["players"]["5"]["won"])
        self.assertEqual(state["status"], "night")
        mafia.leave(state, 1, 450)
        self.assertEqual(state["winner"], "town")
        results = GamesText.results(state)
        self.assertIn("Личная победа", results)
        self.assertEqual(results.count("Игрок 5 — 🤡 Клоун"), 1)

        state = game(6)
        mafia.act(state, 1, 5, 120)
        mafia.expire(state, 230)
        self.assertFalse(state["players"]["5"].get("won"))
        mafia.leave(state, 1, 240)
        self.assertNotIn("Личная победа", GamesText.results(state))

    def test_maniac_and_mafia_attacks(self):
        state = game(9)
        mafia.act(state, 1, 3, 120)
        mafia.act(state, 8, 4, 121)
        mafia.expire(state, 230)
        self.assertEqual([e["last_words"] for e in state["events"] if "last_words" in e], [3, 4])
        self.assertEqual(state["deadline"], 290)
        self.assertEqual(state["status"], "discussion")
        for uid in (1, 2, 5, 6, 7, 9):
            mafia.leave(state, uid, 280)
        self.assertEqual(state["winner"], "maniac")
        self.assertIn("Маньяк победил!", GamesText.results(state))

    def test_same_target_and_healing(self):
        for healed in (True, False):
            state = game(9)
            mafia.act(state, 1, 5, 120)
            mafia.act(state, 8, 5, 121)
            if healed:
                mafia.act(state, 4, 5, 122)
            mafia.expire(state, 230)
            self.assertEqual(state["players"]["5"]["alive"], healed)
            saved = [e for e in state["events"] if e["text"] == ROLE_METADATA.roles["doctor"].night.saved_notice]
            self.assertEqual([e["to"] for e in saved], [5] if healed else [])
            self.assertEqual([e["last_words"] for e in state["events"] if "last_words" in e],
                             [] if healed else [5])

    def test_kamikaze_revenge_only_after_day_vote(self):
        state = game(8)
        mafia.expire(state, 230)
        mafia.expire(state, 290)
        mafia.act(state, 2, 7, 300)
        mafia.act(state, 3, 7, 301)
        mafia.act(state, 7, 2, 302)
        mafia.act(state, 7, 1, 303)
        mafia.expire(state, 410)
        mafia.confirm(state, 2, 1, 411)
        mafia.expire(state, 440)
        self.assertFalse(state["players"]["1"]["alive"])
        self.assertTrue(state["players"]["2"]["alive"])
        self.assertEqual(state["status"], "night")
        state = game(8)
        mafia.act(state, 1, 7, 120)
        mafia.expire(state, 230)
        self.assertTrue(state["players"]["1"]["alive"])

    def test_abstain_counts_as_participation_only(self):
        for target in (0, 1):
            state = game(4)
            with self.assertRaises(ValueError):
                mafia.act(state, 1, 0, 120)
            mafia.expire(state, 230)
            mafia.expire(state, 290)
            mafia.act(state, 1, 2, 300)
            for uid in (1, 2, 3):
                mafia.act(state, uid, 0, 301)
            self.assertEqual(state["status"], "day")
            mafia.act(state, 4, target, 302)
            if target:
                self.assertEqual(state["status"], "confirm")
                mafia.confirm(state, 2, 1, 303)
                mafia.expire(state, 332)
            self.assertEqual(state["winner"], "town" if target else None)
            self.assertEqual(state["status"], "finished" if target else "night")
            self.assertTrue(state["players"]["2"]["alive"])

    def test_day_plurality(self):
        state = game()
        mafia.expire(state, 230)
        mafia.expire(state, 290)
        mafia.act(state, 1, 5, 300)
        mafia.act(state, 1, 4, 301)
        mafia.act(state, 2, 1, 302)
        mafia.act(state, 3, 1, 303)
        mafia.expire(state, 410)
        self.assertEqual(state["status"], "confirm")
        self.assertEqual(state["nominee"], 1)
        with self.assertRaises(ValueError):
            mafia.confirm(state, 1, 1, 411)
        mafia.confirm(state, 2, 1, 412)
        mafia.expire(state, 440)
        self.assertEqual(state["winner"], "town")
        self.assertEqual(state["deadline"], 0)
        self.assertEqual(state["last_votes"], {"1": 4, "2": 1, "3": 1})

    def test_confirm_tie_keeps_candidate(self):
        state = game(4)
        mafia.expire(state, 230)
        mafia.expire(state, 290)
        mafia.act(state, 1, 2, 300)
        mafia.expire(state, 410)
        mafia.confirm(state, 1, 1, 411)
        mafia.confirm(state, 3, 0, 412)
        mafia.expire(state, 440)
        self.assertTrue(state["players"]["2"]["alive"])
        self.assertEqual(state["status"], "night")
