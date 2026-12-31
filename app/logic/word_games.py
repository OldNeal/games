"""State transitions for Crocodile and Who am I. The caller serializes mutations."""

import random

from app.logic import word_matching
from app.logic.word_config import CONFIGS
from app.logic.word_content import CHARACTERS, WORDS

ACTIVE = ("lobby", "playing")


def catalog(game, title):
    titles = {"lotm": CHARACTERS if game == "whoami" else CHARACTERS | WORDS}
    if title == "all":
        return {name: aliases for entries in titles.values() for name, aliases in entries.items()}
    return titles[title]


def new(creator, now, game):
    return {
        "game": game,
        "config": CONFIGS[game].DEFAULTS.copy(),
        "creator": creator,
        "creator_left": False,
        "status": "lobby",
        "phase": 0,
        "phase_started": now,
        "deadline": 0,
        "players": {},
        "events": [],
        "explainer": 0,
        "word": "",
        "used": [],
        "winner": None,
        "winners": [],
    }


def _alive(s):
    return [int(key) for key, player in s["players"].items() if player["alive"]]


def _event(s, text):
    s["events"].append({"text": text, "to": None})


def _check_capacity(game, title, size):
    # Keep one spare character available for every replacement.
    if game == "whoami" and size >= len(catalog(game, title)):
        raise ValueError("Все места заняты.")


def _draw(s):
    entries = catalog(s["game"], s["config"]["title"])
    occupied = {s["word"]} if s["game"] == "crocodile" else {
        player["character"] for player in s["players"].values() if player["alive"]
    }
    available = entries.keys() - occupied
    fresh = available.difference(s["used"])
    if not fresh:
        s["used"].clear()
        fresh = available
    answer = random.choice(sorted(fresh))
    s["used"].append(answer)
    return answer


def _assign_character(s, player):
    character = player.pop("previous_character", "") or _draw(s)
    # A returning player can reclaim the card only while nobody else has held it.
    for other in s["players"].values():
        if other.get("previous_character") == character:
            del other["previous_character"]
    player["character"] = character
    player["revision"] += 1


def _assign_word(s, uid):
    s["word"] = _draw(s)
    s["explainer"] = uid
    s["phase"] += 1
    for key, player in s["players"].items():
        if player["alive"]:
            player["role"] = "explainer" if int(key) == uid else "guesser"


def join(s, uid, name):
    if s["status"] not in ACTIVE:
        raise ValueError("Игра уже завершена.")
    key = str(uid)
    player = s["players"].get(key)
    if player and player["alive"]:
        raise ValueError("Вы уже участвуете.")
    _check_capacity(s["game"], s["config"]["title"], len(_alive(s)) + 1)
    if uid == s["creator"]:
        s["creator_left"] = False
    if not player:
        player = {"score": 0, "skips": 0, "revision": 0, "character": ""}
        s["players"][key] = player
    player.update(name=name, role=None, alive=True, left=False)
    if s["status"] == "playing":
        player["role"] = "guesser"
        if s["game"] == "whoami":
            _assign_character(s, player)
        _event(s, f"👋 {name} присоединяется к игре.")


def configure(s, patch, now):
    if s["status"] != "lobby":
        raise ValueError("Настройки доступны только во время набора.")
    rules = CONFIGS[s["game"]].updated(s["config"], patch)
    _check_capacity(s["game"], rules["title"], len(s["players"]))
    s["config"] = rules
    s["config_revision"] = s.get("config_revision", 0) + 1


def start(s, now):
    if s["status"] != "lobby":
        raise ValueError("Набор завершён.")
    players = _alive(s)
    if len(players) < 2:
        raise ValueError("Для старта нужно минимум 2 игрока.")
    s.update(status="playing", phase_started=now)
    if s["game"] == "crocodile":
        _assign_word(s, random.choice(players))
    else:
        s["phase"] += 1
        for player in s["players"].values():
            player["role"] = "guesser"
            _assign_character(s, player)


def cancel(s):
    if s["status"] not in ACTIVE:
        raise ValueError("Игра уже завершена.")
    s["status"] = "cancelled"
    _event(s, "🛑 Партия отменена.")


def leave(s, uid, now):
    if s["status"] not in ACTIVE:
        raise ValueError("Игра уже завершена.")
    key = str(uid)
    player = s["players"].get(key)
    if not player or not player["alive"]:
        raise ValueError("Вы не участвуете в игре.")
    if s["status"] == "lobby":
        if uid == s["creator"]:
            s["creator_left"] = True
        del s["players"][key]
        if not s["players"]:
            cancel(s)
        return
    if s["game"] == "whoami":
        player["previous_character"] = player["character"]
    player.update(alive=False, left=True, role=None, character="")
    _event(s, f"🚪 {player['name']} выходит из игры.")
    remaining = _alive(s)
    if len(remaining) < 2:
        s.update(status="finished", explainer=0, word="")
        _event(s, "В игре осталось меньше двух участников.")
    elif uid == s["explainer"]:
        _assign_word(s, random.choice(remaining))


def skip(s, uid):
    if s["status"] != "playing":
        raise ValueError("Игра не идёт.")
    player = s["players"].get(str(uid))
    if not player or not player["alive"]:
        raise ValueError("Вы не участвуете в игре.")
    if s["game"] == "crocodile" and uid != s["explainer"]:
        raise ValueError("Пропустить слово может только объясняющий.")
    rules = s["config"]
    if not rules["allow_skip"]:
        raise ValueError("Пропуски отключены.")
    if rules["skip_limit"] and player["skips"] >= rules["skip_limit"]:
        raise ValueError("Вы использовали все пропуски.")
    player["skips"] += 1
    if s["game"] == "crocodile":
        _assign_word(s, uid)
        _event(s, f"⏭ {player['name']} пропускает слово.")
    else:
        _assign_character(s, player)
        _event(s, f"⏭ {player['name']} меняет персонажа.")


def _violation(s, uid):
    player = s["players"][str(uid)]
    rule = s["config"]["violation"]
    message = f"⚠️ {player['name']} использует запрещённое слово."
    if rule == "change":
        _assign_word(s, uid)
        message += " Объясняющий получает новое слово."
    elif rule == "penalty" and player["score"] > 0:
        player["score"] -= 1
        message += " Снято одно очко."
    _event(s, message)


def matches(s, uid, text):
    """Check a message without mutating state or drawing a new answer."""
    if s["status"] != "playing" or not text:
        return False
    entries = catalog(s["game"], s["config"]["title"])
    if s["game"] == "whoami":
        player = s["players"].get(str(uid))
        if not player or not player["alive"]:
            return False
        return word_matching.matches(text, player["character"], entries, character=True)
    if uid == s["explainer"]:
        return s["config"]["check_clues"] and word_matching.violates(text, s["word"], entries)
    return word_matching.matches(text, s["word"], entries)


def guess(s, uid, name, text):
    if not matches(s, uid, text):
        return False
    if uid == s["explainer"]:
        _violation(s, uid)
        return True
    player = s["players"].get(str(uid))
    if not player or not player["alive"]:
        join(s, uid, name)
        player = s["players"][str(uid)]
    answer = player["character"] if s["game"] == "whoami" else s["word"]
    player["score"] += 1
    _event(s, f"✅ {player['name']} угадывает «{answer}» и получает очко.")
    if player["score"] >= s["config"]["score_limit"]:
        s.update(status="finished", winner=uid, winners=[uid])
    elif s["game"] == "crocodile":
        _assign_word(s, uid)
    else:
        _assign_character(s, player)
    return True
