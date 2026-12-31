"""State transitions for a single Mafia game. The caller serializes mutations."""

import random
from collections import Counter

from app.logic.configuration import DEFAULTS, config, updated
from app.role_metadata import ROLE_METADATA, ROLES

MAFIA_ROLES = frozenset(tag for tag, role in ROLES.items() if role.faction == "mafia")
ACTIVE = ("lobby", "night", "discussion", "day", "confirm", "farewell")


def new(creator: int, now: int) -> dict:
    return {
        "config": DEFAULTS.copy(),
        "creator": creator,
        "creator_left": False,
        "status": "lobby",
        "players": {},
        "phase": 0,
        "phase_started": now,
        "night_number": 0,
        "deadline": now + DEFAULTS["lobby_seconds"],
        "winner": None,
        "votes": {},
        "last_votes": {},
        "events": [],
        "history": {},
    }


def _emit(s, text, to=None):
    s["events"].append({"text": text, "to": to})


def _record(s, text):
    number = str(s.get("night_number", 1))
    s.setdefault("history", {}).setdefault(number, []).append(text)


def join(s, uid, name):
    if s["status"] != "lobby":
        raise ValueError("Регистрация закрыта.")
    if str(uid) in s["players"]:
        raise ValueError("Вы уже участвуете.")
    if len(s["players"]) >= config(s)["max_players"]:
        raise ValueError("Все места заняты.")
    if uid == s["creator"]:
        s["creator_left"] = False
    s["players"][str(uid)] = {
        "name": name,
        "role": None,
        "alive": True,
        "missed": 0,
        "missed_days": 0,
        "last_healed": None,
    }


def cancel(s):
    if s["status"] not in ACTIVE:
        raise ValueError("Игра уже завершена.")
    s.update(status="cancelled", deadline=0, votes={})
    s.pop("farewell", None)
    s.pop("farewell_queue", None)
    s.pop("revenge", None)
    s.pop("resume", None)
    s.pop("nominee", None)
    _emit(s, "🛑 Партия отменена.")


def _advance(s, now):
    status, duration = {
        "lobby": ("night", config(s)["night_seconds"]),
        "night": ("discussion", config(s)["discussion_seconds"]),
        "discussion": ("day", config(s)["day_seconds"]),
        "day": ("night", config(s)["night_seconds"]),
        "confirm": ("night", config(s)["night_seconds"]),
    }[s["status"]]
    if status == "night":
        s.pop("day_blocked", None)
        s["night_number"] = s.get("night_number", (s["phase"] + 1) // 3) + 1
    s.update(
        status=status,
        phase=s["phase"] + 1,
        phase_started=now,
        deadline=now + duration,
        votes={},
    )


def start(s, now):
    if s["status"] != "lobby":
        raise ValueError("Регистрация закрыта.")
    if now >= s["deadline"]:
        raise ValueError("Время регистрации истекло.")
    if (not config(s)["early_start"] and not s.get("manual_lobby")) or s["creator_left"]:
        raise ValueError("Досрочный старт недоступен.")
    _start(s, now)


def roles_for(count, rules=DEFAULTS):
    roles = ["mafia"] * max(1, count * rules["mafia_percent"] // 100)
    for tag in ROLE_METADATA.deal_order:
        threshold = rules[ROLES[tag].threshold_setting]
        if not threshold or count < threshold:
            continue
        if tag == "don":
            if len(roles) >= 2:
                roles[0] = tag
        else:
            roles.append(tag)
    if len(roles) > count:
        raise ValueError(f"Для {count} игроков слишком много ролей. Отключите роль или увеличьте порог её появления.")
    roles.extend(["civilian"] * (count - len(roles)))
    return roles


def configure(s, changes, now):
    if s["status"] != "lobby" or now >= s["deadline"]:
        raise ValueError("Настройки доступны только во время набора.")
    rules = updated(config(s), changes)
    if len(s["players"]) > rules["max_players"]:
        raise ValueError("В партии уже больше игроков, чем новый максимум.")
    for count in range(rules["min_players"], rules["max_players"] + 1):
        roles_for(count, rules)
    if rules["lobby_seconds"] != config(s)["lobby_seconds"]:
        s["deadline"] = max(now, s["phase_started"] + rules["lobby_seconds"])
    s["config"] = rules
    s["config_revision"] = s.get("config_revision", 0) + 1


def _start(s, now):
    count = len(s["players"])
    if count < config(s)["min_players"]:
        raise ValueError(f"Для старта нужно минимум {config(s)['min_players']} игроков.")
    roles = roles_for(count, config(s))
    random.shuffle(roles)
    for player, role in zip(s["players"].values(), roles):
        player["role"] = role
    _advance(s, now)


def mute_reason(s, uid):
    status = s["status"]
    player = s["players"].get(str(uid))
    if not player or status not in ("night", "discussion", "day", "confirm"):
        return None
    rules = config(s)
    if not player["alive"]:
        return "dead" if rules.get("mute_dead") else None
    if s.get("day_blocked") == uid and rules.get("mute_blocked"):
        return "blocked"
    return status if rules.get(f"mute_{status}") else None


def allies(s, uid) -> list[int]:
    if not config(s)["know_allies"] or s["players"].get(str(uid), {}).get("role") not in MAFIA_ROLES:
        return []
    return [
        int(key) for key, player in s["players"].items()
        if player["role"] in MAFIA_ROLES and int(key) != uid
    ]


def chat_recipients(s, uid, now):
    if not config(s)["know_allies"]:
        return []
    sender = s["players"].get(str(uid))
    if (s["status"] != "night" or now >= s["deadline"] or not sender
            or not sender["alive"] or sender["role"] not in MAFIA_ROLES):
        return []
    return [
        int(key) for key, player in s["players"].items()
        if int(key) != uid and player["alive"] and player["role"] in MAFIA_ROLES
    ]


def waiting_players(s):
    return [
        int(key) for key, player in s["players"].items()
        if player["alive"] and key not in s["votes"] and int(key) != s.get("nominee")
        and int(key) != s.get("day_blocked")
    ]


def targets(s, uid) -> list[int]:
    actor = s["players"].get(str(uid))
    if not actor or not actor["alive"]:
        return []
    role = actor["role"]
    day = s["status"] == "day"
    if day and uid == s.get("day_blocked"):
        return []
    if not day and (s["status"] != "night" or not ROLES[role].night):
        return []
    rules = config(s)
    result = []
    for key, player in s["players"].items():
        if not player["alive"]:
            continue
        target = int(key)
        if day:
            if target == uid and (not rules["allow_day_self"] or role == "clown"):
                continue
        elif role == "doctor":
            if target == uid and (not rules["allow_doctor_self"] or actor.get("self_healed")):
                continue
            if target == actor["last_healed"] and not rules["allow_repeat_heal"]:
                continue
        elif target == uid or (role in MAFIA_ROLES and not rules["allow_mafia_allies"] and player["role"] in MAFIA_ROLES):
            continue
        elif role == "lover" and target == actor.get("last_blocked") and not rules.get("allow_repeat_block"):
            continue
        result.append(target)
    return result


def _eliminate(s, key, reason):
    player = s["players"][key]
    player["alive"] = False
    text = f"💀 {player['name']} {reason}."
    if config(s)["reveal_roles"]:
        text += f" Роль — {ROLES[player['role']].name.lower()}."
    _emit(s, text)
    _record(s, text)
    if config(s)["farewell_seconds"] and reason in ("погибает ночью", "выбывает по итогам голосования", "погибает от взрыва Камикадзе"):
        s["events"][-1]["last_words"] = int(key)


def _finish(s):
    alive = [p for p in s["players"].values() if p["alive"]]
    mafia = sum(p["role"] in MAFIA_ROLES for p in alive)
    maniac = any(p["role"] == "maniac" for p in alive)
    if not alive:
        winner = "none"
    elif maniac:
        if len(alive) > 1:
            return False
        winner = "maniac"
    elif not mafia:
        winner = "town"
    elif mafia * 2 > len(alive) or (config(s)["mafia_wins_at_parity"] and mafia * 2 == len(alive)):
        winner = "mafia"
    else:
        return False
    s.update(status="finished", deadline=0, winner=winner, votes={})
    _record(s, {"town": "🏆 Мирные победили!", "mafia": "🏆 Мафия победила!",
                "maniac": "🏆 Маньяк победил!", "none": "🤝 Без победителей"}[winner])
    return True


def leave(s, uid, now):
    if s["status"] != "lobby" and not config(s)["allow_leave"]:
        raise ValueError("Выход из игры отключён.")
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
    if s["status"] not in ACTIVE:
        raise ValueError("Игра уже завершена.")
    _eliminate(s, key, "покидает игру")
    s["votes"].pop(key, None)
    if s["status"] == "day":
        for voter, target in list(s["votes"].items()):
            if target == uid:
                del s["votes"][voter]
    if s["status"] == "confirm" and s["nominee"] == uid:
        s["last_confirmation"] = s["votes"].copy()
        s.pop("nominee")
        s["votes"].clear()
        if not _finish(s):
            _advance(s, now)
    elif not _finish(s) and s["status"] != "discussion":
        _resolve_if_ready(s, now)


def act(s, uid, target, now):
    if s["status"] == "discussion":
        raise ValueError("Сейчас идёт обсуждение. Дождитесь голосования.")
    if now >= s["deadline"]:
        raise ValueError("Время выбора истекло.")
    if s["status"] == "night" and str(uid) in s["votes"]:
        raise ValueError("Вы уже сделали ход. Изменить или отменить его нельзя.")
    if s["status"] == "day" and uid == s.get("day_blocked"):
        raise ValueError("Любовница заблокировала ваш голос до конца дня.")
    choices = targets(s, uid)
    abstain = target == 0 and s["status"] == "day" and bool(choices)
    if target not in choices and not abstain:
        raise ValueError("Этот выбор недоступен.")
    previous = s["votes"].get(str(uid))
    if previous == target:
        return
    s["votes"][str(uid)] = target
    if s["status"] == "night":
        role = s["players"][str(uid)]["role"]
        _emit(s, ROLES[role].night.notice)
    else:
        name = s["players"][str(uid)]["name"]
        if abstain:
            notice = f"🤚 {name} воздержался."
        else:
            chosen = s["players"][str(target)]["name"]
            action = "изменил голос" if previous is not None else "проголосовал"
            notice = f"🗳 {name} {action} за {chosen}."
        _emit(s, notice)
        _record(s, notice)
    _resolve_if_ready(s, now)


def _resolve_if_ready(s, now):
    if s["status"] == "confirm":
        if config(s)["early_resolution"] and not waiting_players(s):
            _confirm_result(s, now)
        return
    if config(s)["early_resolution"] and not any(targets(s, uid) for uid in waiting_players(s)):
        _resolve(s, now)


def expire(s, now):
    if s["status"] not in ACTIVE:
        raise ValueError("Игра уже завершена.")
    if now < s["deadline"]:
        raise ValueError("Время ещё не истекло.")
    if s["status"] == "lobby":
        if config(s)["auto_start"] and len(s["players"]) >= config(s)["min_players"]:
            _start(s, now)
        else:
            cancel(s)
    elif s["status"] == "farewell":
        resume_legacy(s, now)
    elif s["status"] == "confirm":
        _confirm_result(s, now)
    elif s["status"] == "discussion":
        _advance(s, now)
    else:
        _resolve(s, now)


def resume_legacy(s, now):
    s.pop("revenge", None)
    s.pop("farewell_queue", None)
    s.pop("farewell")
    s["status"] = s.pop("resume")
    if not _finish(s):
        _advance(s, now)


def _plurality(s, votes):
    counts = Counter(votes)
    if not counts:
        return None
    highest = max(counts.values())
    leaders = [target for target, count in counts.items() if count == highest]
    if len(leaders) == 1:
        return leaders[0]
    return random.choice(leaders) if config(s)["random_tiebreak"] else None


def _check(s, suspect):
    role = suspect["role"]
    if role == "don":
        if suspect.get("checked"):
            return ROLES[role].name.lower()
        suspect["checked"] = True
        return ROLES["civilian"].name.lower()
    if config(s)["cop_exact_role"]:
        return ROLES[role].name.lower()
    return "мафия" if role in MAFIA_ROLES else "мирный"


def _night(s):
    attacks = []
    don_target = None
    maniac_target = None
    healed = None
    visits = {}
    observations = []
    _record(s, "🌙 Ночь")
    blocked = next((s["votes"].get(key) for key, player in s["players"].items()
                    if player["alive"] and player["role"] == "lover"), None)
    if blocked is not None and not s["players"][str(blocked)]["alive"]:
        blocked = None
    for key, player in s["players"].items():
        if not player["alive"]:
            continue
        target = s["votes"].get(key)
        if target and not s["players"][str(target)]["alive"]:
            target = None
        role = player["role"]
        if int(key) == blocked and ROLES[role].night:
            target = None
        if target:
            visits.setdefault(target, []).append(key)
            name = s["players"][str(target)]["name"]
            _record(s, f"{ROLES[role].name} · {player['name']} → {name}")
        if role == "lover":
            player["last_blocked"] = target
        elif role == "doctor":
            player["last_healed"] = target
            if target == int(key):
                player["self_healed"] = True
            healed = target
        elif target and role == "don":
            don_target = target
        elif target and role in MAFIA_ROLES:
            attacks.append(target)
        elif target and role == "maniac":
            maniac_target = target
        elif target and role == "bum":
            observations.append((key, target))
        elif target and role == "cop":
            suspect = s["players"][str(target)]
            affiliation = _check(s, suspect)
            _emit(s, f"🔎 Проверка · {suspect['name']} — {affiliation}.", int(key))
            _record(s, f"🔎 Результат проверки — {affiliation}.")
    for key, target in observations:
        name = s["players"][str(target)]["name"]
        visitors = [s["players"][visitor]["name"] for visitor in visits[target] if visitor != key]
        result = ", ".join(visitors) or "никто"
        _emit(s, f"👁 Посетители · {name} — {result}.", int(key))
        _record(s, f"👁 Посетители {name} — {result}.")
    victims = []
    mafia_target = don_target if don_target is not None else _plurality(s, attacks)
    attack_targets = (mafia_target, maniac_target)
    if healed is not None and healed in attack_targets:
        _emit(s, ROLES["doctor"].night.saved_notice, healed)
        _record(s, f"🩺 Доктор спас игрока {s['players'][str(healed)]['name']}.")
    for target in attack_targets:
        if target is None or target == healed:
            continue
        if target not in victims:
            victims.append(target)
            _eliminate(s, str(target), "погибает ночью")
    if blocked is not None and s["players"][str(blocked)]["alive"]:
        s["day_blocked"] = blocked
        _emit(s, ROLES["lover"].night.blocked_notice, blocked)
        name = s["players"][str(blocked)]["name"]
        _record(s, f"💋 Любовница заблокировала ночной ход и дневной голос игрока {name}.")
    if not victims:
        _emit(s, "🌅 Ночью никто не погиб.")
        _record(s, "🌅 Ночью никто не погиб.")


def confirm(s, uid, choice, now):
    if s["status"] != "confirm" or now >= s["deadline"]:
        raise ValueError("Голосование завершено.")
    if uid == s.get("day_blocked"):
        raise ValueError("Любовница заблокировала ваш голос до конца дня.")
    if not s["players"].get(str(uid), {}).get("alive") or uid == s["nominee"] or choice not in (0, 1):
        raise ValueError("Вы не можете голосовать за это решение.")
    if s["votes"].get(str(uid)) == choice:
        return
    s["votes"][str(uid)] = choice
    name = s["players"][str(uid)]["name"]
    notice = f"👍 {name} — исключить." if choice else f"👎 {name} — оставить."
    _emit(s, notice)
    _record(s, notice)
    _resolve_if_ready(s, now)


def _confirm_result(s, now):
    victim = s.pop("nominee")
    s["last_nominee"] = victim
    yes = sum(s["votes"].values())
    no = len(s["votes"]) - yes
    _emit(s, f"⚖️ Итоги голосования · 👍 {yes} · 👎 {no}")
    _record(s, s["events"][-1]["text"])
    s["last_confirmation"] = s["votes"].copy()
    if yes > no:
        _eliminate(s, str(victim), "выбывает по итогам голосования")
        player = s["players"][str(victim)]
        if player["role"] == "kamikaze":
            target = s["last_votes"].get(str(victim))
            if target and s["players"][str(target)]["alive"]:
                _eliminate(s, str(target), "погибает от взрыва Камикадзе")
        if player["role"] == "clown":
            player["won"] = True
            _emit(s, f"🤡 {player['name']} добился своего и победил! Партия продолжается.")
    else:
        _emit(s, f"🛡 {s['players'][str(victim)]['name']} остаётся в игре.")
        _record(s, s["events"][-1]["text"])
    if not _finish(s):
        _advance(s, now)


def _resolve(s, now):
    s["last_votes"] = s["votes"].copy()
    night = s["status"] == "night"
    counter = "missed" if night else "missed_days"
    limit = config(s)["max_missed_nights"] if night else config(s)["max_missed_days"]
    absent = []
    for key, player in s["players"].items():
        if key in s["votes"] or not targets(s, int(key)):
            player[counter] = 0
        else:
            player[counter] += 1
            if limit and player[counter] >= limit:
                absent.append(key)
    victim = None
    if night:
        _night(s)
    else:
        victim = _plurality(s, (target for target in s["votes"].values() if target != 0))
        if victim is None:
            _emit(s, "⚖️ По итогам голосования никто не выбывает.")
            _record(s, s["events"][-1]["text"])
    for key in absent:
        if s["players"][key]["alive"]:
            _eliminate(s, key, "выбывает за пропуск ходов")
    if _finish(s):
        return
    if victim is not None and s["players"][str(victim)]["alive"]:
        _record(s, f"⚖️ Исключить {s['players'][str(victim)]['name']}?")
        s.update(status="confirm", nominee=victim, phase=s["phase"] + 1,
                 phase_started=now, deadline=now + config(s)["confirm_seconds"], votes={})
    else:
        _advance(s, now)
