from html import escape

from app.logic import bunker
from app.logic.bunker_config import config
from app.logic.bunker_content import CATEGORIES, SPECIALS


def lobby(state, timestamp):
    rules = config(state)
    count = len(state["players"])
    remaining = max(0, state["deadline"] - timestamp)
    names = "\n".join(f"{i}. {escape(p['name'])}" for i, p in enumerate(state["players"].values(), 1))
    seats = f" ({bunker.capacity(count, rules)})" if count else ""
    start = " Создатель может начать игру." if rules["early_start"] or state.get("manual_lobby") else ""
    timer_text = ("⏸ Набор открыт без таймера. Начните игру кнопкой.\n"
                  if state.get("manual_lobby") else f"⏳ До конца набора — {remaining} сек.\n")
    return (
        "🛡 <b>Бункер · Набор игроков</b>\n\n"
        f"👥 <b>Игроки · {count} из {rules['max_players']}</b>\n{names or 'Пока никто не вступил.'}\n\n"
        "🌍 После катастрофы вы нашли убежище, но мест хватит не всем. Раскрывайте характеристики персонажей, обсуждайте их пользу и голосуйте, чтобы решить, кто попадёт в бункер.\n"
        f"🔄 Раундов — {rules['rounds']} · 🛏 Мест в бункере — {rules['capacity_percent']}% от числа игроков "
        f"с округлением вверх{seats}.\n\n"
        f"{timer_text}"
        f"Для старта нужно хотя бы {rules['min_players']} игроков.{start}\n\n"
        "👇 Нажмите «Вступить» и запустите Амона в личке. Понадобится аккаунт Нила."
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
    lines.append("")
    for key, value in player["profile"].items():
        icon = "👁" if key in player["revealed"] else "🔒"
        lines.append(f"{icon} <b>{CATEGORIES[key]}</b> — {escape(value)}")
    if player["special"]:
        lines.append(f"\n🃏 {SPECIALS[player['special']]}")
    targets = []
    if status == "reveal" and player["alive"]:
        choice = state["pending"].get(str(uid))
        choices = bunker.reveal_choices(state, uid)
        targets = [index for index, key in enumerate(CATEGORIES, 1) if key in choices]
        if targets:
            lines.append("\n🗂 Выберите, что раскрыть в группе.")
        elif choice:
            lines.append(f"\n✅ Вы выбрали «{CATEGORIES[choice]}».")
        else:
            lines.append("\n⏳ Ждите раскрытия остальных игроков.")
    elif status == "discussion" and player["alive"]:
        targets = bunker.targets(state, uid)
        lines.append("\n💬 Обсудите в группе, чем вы можете помочь в убежище.")
        if targets:
            lines.append("При желании используйте особое действие.")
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
    return "\n".join(lines), targets


def board(state, duration, closed=None):
    status = closed or state["status"]
    players = state["players"]
    rules = config(state)
    names = {
        int(uid): escape(player["name"][:20] + ("…" if len(player["name"]) > 20 else ""))
        for uid, player in players.items()
    }
    active = sum(player["alive"] for player in players.values())
    lines = [
        f"🛡 <b>Бункер · Раунд {state['round']}/{rules['rounds']}</b> · Игроков — {active} · Мест — {state['capacity']}",
        f"🌋 {escape(state['disaster'])}",
        "🏠 " + " · ".join(escape(detail) for detail in state["shelter"]),
        "",
    ]
    if rules["final_test"] and not (state["round"] == 1 and status == "reveal"):
        test = state["_test"]
        lines.append(f"🏁 <b>Испытание</b> · {escape(test['title'])}")
        lines.append("Подходят — " + ", ".join(escape(value) for value in test["values"]))
        lines.append("")
    if closed:
        if status == "vote" and state["results"]:
            result = state["results"][-1]
            lines = [f"🗳 <b>Бункер · Раунд {result['round']} · Голосование завершено</b>"]
            lines.extend(f"{names[int(uid)]} — {count}" for uid, count in result["counts"].items())
            if result["victim"]:
                lines.append(f"🚪 Изгнание — {names[result['victim']]}")
            else:
                lines.append("⚖️ Ничья. Кандидаты могут выступить в свою защиту.")
        else:
            lines.append("Этап завершён.")
        return "\n".join(lines)
    if status == "reveal":
        category = state["category"]
        detail = f"Раскройте «{CATEGORIES[category]}»" if category else "Выберите характеристику"
        lines.append(f"🗂 <b>Раскрытие</b> · {duration} сек.\n{detail} в личке с Амоном.")
        waiting = bunker.waiting_players(state)
        if rules["reveal_mode"] == "turn" and state["queue"]:
            lines.append(f"Сейчас ходит {names[state['queue'][0]]}.")
        elif waiting:
            lines.append("Ждём — " + ", ".join(names[uid] for uid in waiting))
    elif status == "discussion":
        lines.append(f"💬 <b>Обсуждение</b> · {duration} сек.")
        if state["round_votes"]:
            lines.append(f"Изгнаний в этом раунде — {state['round_votes']}. Кого оставить в убежище?")
        else:
            lines.append("Обсудите, как ваши навыки помогут пережить катастрофу.")
    elif status == "defense":
        lines.append(f"⚖️ <b>Защита перед переголосованием</b> · {duration} сек.")
        lines.append("Объясните, почему вам стоит остаться — " + ", ".join(names[i] for i in state["candidates"]))
    elif status == "vote":
        title = "Переголосование" if state["revote"] else "Голосование"
        lines.append(f"🗳 <b>{title}</b> · {duration} сек.")
        if rules["secret_vote"]:
            lines.append("Выберите, кого изгнать, в личке с Амоном.")
            lines.append(f"Проголосовали — {len(state['votes'])}.")
        else:
            lines.append("Выберите, кого изгнать, или воздержитесь.")
            short_names = {
                uid: escape(player["name"][:40] + ("…" if len(player["name"]) > 40 else ""))
                for uid, player in players.items()
            }
            for uid, target in state["votes"].items():
                choice = short_names[str(target)] if target else "воздержался"
                lines.append(f"{short_names[uid]} → {choice}")
        if rules["change_vote"]:
            lines.append("До конца голосования выбор можно изменить.")
        if rules["exiles_vote"]:
            lines.append("У изгнанных один общий голос.")
        return "\n".join(lines)

    lines.append("")
    profiles = []
    for uid, player in players.items():
        if not player["alive"]:
            continue
        shield = " 🛡" if player.get("shield") else ""
        details = [f"• {escape(CATEGORIES[key])} — {escape(player['profile'][key])}"
                   for key in player["revealed"]]
        profiles.append((f"<b>{names[int(uid)]}</b>{shield}", details))

    # При длинных именах оставляем на табло последние раскрытия, а все ходы есть в хронике.
    max_traits = max((len(details) for _, details in profiles), default=0)
    for limit in range(max_traits, -1, -1):
        rows = []
        for name, details in profiles:
            visible = details[-limit:] if limit else []
            if len(visible) < len(details):
                visible.insert(0, "…")
            content = "\n".join(visible) or "🔒 Карточка закрыта"
            rows.append(f"{name}\n<blockquote expandable>{content}</blockquote>")
        text = "\n".join(lines) + "\n\n".join(rows)
        if len(text.encode("utf-16-le")) <= 8192:
            return text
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
