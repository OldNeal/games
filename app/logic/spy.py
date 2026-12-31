"""State transitions for a single Spy game. The caller serializes mutations."""

import random
from collections import Counter

from app.logic.spy_config import DEFAULTS, config, updated
from app.logic.spy_content import LOCATIONS

ACTIVE = ("lobby", "discussion", "vote")


def new(creator, now):
    return {
        "game": "spy",
        "config": DEFAULTS.copy(),
        "creator": creator,
        "creator_left": False,
        "status": "lobby",
        "phase": 0,
        "phase_started": now,
        "deadline": now + DEFAULTS["lobby_seconds"],
        "players": {},
        "events": [],
        "spy": None,
        "locations": [],
        "location": "",
        "guess": None,
        "votes": {},
        "suspect": None,
        "winner": None,
        "winners": [],
    }


def join(s, uid, name):
    if s["status"] != "lobby":
        raise ValueError("Регистрация закрыта.")
    if str(uid) in s["players"]:
        raise ValueError("Вы уже участвуете.")
    if len(s["players"]) >= config(s)["max_players"]:
        raise ValueError("Все места заняты.")
    if uid == s["creator"]:
        s["creator_left"] = False
    s["players"][str(uid)] = {"name": name, "role": None, "alive": True, "left": False}


def configure(s, patch, now):
    if s["status"] != "lobby" or now >= s["deadline"]:
        raise ValueError("Настройки доступны только во время набора.")
    rules = updated(config(s), patch)
    if len(s["players"]) > rules["max_players"]:
        raise ValueError("В партии уже больше игроков, чем новый максимум.")
    if rules["lobby_seconds"] != config(s)["lobby_seconds"]:
        s["deadline"] = max(now, s["phase_started"] + rules["lobby_seconds"])
    s["config"] = rules
    s["config_revision"] = s.get("config_revision", 0) + 1


def cancel(s):
    if s["status"] not in ACTIVE:
        raise ValueError("Игра уже завершена.")
    s.update(status="cancelled", deadline=0, votes={})
    s["events"].append({"text": "🛑 Партия отменена.", "to": None})


def _alive(s):
    return [int(key) for key, player in s["players"].items() if player["alive"]]


def _phase(s, status, now):
    s.update(status=status, phase=s["phase"] + 1, phase_started=now,
             deadline=now + config(s)[f"{status}_seconds"])


def start(s, now):
    if s["status"] != "lobby" or now >= s["deadline"]:
        raise ValueError("Регистрация закрыта.")
    if s["creator_left"]:
        raise ValueError("Досрочный старт недоступен.")
    _start(s, now)


def _start(s, now):
    players = _alive(s)
    minimum = config(s)["min_players"]
    if len(players) < minimum:
        raise ValueError(f"Для старта нужно минимум {minimum} игроков.")
    spy = random.choice(players)
    locations = random.sample(LOCATIONS, config(s)["location_count"])
    s.update(spy=spy, locations=locations, location=random.choice(locations))
    for uid in players:
        s["players"][str(uid)]["role"] = "spy" if uid == spy else "civilian"
    _phase(s, "discussion", now)


def can_guess(s, uid):
    return s["status"] in ("discussion", "vote") and uid == s["spy"] and config(s)["allow_guess"]


def targets(s, uid):
    if s["status"] != "vote":
        return []
    players = _alive(s)
    if uid not in players:
        return []
    return [other for other in players if other != uid]


def waiting_players(s):
    if s["status"] != "vote":
        return []
    return [uid for uid in _alive(s) if str(uid) not in s["votes"]]


def _finish(s, spy_wins):
    winner = "spy" if spy_wins else "town"
    winners = [s["spy"]] if spy_wins else [uid for uid in _alive(s) if uid != s["spy"]]
    s.update(status="finished", deadline=0, winner=winner, winners=winners)


def _resolve(s):
    leaders = Counter(s["votes"].values()).most_common(2)
    if leaders and (len(leaders) == 1 or leaders[0][1] > leaders[1][1]):
        s["suspect"] = leaders[0][0]
    _finish(s, s["suspect"] != s["spy"])


def act(s, uid, action, target, now):
    if now >= s["deadline"]:
        raise ValueError("Время выбора истекло.")
    if type(target) is not int:
        raise ValueError("Этот выбор недоступен.")
    if action == "guess" and can_guess(s, uid) and 0 <= target < len(s["locations"]):
        s["guess"] = s["locations"][target]
        _finish(s, s["guess"] == s["location"])
    elif action == "vote" and target in targets(s, uid):
        s["votes"][str(uid)] = target
        if not waiting_players(s):
            _resolve(s)
    else:
        raise ValueError("Этот выбор недоступен.")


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
    player.update(alive=False, left=True)
    s["events"].append({"text": f"🚪 {player['name']} выходит из игры.", "to": None})
    s["votes"].pop(key, None)
    s["votes"] = {voter: target for voter, target in s["votes"].items() if target != uid}
    if uid == s["spy"]:
        _finish(s, False)
    elif len(_alive(s)) == 1:
        _finish(s, True)
    elif s["status"] == "vote" and not waiting_players(s):
        _resolve(s)


def expire(s, now):
    if s["status"] not in ACTIVE:
        raise ValueError("Игра уже завершена.")
    if now < s["deadline"]:
        raise ValueError("Время ещё не истекло.")
    if s["status"] == "lobby":
        if len(s["players"]) >= config(s)["min_players"]:
            _start(s, now)
        else:
            cancel(s)
    elif s["status"] == "discussion":
        _phase(s, "vote", now)
    else:
        _resolve(s)
