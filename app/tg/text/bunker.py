from html import escape

from app.logic import bunker
from app.logic.bunker_config import SETTINGS, config
from app.logic.bunker_content import CATEGORIES


def lobby(state, timestamp):
    rules = config(state)
    count = len(state["players"])
    remaining = max(0, state["deadline"] - timestamp)
    names = "\n".join(f"{i}. {escape(p['name'])}" for i, p in enumerate(state["players"].values(), 1))
    seats = str(bunker.capacity(count, rules)) if count else f"{rules['capacity_percent']}% от числа игроков"
    timer_text = "⏸ Набор без таймера" if state.get("manual_lobby") else f"⏳ До конца набора — {remaining} сек."
    missing = rules["min_players"] - count
    if missing > 0:
        start = f"Для старта нужно ещё {missing}."
    elif (rules["early_start"] or state.get("manual_lobby")) and not state["creator_left"]:
        start = "Создатель может начать игру."
    else:
        start = "Старт по таймеру." if rules["auto_start"] else "Набор закроется по таймеру."
    return (
        f"🛡 <b>Бункер · Набор игроков</b>\n{timer_text}\n"
        f"👥 Игроки — {count} из {rules['max_players']} · Мест в бункере — {seats}\n"
        f"🔄 Раундов — {rules['rounds']} · {start}\n\n"
        "Мест хватит не всем. Раскрывайте характеристики и голосуйте, кого оставить в убежище.\n\n"
        f"{names or 'Пока никто не вступил.'}\n\n"
        "👇 Нажмите «Вступить» и запустите Амона в личке. Нужен аккаунт Нила."
    )


def card(state, uid):
    player = state["players"][str(uid)]
    status = state["status"]
    title = f"🛡 <b>Бункер</b> · {escape(state['title'])}"
    if status == "lobby":
        return title + "\n✅ Вы в игре. Карточку пришлю при старте.", []

    rules = config(state)
    lines = [f"{title} · Раунд {state['round']}/{rules['rounds']}"]
    if player.get("left"):
        lines.append("🚪 Вы покинули игру.")
    elif not player["alive"]:
        lines.append("🚪 Вас изгнали.")
    elif player.get("shield"):
        lines.append("🛡 Вы защищены от изгнания в этом раунде.")
    if player.get("double_vote") and player["alive"]:
        lines.append("⚖️ Ваш голос в ближайшем голосовании считается за два.")
    targets = []
    if status == "reveal" and player["alive"]:
        choice = state["pending"].get(str(uid))
        choices = bunker.reveal_choices(state, uid)
        targets = [index for index, key in enumerate(CATEGORIES, 1) if key in choices]
        if targets:
            lines.append("\n🗂 <b>Ваш ход</b> · Выберите характеристику кнопкой ниже.")
        elif choice:
            lines.append(f"\n✅ Вы выбрали «{CATEGORIES[choice]}». Амон откроет её вместе с остальными.")
        else:
            lines.append("\n⏳ Ждите раскрытия остальных игроков.")
    elif status == "discussion" and player["alive"]:
        targets = bunker.targets(state, uid)
        lines.append("\n💬 Обсудите в группе, чем вы можете помочь в убежище.")
        if targets:
            lines.append("Особое действие можно использовать один раз за партию.")
    elif status == "vote" and not player.get("left"):
        if str(uid) in state["votes"]:
            choice = state["votes"][str(uid)]
            name = escape(state["players"][str(choice)]["name"]) if choice else "воздержаться"
            lines.append(f"\n✅ Ваш голос — {name}.")
        if rules["secret_vote"]:
            if rules["change_vote"] or str(uid) not in state["votes"]:
                targets = bunker.targets(state, uid)
            if targets:
                targets.append(0)
                lines.append("\n🗳 Выберите, кого изгнать, или воздержитесь.")
        elif player["alive"] or rules["exiles_vote"]:
            lines.append("\n🗳 Голосование в группе.")
    elif status == "defense" and uid in state["candidates"]:
        lines.append("\n💬 Объясните в группе, почему вам стоит остаться.")
    if player["special"] and player["alive"]:
        special = SETTINGS[f"special_{player['special']}"]
        lines.append(f"\n🃏 <b>{special.name}</b> · {special.description}")
    lines.append("\n<b>Ваша карточка</b>")
    for key, value in player["profile"].items():
        icon = "👁" if key in player["revealed"] else "🔒"
        lines.append(f"{icon} {CATEGORIES[key]} — {escape(value)}")
    return "\n".join(lines), targets


def revealed_cards(state):
    header = f"👥 <b>Карточки игроков</b> · Раунд {state['round']}"
    page = header
    for player in state["players"].values():
        if not player["alive"]:
            continue
        shield = " 🛡" if player["shield"] else ""
        details = [f"{CATEGORIES[key]} — {escape(player['profile'][key])}" for key in player["revealed"]]
        content = "\n".join(details) or "🔒 Пока ничего не раскрыто"
        block = f"\n\n<b>{escape(player['name'])}</b>{shield}\n<blockquote expandable>{content}</blockquote>"
        if len((page + block).encode("utf-16-le")) > 8100:
            yield page
            page = header
        page += block
    yield page


def board(state, duration, closed=None):
    status = closed or state["status"]
    players = state["players"]
    rules = config(state)
    names = {
        int(uid): escape(player["name"][:20] + ("…" if len(player["name"]) > 20 else ""))
        for uid, player in players.items()
    }
    if closed:
        if status != "vote" or not state["results"]:
            return "Этап завершён."
        result = state["results"][-1]
        title = "Переголосование" if result["revote"] else "Голосование"
        lines = [f"🗳 <b>Раунд {result['round']} · {title} завершено</b>"]
        if result["victim"]:
            lines.append(f"🚪 Изгнан игрок — {names[result['victim']]}")
        else:
            lines.append("⚖️ Ничья. Кандидаты выступят в свою защиту.")
        lines.append("")
        counts = sorted(result["counts"].items(), key=lambda item: item[1], reverse=True)
        lines.extend(f"{names[int(uid)]} — {count}" for uid, count in counts)
        return "\n".join(lines)

    active = sum(player["alive"] for player in players.values())
    lines = [
        f"🛡 <b>Бункер · Раунд {state['round']}/{rules['rounds']}</b>",
        f"👥 В игре — {active} · Мест в убежище — {state['capacity']}",
        "",
    ]
    if status == "reveal":
        category = state["category"]
        detail = f"Раскройте «{CATEGORIES[category]}»" if category else "Выберите характеристику"
        lines.append(f"🗂 <b>Раскрытие</b> · {duration} сек.")
        lines.append(f"{detail} в личке с Амоном.")
        waiting = bunker.waiting_players(state)
        if rules["reveal_mode"] == "turn" and waiting:
            lines.append(f"Сейчас ходит {names[waiting[0]]}.")
        elif waiting:
            lines.append("Ждём — " + ", ".join(names[uid] for uid in waiting))
    elif status == "discussion":
        lines.append(f"💬 <b>Обсуждение</b> · {duration} сек.")
        lines.append("Обсудите, кто поможет группе выжить.")
        if state["round_votes"]:
            lines.append(f"Изгнаний в этом раунде — {state['round_votes']}.")
        else:
            lines.append("В этом раунде голосования не будет.")
    elif status == "defense":
        lines.append(f"⚖️ <b>Защита перед переголосованием</b> · {duration} сек.")
        lines.append("Объясните, почему вам стоит остаться.")
        lines.append("Кандидаты — " + ", ".join(names[i] for i in state["candidates"]))
    elif status == "vote":
        title = "Переголосование" if state["revote"] else "Голосование"
        lines.append(f"🗳 <b>{title}</b> · {duration} сек.")
        if rules["secret_vote"]:
            lines.append("Тайное голосование. Выберите, кого изгнать, в личке с Амоном.")
        else:
            lines.append("Выберите, кого изгнать, или воздержитесь.")
        if rules["change_vote"]:
            lines.append("До конца голосования выбор можно изменить.")
        if rules["exiles_vote"]:
            lines.append("У изгнанных один общий голос.")
        lines.append(f"Проголосовали — {len(state['votes'])}.")
        if not rules["secret_vote"]:
            for uid, target in state["votes"].items():
                choice = names[target] if target else "воздержался"
                weight = " ×2" if target and players[uid].get("double_vote") else ""
                lines.append(f"{names[int(uid)]} → {choice}{weight}")

    if rules["final_test"] and not (state["round"] == 1 and status == "reveal"):
        test = state["_test"]
        lines.extend(["", f"🏁 <b>Финальное испытание</b> · {escape(test['title'])}",
                      "Нужен хотя бы один из этих специалистов — " + ", ".join(escape(value) for value in test["values"])])

    if status in ("discussion", "defense"):
        roster = [names[int(uid)] + (" 🛡" if player["shield"] else "")
                  for uid, player in players.items() if player["alive"]]
        lines.extend(["", "<b>Игроки</b> · " + ", ".join(roster)])
    details = [f"🌋 {escape(state['disaster'])}", "🏠 <b>Убежище</b>"]
    details.extend(f"• {escape(detail)}" for detail in state["shelter"])
    context = "\n".join(details)
    if status == "reveal" and state["round"] == 1:
        lines.extend(["", context])
    else:
        lines.extend(["", f"<blockquote expandable>{context}</blockquote>"])
    return "\n".join(lines)


def results(state):
    lines = ["🏁 <b>Бункер · Итоги</b>"]
    if state["test"]:
        test = state["test"]
        suitable = ", ".join(escape(value) for value in test["values"])
        lines.extend(["", escape(test["title"]), f"Подходят — {suitable}",
                      "✅ Испытание пройдено." if state["success"] else "❌ Испытание провалено."])
    survivors = state["survivors"]
    if state["winner"] == "shelter":
        lines.append("\n🏆 <b>Победители</b>")
    else:
        lines.append("\nПартия завершилась без победителей.")
        if survivors:
            lines.append("\n🛡 <b>Попали в убежище</b>")
    for uid in survivors:
        lines.append(escape(state["players"][str(uid)]["name"]))
    return "\n".join(lines)
