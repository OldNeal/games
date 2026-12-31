import json
import unittest

from app.logic import bunker


def game(count=4, **rules):
    state = bunker.new(1, 100)
    bunker.configure(state, rules, 101)
    for uid in range(1, count + 1):
        bunker.join(state, uid, f"Игрок {uid}")
    bunker.start(state, 102)
    return state


def timeout(state):
    bunker.expire(state, state["deadline"])


def act(state, uid, action, target):
    bunker.act(state, uid, action, target, state["phase_started"] + 1)


class BunkerTests(unittest.TestCase):
    def test_lobby_limits(self):
        state = bunker.new(1, 100)
        with self.assertRaises(ValueError):
            bunker.start(state, 101)
        for uid in range(1, 17):
            bunker.join(state, uid, str(uid))
        with self.assertRaises(ValueError):
            bunker.join(state, 17, "17")
        with self.assertRaises(ValueError):
            bunker.configure(state, {"max_players": 15}, 101)
        timeout(state)
        self.assertEqual(state["capacity"], 8)
        self.assertEqual(state["card_updates"], list(range(1, 17)))

    def test_all_sizes_and_modes_with_timeouts(self):
        for count in range(4, 17):
            for mode in ("random", "simultaneous", "turn", "category"):
                with self.subTest(count=count, mode=mode):
                    state = game(count, reveal_mode=mode, final_test=False)
                    for _ in range(120):
                        if state["status"] == "finished":
                            break
                        state = json.loads(json.dumps(state))
                        timeout(state)
                    self.assertEqual(state["status"], "finished")
                    self.assertEqual(state["round"], 5)
                    self.assertEqual(len(state["winners"]), (count + 1) // 2)
                    self.assertEqual(len(state["shelter"]), 5)
                    for uid in state["winners"]:
                        revealed = state["players"][str(uid)]["revealed"]
                        self.assertEqual(revealed[0], "profession")
                        self.assertEqual(len(set(revealed)), 5)

    def test_simultaneous_and_timeout(self):
        state = game(auto_reveal=False)
        with self.assertRaises(ValueError):
            bunker.act(state, 1, "reveal", "profession", state["deadline"])
        act(state, 1, "reveal", 1)
        self.assertFalse(state["players"]["1"]["revealed"])
        self.assertFalse(state["events"])
        timeout(state)
        self.assertEqual(state["players"]["1"]["revealed"], ["profession"])
        timeout(state)
        timeout(state)
        self.assertEqual(state["players"]["1"]["revealed"], ["profession"])

    def test_turn_and_departure(self):
        state = game(reveal_mode="turn")
        first, second = state["queue"][:2]
        with self.assertRaises(ValueError):
            act(state, second, "reveal", "profession")
        phase = state["phase"]
        bunker.leave(state, first, 103)
        self.assertEqual(state["phase"], phase + 1)
        self.assertEqual(bunker.waiting_players(state), [second])
        timeout(state)
        self.assertEqual(state["players"][str(second)]["revealed"], ["profession"])

    def test_tie_defense_and_secret_vote(self):
        state = game(rounds=1, reveal_mode="random", secret_vote=True)
        timeout(state)
        state["events"].clear()
        act(state, 1, "vote", 3)
        act(state, 1, "vote", 2)
        act(state, 2, "vote", 1)
        self.assertFalse(state["events"])
        timeout(state)
        self.assertFalse(state["last_votes"])
        self.assertEqual(state["status"], "defense")
        self.assertEqual(state["candidates"], [1, 2])
        timeout(state)
        self.assertTrue(state["revote"])
        with self.assertRaises(ValueError):
            act(state, 1, "vote", 3)
        act(state, 3, "vote", 1)
        timeout(state)
        self.assertFalse(state["players"]["1"]["alive"])
        self.assertEqual(state["status"], "vote")
        self.assertFalse(state["revote"])

    def test_exiles_share_one_vote(self):
        state = game(6, rounds=1, reveal_mode="random", exiles_vote=True, secret_vote=False)
        timeout(state)
        for victim in (1, 2):
            act(state, 6, "vote", victim)
            timeout(state)
        act(state, 1, "vote", 3)
        act(state, 2, "vote", 3)
        act(state, 3, "vote", 4)
        timeout(state)
        self.assertEqual(state["results"][-1]["counts"]["3"], 1)
        self.assertEqual(state["status"], "defense")
        self.assertEqual(state["last_votes"], {"1": 3, "2": 3, "3": 4})

    def test_shields_and_departure_during_defense(self):
        state = game(6, rounds=1, reveal_mode="random", final_test=False)
        for uid in (1, 2, 3, 4):
            state["players"][str(uid)]["special"] = "shield"
        for uid in (1, 2, 3):
            act(state, uid, "special", uid)
        self.assertFalse(bunker.targets(state, 4))
        timeout(state)
        timeout(state)
        self.assertEqual(state["status"], "defense")
        self.assertEqual(state["candidates"], [4, 5, 6])
        bunker.leave(state, 4, state["phase_started"] + 1)
        self.assertEqual(state["candidates"], [5, 6])
        while state["status"] != "finished":
            timeout(state)
        self.assertEqual(state["winners"], [1, 2, 3])

    def test_specials_and_shared_category(self):
        state = game(reveal_mode="category")
        timeout(state)
        for uid, special in enumerate(("inspect", "swap", "reveal"), 1):
            state["players"][str(uid)]["special"] = special
        act(state, 1, "special", 4)
        act(state, 2, "special", 4)
        act(state, 3, "special", 3)
        self.assertFalse(bunker.targets(state, 1))
        self.assertEqual(len(state["players"]["4"]["revealed"]), 2)
        timeout(state)
        for player in state["players"].values():
            self.assertNotIn(state["category"], player["revealed"])

    def test_guard_and_double_vote(self):
        state = game(rounds=1, reveal_mode="random", secret_vote=True)
        state["players"]["1"]["special"] = "guard"
        state["players"]["2"]["special"] = "boost"
        act(state, 1, "special", 4)
        act(state, 2, "special", 2)
        self.assertTrue(state["players"]["4"]["shield"])
        self.assertFalse(bunker.targets(state, 1))
        timeout(state)
        self.assertNotIn(4, state["candidates"])
        act(state, 2, "vote", 1)
        act(state, 1, "vote", 2)
        act(state, 3, "vote", 2)
        timeout(state)
        self.assertEqual(state["results"][-1]["counts"], {"1": 2, "2": 2, "3": 0})
        self.assertEqual(state["status"], "defense")
        timeout(state)
        act(state, 2, "vote", 1)
        timeout(state)
        self.assertEqual(state["results"][-1]["counts"]["1"], 1)

    def test_peek_is_private_and_reroll_preserves_reveals(self):
        state = game(reveal_mode="random")
        players = state["players"]
        players["1"]["special"] = "peek"
        players["2"]["special"] = "reroll"
        act(state, 1, "special", 3)
        private = [event for event in state["events"] if event["to"] is not None]
        self.assertEqual([event["to"] for event in private], [1])
        self.assertEqual(players["3"]["revealed"], ["profession"])
        self.assertNotIn(private[0]["text"], state["history"]["1"])
        before = players["2"]["profile"].copy()
        act(state, 2, "special", 2)
        after = players["2"]["profile"]
        changed = [key for key in before if before[key] != after[key]]
        self.assertEqual(len(changed), 1)
        key = changed[0]
        self.assertNotIn(key, players["2"]["revealed"])
        self.assertEqual(len({p["profile"][key] for p in players.values()}), len(players))

    def test_scout_retains_early_reveals(self):
        state = game(rounds=5, reveal_mode="random")
        state["players"]["1"]["special"] = "scout"
        state["players"]["2"]["special"] = "scout"
        act(state, 1, "special", 1)
        act(state, 2, "special", 2)
        self.assertEqual(state["shelter"], state["_shelter"][:3])
        timeout(state)
        self.assertEqual(state["round"], 2)
        self.assertEqual(state["shelter"], state["_shelter"][:3])

    def test_final_test_failure(self):
        state = game(rounds=1, reveal_mode="random", progressive_shelter=False)
        self.assertEqual(len(state["shelter"]), 5)
        state["_test"]["values"] = []
        while state["status"] != "finished":
            timeout(state)
        self.assertFalse(state["success"])
        self.assertEqual(state["winners"], [])
        self.assertEqual(len(state["survivors"]), 2)
