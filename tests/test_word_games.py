import json
import unittest
from unittest.mock import patch

from app.logic import word_games as games
from app.logic.word_content import CHARACTERS, WORDS


def game(kind, **rules):
    state = games.new(1, 100, kind)
    games.configure(state, rules, 101)
    for uid in (1, 2):
        games.join(state, uid, str(uid))
    games.start(state, 102)
    return json.loads(json.dumps(state))


class WordGamesTests(unittest.TestCase):
    def test_lobby_and_cancel(self):
        for kind in ("crocodile", "whoami"):
            state = games.new(1, 100, kind)
            games.join(state, 1, "1")
            self.assertEqual(state["deadline"], 0)
            with self.assertRaises(ValueError):
                games.start(state, 101)
            with self.assertRaises(ValueError):
                games.join(state, 1, "1")
            games.join(state, 2, "2")
            games.start(state, 102)
            self.assertEqual(state["phase"], 1)
            with self.assertRaises(ValueError):
                games.configure(state, {"score_limit": 1}, 103)
            games.cancel(state)
            self.assertEqual(state["status"], "cancelled")
            self.assertFalse(games.guess(state, 1, "1", state["word"]))

    def test_crocodile_automatic_join_and_winner(self):
        state = game("crocodile", score_limit=2)
        first = state["explainer"]
        answer = state["word"]
        snapshot = json.dumps(state)
        self.assertTrue(games.matches(state, 3, answer))
        self.assertFalse(games.guess(state, 3, "3", "Это вопрос?"))
        self.assertEqual(json.dumps(state), snapshot)
        self.assertTrue(games.guess(state, 3, "3", answer))
        self.assertEqual(state["explainer"], 3)
        self.assertEqual(state["phase"], 2)
        self.assertNotEqual(state["word"], answer)
        self.assertEqual(state["players"]["3"]["score"], 1)
        self.assertEqual(state["players"][str(first)]["score"], 0)
        games.guess(state, first, str(first), state["word"])
        games.guess(state, 3, "3", state["word"])
        self.assertEqual(state["status"], "finished")
        self.assertEqual(state["winners"], [3])
        self.assertFalse(games.guess(state, 1, "1", state["word"]))

    def test_crocodile_explainer_leaves(self):
        state = game("crocodile")
        games.join(state, 3, "3")
        first = state["explainer"]
        answer = state["word"]
        games.leave(state, first, 103)
        self.assertNotEqual(state["explainer"], first)
        self.assertNotEqual(state["word"], answer)
        self.assertEqual(state["phase"], 2)
        games.leave(state, 3, 104)
        self.assertEqual(state["status"], "finished")
        self.assertEqual(state["winners"], [])

    def test_clue_rules(self):
        for rule in ("change", "warn", "penalty"):
            with self.subTest(rule=rule):
                state = game("crocodile", violation=rule)
                uid = state["explainer"]
                player = state["players"][str(uid)]
                player["score"] = 1
                state["word"] = "Ночные ястребы"
                self.assertFalse(games.guess(state, uid, "Игрок", "Они работают после заката"))
                self.assertTrue(games.guess(state, uid, "Игрок", "Они работают ночью"))
                self.assertEqual(player["score"], 0 if rule == "penalty" else 1)
                self.assertEqual(state["phase"], 2 if rule == "change" else 1)
                self.assertEqual(state["word"] == "Ночные ястребы", rule != "change")
        state = game("crocodile", check_clues=False)
        self.assertFalse(games.guess(state, state["explainer"], "Игрок", state["word"]))

    def test_whoami_independent_answers_and_rejoin(self):
        state = game("whoami", score_limit=2, skip_limit=1)
        first, second = state["players"].values()
        answer = first["character"]
        other = second["character"]
        self.assertNotEqual(answer, other)
        self.assertFalse(games.guess(state, 3, "3", answer))
        self.assertFalse(games.guess(state, 1, "1", other))
        self.assertTrue(games.guess(state, 1, "1", answer))
        self.assertEqual(second["character"], other)
        self.assertEqual(first["score"], 1)
        self.assertEqual(state["phase"], 1)
        games.skip(state, 1)
        current = first["character"]
        self.assertNotEqual(current, answer)
        self.assertNotIn(current, str(state["events"]))
        games.join(state, 3, "3")
        games.leave(state, 1, 103)
        self.assertFalse(games.guess(state, 1, "1", current))
        games.join(state, 1, "1")
        self.assertEqual(first["character"], current)
        self.assertEqual(first["revision"], 4)
        with self.assertRaises(ValueError):
            games.skip(state, 1)
        games.guess(state, 1, "1", current)
        self.assertEqual(state["winners"], [1])

    def test_capacity_and_recycling(self):
        with patch.object(games, "CHARACTERS", dict.fromkeys(("А", "Б", "В", "Г"), ())):
            state = game("whoami", skip_limit=0)
            games.join(state, 3, "3")
            with self.assertRaises(ValueError):
                games.join(state, 4, "4")
            for _ in range(10):
                previous = state["players"]["1"]["character"]
                games.skip(state, 1)
                characters = {player["character"] for player in state["players"].values()}
                self.assertEqual(len(characters), 3)
                self.assertNotIn(previous, characters)
                self.assertLessEqual(len(state["used"]), 4)
            games.leave(state, 1, 103)
            for _ in range(2):
                games.skip(state, 2)
            games.join(state, 1, "1")
            self.assertEqual(len({player["character"] for player in state["players"].values()}), 3)

    def test_skip_permissions(self):
        state = game("crocodile", skip_limit=1)
        uid = state["explainer"]
        with self.assertRaises(ValueError):
            games.skip(state, 3 - uid)
        games.skip(state, uid)
        self.assertEqual(state["phase"], 2)
        with self.assertRaises(ValueError):
            games.skip(state, uid)
        state = game("whoami", allow_skip=False)
        with self.assertRaises(ValueError):
            games.skip(state, 1)

    def test_matching(self):
        state = game("whoami")
        state["players"]["1"]["character"] = "Клейн Моретти"
        for text in ("Клейн!", "Это КЛЕЙН МОРЕТТИ?", "Чжоу Минжуй", "Клйен", "Я — Клейн?"):
            self.assertTrue(games.matches(state, 1, text), text)
        for text in ("Клейн или Амон?", "я не Клейн", "Шум"):
            self.assertFalse(games.matches(state, 1, text), text)
        state = game("crocodile")
        state["word"] = "Замок Сефиры"
        self.assertTrue(games.matches(state, 3, "Серый туман"))
        self.assertTrue(games.matches(state, state["explainer"], "в тумане"))
        for answer in ("Церковь Бога Пара и Машин", "Перо 0-08"):
            state["word"] = answer
            self.assertFalse(games.matches(state, state["explainer"], "И ещё 0"))
            self.assertTrue(games.matches(state, state["explainer"], answer))
        for kind, entries in (("whoami", CHARACTERS), ("crocodile", CHARACTERS | WORDS)):
            self.assertEqual(games.catalog(kind, "all"), entries)
            self.assertEqual(games.catalog(kind, "lotm"), entries)
