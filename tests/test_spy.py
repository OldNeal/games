import json
import unittest

from app.logic import spy
from app.logic.spy_content import LOCATIONS


def game(**rules):
    state = spy.new(1, 100)
    spy.configure(state, {"min_players": 4, "location_count": 5, **rules}, 101)
    for uid in range(1, 5):
        spy.join(state, uid, f"Игрок {uid}")
    spy.start(state, 102)
    return json.loads(json.dumps(state))


def civilians(state):
    return [int(key) for key in state["players"] if int(key) != state["spy"]]


def timeout(state):
    spy.expire(state, state["deadline"])


def act(state, uid, action, target):
    spy.act(state, uid, action, target, state["phase_started"] + 1)


class SpyTests(unittest.TestCase):
    def test_lobby_limits_and_timeout(self):
        state = spy.new(1, 100)
        spy.configure(state, {"min_players": 4, "max_players": 4, "lobby_seconds": 30}, 101)
        self.assertEqual(state["deadline"], 130)
        with self.assertRaises(ValueError):
            spy.start(state, 102)
        for uid in range(1, 5):
            spy.join(state, uid, str(uid))
        with self.assertRaises(ValueError):
            spy.join(state, 5, "5")
        with self.assertRaises(ValueError):
            spy.start(state, 130)
        timeout(state)
        self.assertEqual(state["status"], "discussion")
        with self.assertRaises(ValueError):
            spy.configure(state, {"allow_guess": False}, 131)
        state = spy.new(1, 100)
        timeout(state)
        self.assertEqual(state["status"], "cancelled")

    def test_deal_and_phases(self):
        state = game(discussion_seconds=90, vote_seconds=30)
        self.assertEqual(state["deadline"], 192)
        self.assertEqual(len(set(state["locations"])), 5)
        self.assertTrue(set(state["locations"]).issubset(LOCATIONS))
        self.assertIn(state["location"], state["locations"])
        for key, player in state["players"].items():
            role = "spy" if int(key) == state["spy"] else "civilian"
            self.assertEqual(player["role"], role)
        with self.assertRaises(ValueError):
            act(state, 1, "vote", 2)
        timeout(state)
        self.assertEqual(state["status"], "vote")
        self.assertEqual(state["deadline"], 222)
        self.assertEqual(spy.waiting_players(state), [1, 2, 3, 4])
        self.assertEqual(spy.targets(state, 1), [2, 3, 4])

    def test_guess_ends_game_once_in_either_phase(self):
        for phase in ("discussion", "vote"):
            for correct in (True, False):
                with self.subTest(phase=phase, correct=correct):
                    state = game(allow_guess=True)
                    if phase == "vote":
                        timeout(state)
                    agent = state["spy"]
                    index = state["locations"].index(state["location"])
                    if not correct:
                        index = (index + 1) % len(state["locations"])
                    act(state, agent, "guess", index)
                    self.assertEqual(state["guess"], state["locations"][index])
                    self.assertEqual(state["status"], "finished")
                    self.assertEqual(state["winner"], "spy" if correct else "town")
                    self.assertEqual(state["winners"], [agent] if correct else civilians(state))
                    with self.assertRaises(ValueError):
                        act(state, agent, "guess", 0)

    def test_invalid_guesses_keep_attempt(self):
        state = game(allow_guess=True)
        agent = state["spy"]
        for uid, index in [(civilians(state)[0], 0), (999, 0), (agent, -1), (agent, 5), (agent, True)]:
            with self.assertRaises(ValueError):
                act(state, uid, "guess", index)
        with self.assertRaises(ValueError):
            spy.act(state, agent, "guess", 0, state["deadline"])
        self.assertIsNone(state["guess"])
        act(state, agent, "guess", 0)
        self.assertEqual(state["guess"], state["locations"][0])
        state = game(allow_guess=False)
        with self.assertRaises(ValueError):
            act(state, state["spy"], "guess", 0)

    def test_unique_plurality_after_vote_change(self):
        state = game()
        timeout(state)
        agent = state["spy"]
        first, second, third = civilians(state)
        for uid, target in [(first, first), (first, 0), (999, agent)]:
            with self.assertRaises(ValueError):
                act(state, uid, "vote", target)
        act(state, first, "vote", second)
        act(state, first, "vote", agent)
        act(state, second, "vote", agent)
        act(state, agent, "vote", first)
        self.assertEqual(spy.waiting_players(state), [third])
        act(state, third, "vote", second)
        self.assertEqual(state["suspect"], agent)
        self.assertEqual(state["winner"], "town")
        self.assertEqual(state["winners"], civilians(state))

    def test_timeout_with_no_votes_tie_or_wrong_suspect(self):
        for count in (0, 1, 2):
            with self.subTest(count=count):
                state = game()
                timeout(state)
                first, second, _ = civilians(state)
                if count:
                    act(state, state["spy"], "vote", first)
                if count == 2:
                    act(state, first, "vote", second)
                timeout(state)
                self.assertEqual(state["winner"], "spy")
                self.assertEqual(state["suspect"], first if count == 1 else None)

    def test_departures_remove_ballots_and_exclude_leavers(self):
        state = game()
        timeout(state)
        first, second, third = civilians(state)
        act(state, first, "vote", second)
        act(state, second, "vote", state["spy"])
        act(state, third, "vote", state["spy"])
        spy.leave(state, second, state["phase_started"] + 1)
        self.assertEqual(state["votes"], {str(third): state["spy"]})
        self.assertNotIn(second, spy.targets(state, first))
        self.assertEqual(spy.targets(state, second), [])
        spy.leave(state, state["spy"], state["phase_started"] + 2)
        self.assertEqual(state["winner"], "town")
        self.assertEqual(state["winners"], [first, third])
