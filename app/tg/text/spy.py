from collections import Counter
from html import escape

from app.logic import spy
from app.logic.spy_config import config


def lobby(state, timestamp):
    rules = config(state)
    players = state["players"]
    remaining = max(0, state["deadline"] - timestamp)
    timer = "⏸ Набор без таймера" if state.get("manual_lobby") else f"⏳ До конца набора — {remaining} сек."
    missing = rules["min_players"] - len(players)
    if missing > 0:
        start = f"Для старта нужно ещё {missing}."
    elif state["creator_left"]:
        start = "Включите таймер для старта." if state.get("manual_lobby") else "Старт по таймеру."
    else:
        start = "Создатель может начать игру."
    names = "\n".join(f"{i}. {escape(p['name'])}" for i, p in enumerate(players.values(), 1))
    guess = "Шпион может угадать локацию." if rules["allow_guess"] else "Шпион побеждает, если его не вычислят."
    return (
        f"🕵️ <b>Шпион · Набор игроков</b>\n{timer}\n"
        f"👥 Игроки — {len(players)} из {rules['max_players']} · {start}\n\n"
        f"📍 Локаций — {rules['location_count']} · Шпион один\n"
        f"💬 Обсуждение — {rules['discussion_seconds']} сек.\n"
        f"🗳 Голосование — {rules['vote_seconds']} сек.\n"
        f"{guess}\n\n"
        f"{names or 'Пока никто не вступил.'}\n\n"
        "👇 Нажмите «Вступить» и запустите Амона в личке. Нужен аккаунт Нила."
    )


def card(state, uid):
    title = f"🕵️ <b>Шпион</b> · {escape(state['title'])}"
    if state["status"] == "lobby":
        return title + "\n✅ Вы в игре. Карточку пришлю при старте.", []
    player = state["players"][str(uid)]
    if player.get("left"):
        return title + "\n🚪 Вы покинули игру.", []

    lines = [title]
    if uid == state["spy"]:
        lines.append("<b>Вы — шпион.</b> Узнайте локацию из ответов других игроков.")
        if spy.can_guess(state, uid):
            lines.append("🔒 Выберите место кнопкой ниже. У вас одна попытка. Игра сразу завершится.")
    else:
        lines.append(f"<b>Вы — мирный игрок.</b>\n📍 Локация — <b>{escape(state['location'])}</b>")
        lines.append("Найдите шпиона, не выдавая ему место.")
    if state["status"] == "discussion":
        lines.append("\n💬 Задавайте вопросы в группе.")
    elif state["status"] == "vote":
        lines.append("\n🗳 Голосуйте в группе.")
        choice = state["votes"].get(str(uid))
        if choice is not None:
            lines.append(f"Ваш голос — {escape(state['players'][str(choice)]['name'])}.")
    locations = ", ".join(escape(location) for location in state["locations"])
    lines.append(f"\n<b>Возможные локации</b>\n{locations}")
    return "\n".join(lines), []


def board(state, duration, closed=None):
    players = state["players"]
    names = {int(uid): escape(player["name"]) for uid, player in players.items() if player["alive"]}
    if closed:
        return "🗳 <b>Шпион · Голосование завершено</b>" if closed == "vote" else "💬 Обсуждение завершено."
    if state["status"] == "discussion":
        return (
            f"💬 <b>Шпион · Обсуждение</b> · {duration} сек.\n\n"
            "Откройте личную карточку. Задавайте друг другу вопросы о месте, "
            "где вы оказались. Кто отвечает уклончиво?\n\n"
            f"👥 <b>Игроки</b>\n{', '.join(names.values())}"
        )

    lines = [
        f"🗳 <b>Шпион · Голосование</b> · {duration} сек.",
        "Выберите подозреваемого. За себя голосовать нельзя. "
        "До конца голосования выбор можно изменить.",
        f"\nПроголосовали — {len(state['votes'])} из {len(names)}.",
    ]
    for uid, target in state["votes"].items():
        lines.append(f"{names[int(uid)]} → {names[target]}")
    return "\n".join(lines)


def results(state):
    players = state["players"]
    spy_player = players[str(state["spy"])]
    heading = {
        "spy": "🏆 Шпион победил!",
        "town": "🏆 Мирные победили!",
        None: "Партия завершилась без победителей.",
    }[state["winner"]]
    lines = [
        "🏁 <b>Шпион · Итоги</b>",
        f"<b>{heading}</b>",
        f"\n🕵️ Шпион — <b>{escape(spy_player['name'])}</b>",
        f"📍 Локация — <b>{escape(state['location'])}</b>",
    ]
    if state["guess"] is not None:
        answer = "Верно!" if state["guess"] == state["location"] else "Ошибка."
        lines.append(f"🔎 Ответ шпиона — {escape(state['guess'])}. {answer}")
    elif spy_player.get("left"):
        lines.append("Шпион покинул игру.")
    elif state["suspect"] is not None:
        suspect = players[str(state["suspect"])]
        lines.append(f"🗳 Больше всего голосов получил игрок {escape(suspect['name'])}.")
    elif state["winner"] == "spy":
        if sum(p["alive"] for p in players.values()) == 1:
            lines.append("В игре остался только шпион.")
        elif state["votes"]:
            lines.append("⚖️ Ничья. Шпион ускользнул.")
        else:
            lines.append("Никто не проголосовал.")
    if state["votes"]:
        counts = Counter(state["votes"].values())
        lines.append("\n<b>Голоса</b>")
        lines.extend(f"{escape(players[str(uid)]['name'])} — {count}" for uid, count in counts.most_common())
    return "\n".join(lines)
