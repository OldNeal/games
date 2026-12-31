from html import escape

from app.logic.word_config import CONFIGS

TITLES = {"crocodile": "🐊 Крокодил", "whoami": "🎭 Кто я?"}
PAGE_SIZE = 3


def _active(state):
    return [(uid, player) for uid, player in state["players"].items() if player["alive"]]


def page_count(state):
    return (len(_active(state)) - 2) // PAGE_SIZE + 1


def secret(state, uid, page):
    if state["game"] == "crocodile":
        if uid != state["explainer"]:
            raise ValueError("Слово видит только объясняющий.")
        return f"Объясните словами\n{state['word']}"
    if not state["players"].get(str(uid), {}).get("alive"):
        raise ValueError("Сначала присоединитесь к игре.")
    others = [p for key, p in _active(state) if key != str(uid)]
    if not 0 <= page < page_count(state):
        raise ValueError("Откройте актуальный список на табло.")
    start = page * PAGE_SIZE
    return "\n".join(
        f"{i}. {' '.join(p['name'].split())[:14]} — {p['character']}"
        for i, p in enumerate(others[start:start + PAGE_SIZE], start + 1)
    )


def _header(state):
    game = state["game"]
    rules = state["config"]
    title = CONFIGS[game].SETTINGS["title"].display(rules["title"])
    return f"<b>{TITLES[game]}</b> · {title} · до {rules['score_limit']} очк."


def lobby(state):
    active = _active(state)
    names = [escape(p["name"][:26]) for _, p in active[:45]]
    if len(active) > len(names):
        names.append(f"и ещё {len(active) - len(names)}")
    return (
        f"{_header(state)}\n\n"
        f"👥 Набор игроков · {len(active)}\n{', '.join(names) or 'Пока никто не вступил.'}\n\n"
        "Для старта нужны хотя бы два игрока. Нажмите «Присоединиться».\n"
        "Тайтл и правила можно выбрать в /settings. В игре есть спойлеры."
    )


def boards(state, events=()):
    lines = [_header(state), *events]
    if state["status"] == "playing":
        if state["game"] == "crocodile":
            name = escape(state["players"][str(state["explainer"])]["name"])
            lines += [f"\n💬 Объясняет <b>{name}</b> · кнопка «Моё слово»",
                      "Угадывать может весь чат. Пишите ответ отдельным сообщением."]
        else:
            lines += ["\nНажмите «Персонажи», чтобы увидеть роли остальных.",
                      "Задавайте вопросы без очереди. Отправьте имя своего персонажа отдельным сообщением."]
    elif state["status"] == "lobby":
        lines.append("\nИдёт набор игроков.")
    elif state["winner"] is not None:
        winner = state["players"][str(state["winner"])]
        lines.append(f"\n🏆 Победитель — <b>{escape(winner['name'])}</b>")
    else:
        lines.append("\nПартия завершена.")
    lines.append("\n<b>Счёт</b>")
    ranked = sorted(state["players"].values(), key=lambda p: -p["score"])
    for i, p in enumerate(ranked, 1):
        line = f"{i}. {escape(p['name'])} — {p['score']}" + ("" if p["alive"] else " · вышел")
        if len("\n".join(lines)) + len(line) > 3900:
            yield "\n".join(lines)
            lines = ["<b>Счёт · продолжение</b>"]
        lines.append(line)
    yield "\n".join(lines)
