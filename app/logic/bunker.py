"""Transitions for one shelter game. The caller serializes mutations."""

import random
from collections import Counter

from app.logic.bunker_config import DEFAULTS, updated
from app.logic.bunker_content import CATEGORIES, SPECIALS, deal, replacement

ACTIVE = ("lobby", "reveal", "discussion", "vote", "defense")


def capacity(count, rules=DEFAULTS):
    return (count * rules["capacity_percent"] + 99) // 100


def new(creator, now):
    return {
        "game": "bunker",
        "config": DEFAULTS.copy(),
        "creator": creator,
        "creator_left": False,
        "status": "lobby",
        "phase": 0,
        "phase_started": now,
        "deadline": now + DEFAULTS["lobby_seconds"],
        "players": {},
        "events": [],
        "card_updates": [],
        "history": {},
        "results": [],
        "round": 0,
        "round_votes": 0,
        "capacity": 0,
        "disaster": "",
        "shelter": [],
        "category": None,
        "queue": [],
        "pending": {},
        "candidates": [],
        "revote": False,
        "votes": {},
        "last_votes": {},
        "winner": None,
        "winners": [],
        "survivors": [],
        "success": None,
        "test": None,
    }


def _emit(s, text, *, announce=True):
    if announce:
        s["events"].append({"text": text, "to": None})
    s["history"].setdefault(str(s["round"]), []).append(text)


def _phase(s, status, now):
    s.update(status=status, phase=s["phase"] + 1, phase_started=now,
             deadline=now + s["config"][f"{status}_seconds"])


def _alive(s):
    return [int(key) for key, player in s["players"].items() if player["alive"]]


def join(s, uid, name):
    if s["status"] != "lobby":
        raise ValueError("Регистрация закрыта.")
    if str(uid) in s["players"]:
        raise ValueError("Вы уже участвуете.")
    if len(s["players"]) >= s["config"]["max_players"]:
        raise ValueError("Все места заняты.")
    if uid == s["creator"]:
        s["creator_left"] = False
    s["players"][str(uid)] = {
        "name": name, "alive": True, "left": False, "profile": {},
        "revealed": [], "special": None, "shield": False,
    }


def configure(s, patch, now):
    if s["status"] != "lobby" or now >= s["deadline"]:
        raise ValueError("Настройки доступны только во время набора.")
    rules = updated(s["config"], patch)
    if len(s["players"]) > rules["max_players"]:
        raise ValueError("В партии уже больше игроков, чем новый максимум.")
    if rules["lobby_seconds"] != s["config"]["lobby_seconds"]:
        s["deadline"] = max(now, s["phase_started"] + rules["lobby_seconds"])
    s["config"] = rules
    s["config_revision"] = s.get("config_revision", 0) + 1


def cancel(s):
    if s["status"] not in ACTIVE:
        raise ValueError("Игра уже завершена.")
    s.update(status="cancelled", deadline=0, queue=[], pending={}, candidates=[], votes={})
    _emit(s, "🛑 Поиск убежища прекращён.")


def start(s, now):
    if s["status"] != "lobby" or now >= s["deadline"]:
        raise ValueError("Регистрация закрыта.")
    if (not s["config"]["early_start"] and not s.get("manual_lobby")) or s["creator_left"]:
        raise ValueError("Досрочный старт недоступен.")
    _start(s, now)


def _start(s, now):
    count = len(s["players"])
    minimum = s["config"]["min_players"]
    if count < minimum:
        raise ValueError(f"Для старта нужно минимум {minimum} игроков.")
    cards = deal(count, s["config"])
    for player, profile, special in zip(s["players"].values(), cards["profiles"],
                                        cards["specials"], strict=True):
        player.update(profile=profile, special=special)
    s.update(capacity=capacity(count, s["config"]), disaster=cards["disaster"],
             _shelter=cards["shelter"], _test=cards["test"], card_updates=_alive(s))
    categories = [key for key in cards["profiles"][0] if key != "profession"]
    s["_categories"] = ["profession"] + random.sample(categories, s["config"]["rounds"] - 1)
    _next_round(s, now)


def _next_round(s, now):
    rules = s["config"]
    rounds = rules["rounds"]
    if s["round"] == rounds:
        _finish(s)
        return
    s["round"] += 1
    number = s["round"]
    features = s["_shelter"]
    visible = max(len(s["shelter"]), (len(features) * number + rounds - 1) // rounds)
    s["shelter"] = features[:visible] if rules["progressive_shelter"] else features.copy()
    for player in s["players"].values():
        player["shield"] = False
    # Spread the required expulsions over the configured rounds, accounting for departures.
    total = len(s["players"]) - s["capacity"]
    removed = len(s["players"]) - len(_alive(s))
    s["round_votes"] = max(0, total * number // rounds - removed)
    mode = rules["reveal_mode"]
    s["category"] = s["_categories"][number - 1] if number == 1 or mode == "category" else None
    s["queue"] = [uid for uid in _alive(s) if _hidden(s["players"][str(uid)])]
    s.update(candidates=[], revote=False, votes={})
    _phase(s, "reveal", now)
    if mode == "turn":
        random.shuffle(s["queue"])
    if mode == "random":
        _auto_reveal(s, now)
    elif not s["queue"]:
        _phase(s, "discussion", now)


def _hidden(player):
    return [key for key in player["profile"] if key not in player["revealed"]]


def reveal_choices(s, uid):
    if s["status"] != "reveal" or uid not in s["queue"]:
        return []
    if s["config"]["reveal_mode"] == "turn" and s["queue"][0] != uid:
        return []
    if s["category"]:
        return [s["category"]]
    return _hidden(s["players"][str(uid)])


def _reveal(s, uid, category):
    player = s["players"][str(uid)]
    player["revealed"].append(category)
    s["card_updates"].append(uid)
    _emit(s, f"📂 {player['name']} · {CATEGORIES[category]} — {player['profile'][category]}", announce=False)


def _auto_reveal(s, now):
    mode = s["config"]["reveal_mode"]
    pending = s["queue"][:1] if mode == "turn" else s["queue"].copy()
    for uid in pending:
        if s["config"]["auto_reveal"] or mode == "random" or s["round"] == 1:
            s["pending"][str(uid)] = random.choice(reveal_choices(s, uid))
        s["queue"].remove(uid)
    _advance_reveal(s, now)


def _advance_reveal(s, now):
    if not s["queue"] or s["config"]["reveal_mode"] == "turn":
        for key, category in s["pending"].items():
            _reveal(s, int(key), category)
        s["pending"].clear()
    if not s["queue"]:
        _phase(s, "discussion", now)
    elif s["config"]["reveal_mode"] == "turn":
        _phase(s, "reveal", now)


def _extra_choices(s, player):
    reserved = s["_categories"][s["round"]:] if s["config"]["reveal_mode"] == "category" else ()
    return [key for key in _hidden(player) if key not in reserved]


def _special_targets(s, uid, player):
    special = player["special"]
    if not player["alive"] or not special or not s["config"]["specials"]:
        return []
    if special in ("shield", "guard"):
        available = sum(not p["shield"] for p in s["players"].values() if p["alive"])
        if available <= s["round_votes"]:
            return []
        if special == "shield":
            return [uid]
        return [other for other in _alive(s) if other != uid and not s["players"][str(other)]["shield"]]
    if special == "boost":
        return [uid] if s["round_votes"] else []
    if special == "scout":
        return [uid] if len(s["shelter"]) < len(s["_shelter"]) else []
    if special == "reroll":
        return [uid] if _hidden(player) else []
    if special == "reveal":
        return [uid] if _extra_choices(s, player) else []
    choices = []
    for other in _alive(s):
        if other == uid:
            continue
        target = s["players"][str(other)]
        if special == "peek" and _hidden(target):
            choices.append(other)
        elif special == "inspect" and _extra_choices(s, target):
            choices.append(other)
        elif special == "swap" and set(_hidden(player)).intersection(_hidden(target)):
            choices.append(other)
    return choices


def targets(s, uid):
    player = s["players"].get(str(uid))
    if not player or player["left"]:
        return []
    if s["status"] == "discussion":
        return _special_targets(s, uid, player)
    if s["status"] != "vote" or not (player["alive"] or s["config"]["exiles_vote"]):
        return []
    return [candidate for candidate in s["candidates"] if candidate != uid]


def waiting_players(s):
    if s["status"] == "reveal":
        return [uid for uid in s["queue"] if reveal_choices(s, uid)]
    if s["status"] != "vote":
        return []
    return [int(key) for key in s["players"] if key not in s["votes"] and targets(s, int(key))]


def _special(s, uid, target):
    player = s["players"][str(uid)]
    other = s["players"][str(target)]
    special = player["special"]
    player["special"] = None
    s["card_updates"].append(uid)
    _emit(s, f"⚡ {player['name']} · {SPECIALS[special]}")
    if special == "shield":
        player["shield"] = True
    elif special == "guard":
        other["shield"] = True
        s["card_updates"].append(target)
        _emit(s, f"🛡 {other['name']} под защитой до конца раунда.")
    elif special == "boost":
        player["double_vote"] = True
    elif special == "scout":
        detail = s["_shelter"][len(s["shelter"])]
        s["shelter"].append(detail)
        _emit(s, f"🔦 {detail}")
    elif special == "peek":
        category = random.choice(_hidden(other))
        text = f"👁 {other['name']} · {CATEGORIES[category]} — {other['profile'][category]}"
        s["events"].append({"text": text, "to": uid})
    elif special == "reroll":
        category = random.choice(_hidden(player))
        player["profile"][category] = replacement(s, category)
        s["events"].append({"text": f"🎲 Изменена характеристика «{CATEGORIES[category]}».", "to": uid})
    elif special == "swap":
        common = [key for key in _hidden(player) if key in _hidden(other)]
        category = random.choice(common)
        mine, theirs = player["profile"], other["profile"]
        mine[category], theirs[category] = theirs[category], mine[category]
        s["card_updates"].append(target)
        _emit(s, f"🔄 {CATEGORIES[category]} · {player['name']} ↔ {other['name']}")
    elif special in ("inspect", "reveal"):
        _reveal(s, target, random.choice(_extra_choices(s, other)))


def act(s, uid, action, target, now):
    if now >= s["deadline"]:
        raise ValueError("Время выбора истекло.")
    if action == "reveal" and s["status"] == "reveal":
        if type(target) is int and 1 <= target <= len(CATEGORIES):
            target = list(CATEGORIES)[target - 1]
        if target not in reveal_choices(s, uid):
            raise ValueError("Сейчас эту характеристику открыть нельзя.")
        s["pending"][str(uid)] = target
        s["queue"].remove(uid)
        _advance_reveal(s, now)
        return
    choices = targets(s, uid)
    if type(target) is not int or not choices or (target != 0 and target not in choices):
        raise ValueError("Этот выбор недоступен.")
    if action == "special" and s["status"] == "discussion" and target in choices:
        _special(s, uid, target)
    elif action == "vote" and s["status"] == "vote":
        _vote(s, uid, target, now)
    else:
        raise ValueError("Сейчас это действие недоступно.")


def _vote(s, uid, target, now):
    key = str(uid)
    previous = s["votes"].get(key)
    if previous == target:
        return
    if previous is not None and not s["config"]["change_vote"]:
        raise ValueError("Голос уже принят.")
    s["votes"][key] = target
    if not s["config"]["secret_vote"]:
        name = s["players"][key]["name"]
        choice = s["players"][str(target)]["name"] if target else "воздержался"
        _emit(s, f"🗳 {name} → {choice}", announce=False)
    if not s["config"]["change_vote"] and not waiting_players(s):
        _resolve(s, now)


def _open_vote(s, now):
    if not s["round_votes"]:
        _next_round(s, now)
        return
    s.update(candidates=[uid for uid in _alive(s) if not s["players"][str(uid)]["shield"]],
             votes={}, revote=False)
    _phase(s, "vote", now)


def _resolve(s, now):
    counts = Counter()
    exiles = Counter()
    for key, target in s["votes"].items():
        if target:
            player = s["players"][key]
            if player["alive"]:
                counts[target] += 2 if player.get("double_vote") else 1
            else:
                exiles[target] += 1
    for player in s["players"].values():
        player.pop("double_vote", None)
    if exiles:
        leaders = [target for target in exiles if exiles[target] == max(exiles.values())]
        if len(leaders) == 1:
            counts[leaders[0]] += 1
    highest = max(counts.values(), default=0)
    leaders = [uid for uid in s["candidates"] if counts[uid] == highest]
    s["last_votes"] = {} if s["config"]["secret_vote"] else s["votes"].copy()
    s["votes"].clear()
    result = {"round": s["round"], "phase": s["phase"],
              "counts": {str(uid): counts[uid] for uid in s["candidates"]},
              "victim": None, "revote": s["revote"]}
    s["results"].append(result)
    if len(leaders) > 1 and not s["revote"]:
        s["candidates"] = leaders
        _phase(s, "defense", now)
        return
    victim = random.choice(leaders)
    result["victim"] = victim
    player = s["players"][str(victim)]
    player["alive"] = False
    s["round_votes"] -= 1
    _emit(s, f"🚪 {player['name']} покидает группу.", announce=False)
    _open_vote(s, now)


def _finish(s):
    survivors = _alive(s)
    s.update(status="finished", deadline=0, queue=[], pending={}, candidates=[], votes={},
             survivors=survivors, winners=survivors.copy(), winner="shelter" if survivors else "none")
    if s["config"]["final_test"]:
        test = s["_test"]
        s["test"] = test
        s["success"] = any(s["players"][str(uid)]["profile"][test["category"]] in test["values"]
                           for uid in survivors)
        if not s["success"]:
            s.update(winner="none", winners=[])


def leave(s, uid, now):
    if s["status"] not in ACTIVE:
        raise ValueError("Игра уже завершена.")
    key = str(uid)
    player = s["players"].get(key)
    if not player or player["left"]:
        raise ValueError("Вы не участвуете в игре.")
    if s["status"] == "lobby":
        if uid == s["creator"]:
            s["creator_left"] = True
        del s["players"][key]
        if not s["players"]:
            cancel(s)
        return
    if not s["config"]["allow_leave"]:
        raise ValueError("Выход из игры отключён.")
    was_alive = player["alive"]
    player.update(alive=False, left=True)
    s["votes"].pop(key, None)
    s["pending"].pop(key, None)
    if not was_alive:
        return
    _emit(s, f"🚪 {player['name']} выходит из игры.")
    s["round_votes"] = max(0, s["round_votes"] - 1)
    if not _alive(s):
        _finish(s)
    elif uid in s["queue"]:
        current = s["queue"][0] == uid
        s["queue"].remove(uid)
        if current or not s["queue"]:
            _advance_reveal(s, now)
    elif s["status"] in ("vote", "defense"):
        if uid in s["candidates"]:
            s["candidates"].remove(uid)
        s["votes"] = {key: value for key, value in s["votes"].items() if value != uid}
        if not s["round_votes"]:
            _next_round(s, now)
        elif len(s["candidates"]) < 2:
            _open_vote(s, now)
        elif s["status"] == "vote" and not s["config"]["change_vote"] and not waiting_players(s):
            _resolve(s, now)


def expire(s, now):
    if s["status"] not in ACTIVE:
        raise ValueError("Игра уже завершена.")
    if now < s["deadline"]:
        raise ValueError("Время ещё не истекло.")
    if s["status"] == "lobby":
        if s["config"]["auto_start"] and len(s["players"]) >= s["config"]["min_players"]:
            _start(s, now)
        else:
            cancel(s)
    elif s["status"] == "reveal":
        _auto_reveal(s, now)
    elif s["status"] == "discussion":
        _open_vote(s, now)
    elif s["status"] == "defense":
        s["revote"] = True
        _phase(s, "vote", now)
    else:
        _resolve(s, now)
