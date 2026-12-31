import json
from collections import Counter
from html import escape

from app.logic import mafia
from app.logic.configuration import DEFAULTS, config
from app.logic.games import CONFIGS
from app.role_metadata import ROLE_METADATA, ROLES
from app.tg.text import bunker, spy, word_games


class GamesText:
    menu = (
        "👋 <b>Привет! Я Амон, ведущий игр Старого Нила.</b>\n\n"
        "🎭 <b>Мафия</b>\n"
        "Ночью мафия нападает, доктор спасает, а комиссар ищет преступников. "
        "Днём все игроки обсуждают подозрения и голосуют.\n\n"
        "🛡 <b>Бункер</b>\n"
        "После катастрофы вы вместе ищете убежище. Мест хватит не всем. "
        "Раскрывайте характеристики персонажей и решайте, кто попадёт в бункер.\n\n"
        "🕵️ <b>Шпион</b>\n"
        "Все, кроме шпиона, знают, где находятся. Задавайте друг другу вопросы и вычислите его, "
        "пока он не догадался, что это за место.\n\n"
        "🐊 /crocodile — объясняйте слова и угадывайте их в чате.\n"
        "🎭 /whoami — узнайте своего персонажа, задавая вопросы другим игрокам.\n"
        "🏆 /score — посмотреть счёт в этих играх.\n\n"
        "📣 /mafia, /bunker или /spy — собрать игроков в группе\n"
        "⚙️ /settings — настроить партию во время набора\n"
        "🎭 /roles — узнать способности ролей\n"
        "🎴 /mygames — открыть карточку и сделать ход в личке\n"
        "🚪 /leave — выбрать партию, из которой хотите выйти"
    )

    wiki = {
        "wiki": "📚 <b>Справка по играм</b>\n\nВыберите игру, чтобы узнать правила и управление.",
        "wiki_crocodile": (
            "🐊 <b>Крокодил</b> · /crocodile\n\n"
            "Нажмите «Присоединиться». Когда соберутся хотя бы двое, можно начинать. "
            "Первого объясняющего Амон выберет случайно. Нажмите «Моё слово», если объясняете вы. "
            "Объясняйте словами, избегая самого ответа и однокоренных слов.\n\n"
            "Любой участник чата может отправить догадку отдельным сообщением. "
            "Угадавший получает очко и объясняет следующее слово.\n\n"
            "До старта выберите тайтл, лимит очков и пропуски в /settings. "
            "Во время игры доступны /score, /leave и /endgame."
        ),
        "wiki_whoami": (
            "🎭 <b>Кто я?</b> · /whoami\n\n"
            "Нажмите «Присоединиться». От двух игроков можно начинать. "
            "Кнопка «Персонажи» показывает только чужие имена. "
            "Задавайте вопросы в чате без очереди. Для догадки отправьте имя отдельным сообщением. "
            "За правильный ответ Амон даст очко и нового персонажа.\n\n"
            "Можно присоединиться в любой момент. Правила выбирают в /settings до старта. "
            "Счёт — /score, выход — /leave, завершение — /endgame."
        ),
        "wiki_mafia": (
            "🎭 <b>Мафия</b>\n\n"
            "Мирные ищут мафию, а мафия старается остаться в большинстве. "
            "У некоторых персонажей есть собственные условия победы.\n\n"
            "<b>Начало.</b> Отправьте /mafia в группе. Участники вступают по ссылке "
            "и открывают личку Амона. Карточка с ролью приходит после старта.\n\n"
            "<b>Ночь.</b> Игроки с активными ролями выбирают цель в личке. "
            "Ночной выбор фиксируется сразу. Живые мафиози могут общаться через Амона.\n\n"
            "<b>День.</b> Обсудите события и проголосуйте в группе. "
            "Выбор можно изменить до конца голосования. Если найден кандидат, "
            "игроки отдельно решают, исключить его или оставить.\n\n"
            "/mygames открывает карточку в личке. /roles показывает способности ролей. "
            "/settings во время набора меняет правила."
        ),
        "wiki_spy": (
            "🕵️ <b>Шпион</b>\n\n"
            "<b>Начало.</b> Отправьте /spy в группе и вступите по ссылке. "
            "Амон пришлёт каждому личную карточку со списком возможных локаций. "
            "Все, кроме шпиона, узнают, где проходит игра.\n\n"
            "<b>Обсуждение.</b> Задавайте вопросы в группе. Отвечайте так, чтобы показать, "
            "что вы знаете место, и не выдать его шпиону. Шпиону нужно убедить остальных, "
            "что он тоже знает локацию.\n\n"
            "<b>Голосование.</b> Выберите подозреваемого в группе. Голос можно изменить, "
            "пока не проголосовали все или не истекло время. Мирные побеждают, если шпион "
            "набрал больше голосов, чем каждый из остальных. При ничьей или ошибке побеждает шпион.\n\n"
            "<b>Угадать локацию.</b> Если попытка включена, шпион может выбрать место в личке "
            "во время обсуждения или голосования. Выбор сразу завершает игру. "
            "Верный ответ приносит победу шпиону, ошибка — мирным.\n\n"
            "/mygames открывает карточку в личке. /settings настраивает партию во время набора."
        ),
        "wiki_bunker": (
            "🛡 <b>Бункер</b>\n\n"
            "После катастрофы вы с другими игроками оказываетесь перед бункером. Мест внутри меньше, чем участников. Обсуждайте, кто поможет группе выжить, и вместе решайте, кто попадёт внутрь.\n\n"
            "<b>Начало.</b> Отправьте /bunker в группе и вступите по ссылке. "
            "После старта Амон пришлёт личную карточку с характеристиками.\n\n"
            "<b>Раунды.</b> Сначала раскрывается профессия, затем другие характеристики. "
            "Кнопка «Карточки игроков» показывает в теме партии всё, что уже раскрыто. Обсуждайте пользу персонажей "
            "и используйте особые действия, если они включены.\n\n"
            "<b>Голосование.</b> Игроки выбирают, кого изгнать. При ничьей кандидаты "
            "получают время на защиту, затем проводится переголосование. "
            "При повторной ничьей выбор определяется случайно.\n\n"
            "После раундов оставшиеся занимают места в убежище. Если включено финальное испытание, "
            "победа также зависит от состава группы. /mygames открывает карточку в личке. "
            "/settings настраивает партию во время набора."
        ),
    }

    roles = "🎭 <b>Роли в Мафии</b>\n\nНажмите на роль, чтобы узнать её способности."

    @staticmethod
    def settings(state, group, screen="show", key=""):
        game = state.get("game", "mafia")
        settings = CONFIGS[game]
        info = settings.TYPE_INFO
        title, items = settings.GROUPS[group]
        rules = settings.config(state)
        if screen == "json":
            values = escape(json.dumps(rules, indent=4, ensure_ascii=False))
            return f'{info.emodzi} <b>{info.name}</b>\n<pre><code class="language-json">{values}</code></pre>'
        if screen == "json_input":
            example = {
                "mafia": '"night_seconds": 90, "early_start": false',
                "bunker": '"reveal_mode": "turn", "early_start": false',
                "spy": '"discussion_seconds": 180, "allow_guess": true',
                "crocodile": '"title": "lotm", "score_limit": 5, "violation": "change"',
                "whoami": '"title": "lotm", "score_limit": 5, "skip_limit": 3',
            }[game]
            return ("✒️ <b>Отправьте новые настройки</b>\n\n"
                    "Отправьте JSON-объект в эту тему. Можно указать только изменённые поля.\n"
                    f'<code>{{{example}}}</code>')
        if screen == "input":
            item = items[key]
            if isinstance(item.default_value, str):
                choices = "\n".join(f"<code>{escape(code)}</code> — {escape(label)}"
                                    for code, label in item.choices.items())
                return (f"✒️ <b>{item.emodzi} {item.name}</b>\n\n{item.description}\n\n"
                        f"Сейчас — {item.display(rules[key])} · По умолчанию — {item.display(item.default_value)}\n\n"
                        f"Нажмите кнопку или отправьте ключ в эту тему.\n{choices}")
            return (f"✒️ <b>Введите новое значение для «{item.emodzi} {item.name}»</b>\n\n"
                    f"{item.description}\n\n"
                    f"Сейчас — {item.display(rules[key])} · По умолчанию — {item.display(item.default_value)}\n"
                    f"Допустимые значения — от {item.min_value} до {item.max_value}.\n\n"
                    "Отправьте целое число в эту тему.")

        lines = [f"{item.emodzi} {item.name} — {item.display(rules[parameter])}"
                 for parameter, item in items.items()]
        text = f"{info.emodzi} <b>{info.name} ({title})</b>\n<blockquote>" + "\n".join(lines) + "</blockquote>"
        if game == "bunker":
            if group == "categories":
                text += f"\nПрофессия включена всегда. Оставьте хотя бы {rules['rounds']} характеристик с учётом профессии."
        if game != "mafia":
            return text
        if group == "roles":
            text += "\nЧисло игроков для появления роли. 0 — выключить."
        elif group == "timers":
            text += "\n0 отключает напоминания или последние слова."
        elif group == "players":
            text += "\n0 пропусков — без ограничения."
        elif group == "mutes":
            text += ("\nАмон выдаёт мут только за сообщение игрока в теме партии. "
                     "Telegram ограничивает отправку сообщений во всей супергруппе. "
                     "Амону нужно право ограничивать участников.")
        return text

    @staticmethod
    def role_description(role, rules=DEFAULTS):
        if role not in ROLES:
            return "Откройте список ролей через /roles."
        name = ROLES[role].title
        minimum = rules.get(ROLES[role].threshold_setting, rules["min_players"])
        if not minimum or minimum > rules["max_players"]:
            return f"{name}\nРоль выключена в этой партии."
        minimum = max(minimum, rules["min_players"])
        if role == "don":
            minimum = max(minimum, (200 + rules["mafia_percent"] - 1) // rules["mafia_percent"])
            if minimum > rules["max_players"]:
                return f"{name}\nДля этой роли нужны хотя бы два мафиози."
        description = ROLES[role].describe(rules)
        team = ROLE_METADATA.factions[ROLES[role].faction]["name"]
        return f"{name}\n{team} · от {minimum} игроков\n\n{description}"

    @staticmethod
    def farewell(row):
        return (
            f"🕯 <b>Последние слова</b> · {escape(row.state['title'])}\n\n"
            f"Ответьте за {config(row.state)['farewell_seconds']} сек. Я отправлю текст в группу."
        )

    @staticmethod
    def mafia_message(state, uid, text):
        name = escape(state["players"][str(uid)]["name"])
        return f"💬 <b>{name}</b> · {escape(state['title'])}\n{escape(text)}"

    @staticmethod
    def confirmation(row, uid, target):
        players = row.state["players"]
        role = players[str(uid)]["role"]
        night = ROLES[role].night
        if role == "doctor" and target == uid:
            action = night.self_confirmation
        else:
            name = escape(players[str(target)]["name"])
            action = f"{night.confirmation} — <b>{name}</b>"
        return f"✅ <b>Ход принят</b> · {escape(row.state['title'])}\n{action}"

    bunker_cards = staticmethod(bunker.revealed_cards)

    @staticmethod
    def card(row, uid):
        if row.game in word_games.TITLES:
            return f"<b>{word_games.TITLES[row.game]}</b> · {escape(row.state['title'])}\nИграйте в группе.", []
        if row.game == "bunker":
            return bunker.card(row.state, uid)
        if row.game == "spy":
            return spy.card(row.state, uid)
        s = row.state
        player = s["players"][str(uid)]
        role = player["role"]
        title = escape(s["title"])
        if not role:
            return f"🎭 <b>Мафия</b> · {title}\n✅ Вы в игре. Роль пришлю при старте.", []

        header = f"<b>{ROLES[role].title}</b> · {title}"
        if s["status"] == "discussion":
            return header + "\n💬 Обсуждение в группе.", []
        if s["status"] in ("day", "confirm"):
            if uid == s.get("day_blocked"):
                return header + "\n💋 Сегодня вы не можете голосовать.", []
            return header + "\n🗳 Голосуйте в группе.", []
        if str(uid) in s["votes"]:
            return GamesText.confirmation(row, uid, s["votes"][str(uid)]), []

        rules = config(s)
        item = ROLES[role]
        hint = item.describe(rules, short=True, self_healed=player.get("self_healed", False))
        lines = [header, hint]
        allies = [i for i in mafia.allies(s, uid) if s["players"][str(i)]["alive"]]
        if allies:
            names = ", ".join(escape(s["players"][str(i)]["name"]) for i in allies)
            lines.extend([f"🤝 Сообщники — {names}", "💬 Пишите сюда для связи с мафией."])
        targets = mafia.targets(s, uid)
        if targets:
            lines.append("🔒 Ход нельзя отменить.")
        else:
            lines.append("🌙 Ждите утра.")
        return "\n".join(lines), targets

    @staticmethod
    def lobby(row, timestamp):
        if row.game in word_games.TITLES:
            return word_games.lobby(row.state)
        if row.game == "bunker":
            return bunker.lobby(row.state, timestamp)
        if row.game == "spy":
            return spy.lobby(row.state, timestamp)
        s = row.state
        count = len(s["players"])
        remaining = max(0, s["deadline"] - timestamp)
        names = "\n".join(f"{i}. {escape(p['name'])}" for i, p in enumerate(s["players"].values(), 1))
        rules = config(s)
        lineup = GamesText.lineup(count, rules)
        start = " Создатель может начать игру." if rules["early_start"] or s.get("manual_lobby") else ""
        timer_text = ("⏸ Набор открыт без таймера. Начните игру кнопкой.\n"
                      if s.get("manual_lobby") else f"⏳ До конца набора — {remaining} сек.\n")
        return (
            "🎭 <b>Мафия · Набор игроков</b>\n\n"
            f"👥 <b>Игроки · {count} из {rules['max_players']}</b>\n{names or 'Пока никто не вступил.'}\n\n"
            f"{lineup}\n\n"
            f"{timer_text}"
            f"Для старта нужно хотя бы {rules['min_players']} игроков.{start}\n\n"
            "👇 Нажмите «Вступить» и запустите Амона в личке. Понадобится аккаунт Нила."
        )

    @staticmethod
    def lineup(count, rules=DEFAULTS):
        size = max(count, rules['min_players'])
        roles = Counter(mafia.roles_for(size, rules))
        names = [f"{item.title} × {roles[role]}" for role, item in ROLES.items() if roles[role]]
        title = "Роли при старте" if count >= rules['min_players'] else f"Роли при {size} игроках"
        text = f"🎭 <b>{title}</b>\n" + " · ".join(names)
        if rules['min_players'] <= count < rules['max_players']:
            added = Counter(mafia.roles_for(count + 1, rules)) - roles
            additions = [ROLES[role].title for role in added if role != "civilian"]
            if additions:
                text += "\n➕ Ещё один игрок — " + ", ".join(additions)
        return text

    @staticmethod
    def history_pages(state):
        pages = []
        game = "Бункер · " if state.get("game") == "bunker" else ""
        for number, events in state.get("history", {}).items():
            header = f"📖 <b>Хроника · {game}Раунд {number}</b>"
            page = header
            for event in events:
                line = "\n" + escape(event)
                if len(page) + len(line) > 3500:
                    pages.append(page)
                    page = header
                page += line
            pages.append(page)
        return pages

    @staticmethod
    def numbered(items):
        return "\n".join(f"{i}. {item}" for i, item in enumerate(items, 1))

    @staticmethod
    def results(state):
        if state.get("game") == "bunker":
            return bunker.results(state)
        if state.get("game") == "spy":
            return spy.results(state)
        winner = state["winner"]
        heading = {
            "town": "🏆 Мирные победили!",
            "mafia": "🏆 Мафия победила!",
            "maniac": "🏆 Маньяк победил!",
            "none": "🤝 Партия завершилась без победителей",
        }[winner]
        winners = []
        others = []
        clown = None
        for player in state["players"].values():
            role = player["role"]
            team = role if ROLES[role].faction == "independent" else ROLES[role].faction
            line = f"{escape(player['name'])} — {ROLES[role].title}"
            if not player["alive"]:
                line += " · выбыл"
            if role == "clown" and player.get("won"):
                clown = line
            elif role != "clown" and team == winner:
                winners.append(line)
            else:
                others.append(line)

        sections = [f"<b>{heading}</b>"]
        if winners:
            sections.append("🏅 <b>Победители</b>\n" + GamesText.numbered(winners))
        if clown:
            sections.append("🏅 <b>Личная победа</b>\n" + clown)
        if others:
            label = "Остальные игроки" if winners else "Все игроки"
            sections.append(f"👥 <b>{label}</b>\n" + GamesText.numbered(others))
        return "\n\n".join(sections)

    @staticmethod
    def night_summary(state, duration=None):
        number = state.get("night_number", (state["phase"] + 2) // 3)
        if duration is None:
            title = f"🌅 <b>Ночь {number} · Завершена</b>"
        else:
            title = f"🌙 <b>Ночь {number} · Начало</b> · {duration} сек."
        alive, dead = [], []
        counts = Counter()
        for player in state["players"].values():
            name = escape(player["name"])
            if player["alive"]:
                alive.append(name)
                counts[player["role"]] += 1
            else:
                dead.append(name)
        roles = [f"{item.title} × {counts[role]}" for role, item in ROLES.items() if counts[role]]
        sections = [
            title,
            f"🟢 <b>Живы · {len(alive)}</b>\n" + (GamesText.numbered(alive) or "Никого"),
            f"💀 <b>Выбыли · {len(dead)}</b>\n" + (GamesText.numbered(dead) or "Никто"),
            "🎭 <b>Оставшиеся роли</b>\n" + (" · ".join(roles) or "Нет"),
        ]
        if duration is not None:
            sections.append("📩 Проверьте личные сообщения. Ночной ход можно сделать только один раз.")
        return "\n\n".join(sections)

    @staticmethod
    def board(state, duration, closed=None):
        if state.get("game") == "bunker":
            return bunker.board(state, duration, closed)
        if state.get("game") == "spy":
            return spy.board(state, duration, closed)
        status = closed or state["status"]
        players = state["players"]
        votes = state["votes"]
        if closed and status == "day":
            votes = state["last_votes"]
        elif closed:
            votes = state.get("last_confirmation", {})
        waiting = [escape(players[str(uid)]["name"]) for uid in mafia.waiting_players(state)]
        if status == "confirm":
            score = f"👍 Исключить · {sum(votes.values())}     👎 Оставить · {len(votes) - sum(votes.values())}"
            if closed and state.get("last_nominee"):
                name = escape(players[str(state["last_nominee"])]["name"])
                heading = f"⚖️ Подтверждение завершено · {name}"
            else:
                heading = "⚖️ Подтверждение завершено" if closed else GamesText.confirmation_vote(state, duration)
        else:
            counts = Counter(votes.values())
            names = [f"{escape(players[str(uid)]['name'])} — {count}"
                     for uid, count in counts.most_common() if uid]
            score = "\n".join(names or ["Пока нет голосов за игроков."])
            score += f"\n🤚 Воздержались · {counts[0]}"
            heading = "🗳 Голосование завершено" if closed else GamesText.phase("day", duration)
        text = f"{heading}\n\n{score}"
        if not closed:
            text += "\n\n⏳ <b>Ещё не голосовали</b>\n" + (", ".join(waiting) or "Все проголосовали")
        return text

    @staticmethod
    def confirmation_vote(state, duration):
        name = escape(state["players"][str(state["nominee"])]["name"])
        return (
            f"⚖️ <b>Исключить {name}?</b> · {duration} сек.\n\n"
            "Голосуют живые игроки, кроме кандидата и заблокированных. Для исключения нужно больше 👍, чем 👎."
        )

    @staticmethod
    def phase(status, duration):
        heading, details = {
            "discussion": ("☀️ Обсуждение", "💬 Обсудите в чате, кто может быть мафией. После обсуждения появятся кнопки голосования."),
            "day": ("🗳 Голосование открыто", "Выберите игрока или нажмите «Не голосовать». До завершения голосования можно изменить выбор."),
        }[status]
        return f"<b>{heading}</b> · {duration} сек.\n\n{details}"
