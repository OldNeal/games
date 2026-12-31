from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.logic import spy
from app.logic.bunker_content import CATEGORIES, SPECIALS
from app.logic.games import CONFIGS, WORD_GAMES
from app.tg.text import word_games
from app.role_metadata import ROLES
from app.tg.buttons.base import BotIKB
from app.tg.callback.games import CardsCall, GameCall, HistoryCall, PrivateGameCall, RoleCall, SettingsCall


SPY_PAGE_SIZE = 8


class GamesIKB(BotIKB):
    @staticmethod
    def private_chat(username, markup=None):
        rows = markup.inline_keyboard if markup else []
        button = InlineKeyboardButton(text="💬 Открыть личку Амона", url=f"https://t.me/{username}")
        return InlineKeyboardMarkup(inline_keyboard=[*rows, [button]])

    def settings(self, row, group, screen="show", key=""):
        settings = CONFIGS[row.game]
        groups = settings.GROUPS
        revision = row.state.get("config_revision", 0)

        def add(text, action="show", parameter="", tab=group):
            call = SettingsCall(session=row.id, revision=revision, group=tab, action=action,
                                key=parameter, tg_id=self.tg_id)
            self.builder.button(text=text, callback_data=call)

        if screen == "input":
            item = groups[group][1][key]
            for index, label in enumerate(item.choices.values()):
                add(label, f"pick{index}", key)
            add("🔩 Сбросить параметр", "default", key)
            add("↩️ К настройкам")
            return self.builder.adjust(1).as_markup()
        if screen == "json_input":
            add("↩️ К JSON", "json")
            add("⚙️ Редактировать кнопками")
            return self.builder.adjust(1).as_markup()
        if screen == "json":
            add("⚙️ Редактировать кнопками")
            add("✏️ Изменить через JSON", "json_input")
            add("🔩 Сбросить все настройки", "reset_all")
            add("↩️ К набору", "close")
            return self.builder.adjust(1).as_markup()

        _, items = groups[group]
        for parameter, item in items.items():
            action = "toggle" if isinstance(item.default_value, bool) else "input"
            add(f"{item.emodzi} {item.name}", action, parameter)
        add("🔩 Сбросить группу параметров", "reset")
        for tab, (name, _) in groups.items():
            add(f"✅ {name}" if tab == group else name, tab=tab)
        add("🔩 Сбросить все настройки", "reset_all")
        add("🧾 Редактировать через JSON", "json")
        add("↩️ К набору", "close")
        rows = [2] * (len(items) // 2)
        if len(items) % 2:
            rows.append(1)
        group_rows = [3] * (len(groups) // 3)
        if len(groups) % 3:
            group_rows.append(len(groups) % 3)
        return self.builder.adjust(*rows, 1, *group_rows, 1, 1, 1).as_markup()

    def endgame(self, row):
        for label, choice in (("🛑 Завершить", 1), ("↩️ Продолжить", 0)):
            call = PrivateGameCall(action="end", session=row.id, phase=row.state["phase"],
                                   target=choice, tg_id=self.tg_id)
            self.builder.button(text=label, callback_data=call)
        return self.builder.adjust(2).as_markup()

    def history(self, sid, page=-1, total=0):
        if page == -1:
            self.builder.button(text="📖 Хроника", callback_data=HistoryCall(session=sid))
        else:
            if page > 0:
                self.builder.button(text="◀️ Назад", callback_data=HistoryCall(session=sid, page=page - 1))
            if page + 1 < total:
                self.builder.button(text="Вперёд ▶️", callback_data=HistoryCall(session=sid, page=page + 1))
        return self.builder.as_markup()

    def bunker_cards(self, sid, page, total):
        kb = self.builder
        if page > 0:
            kb.button(text="◀️ Назад", callback_data=CardsCall(session=sid, action="page", page=page - 1))
        if page + 1 < total:
            kb.button(text="Вперёд ▶️", callback_data=CardsCall(session=sid, action="page", page=page + 1))
        kb.button(text="🔄 Обновить", callback_data=CardsCall(session=sid, action="page", page=page))
        kb.button(text="✖️ Закрыть", callback_data=CardsCall(session=sid, action="close"))
        return kb.adjust(2).as_markup()

    def menu(self):
        self.builder.button(text="📚 Справка", callback_data=RoleCall(role="wiki"))
        self.builder.button(text="🎭 Роли", callback_data=RoleCall(role="list"))
        return self.builder.adjust(1).as_markup()

    def wiki(self, page):
        if page != "wiki_mafia":
            self.builder.button(text="🎭 Мафия", callback_data=RoleCall(role="wiki_mafia"))
        if page != "wiki_bunker":
            self.builder.button(text="🛡 Бункер", callback_data=RoleCall(role="wiki_bunker"))
        if page != "wiki_spy":
            self.builder.button(text="🕵️ Шпион", callback_data=RoleCall(role="wiki_spy"))
        for game, label in word_games.TITLES.items():
            if page != f"wiki_{game}":
                self.builder.button(text=label, callback_data=RoleCall(role=f"wiki_{game}"))
        if page == "wiki_mafia":
            self.builder.button(text="🎭 Роли Мафии", callback_data=RoleCall(role="list"))
        if page != "wiki":
            self.builder.button(text="↩️ К справке", callback_data=RoleCall(role="wiki"))
        self.builder.button(text="🏠 Меню", callback_data=RoleCall(role="wiki_menu"))
        return self.builder.adjust(1).as_markup()

    def roles(self):
        for role, item in ROLES.items():
            self.builder.button(text=item.title, callback_data=RoleCall(role=role))
        return self.builder.adjust(2).as_markup()

    def controls(self, session, join_url=None, targets=(), private=False, private_url=None, page=0):
        settings = CONFIGS[session.game]
        rules = settings.config(session.state)
        state = session.state
        kb = self.builder

        def add(text, action, target=0):
            data = dict(action=action, session=session.id, phase=state["phase"], target=target)
            call = PrivateGameCall(tg_id=self.tg_id, **data) if private else GameCall(**data)
            kb.button(text=text, callback_data=call)

        def lobby_settings():
            kb.button(text=f"{settings.TYPE_INFO.emodzi} Настройки", callback_data=SettingsCall(
                session=session.id, revision=state.get("config_revision", 0), group=next(iter(settings.GROUPS)),
            ))
            add("🛑 Отменить набор", "cancel_lobby", state["creator"])

        if session.game in WORD_GAMES:
            if private:
                add("🚪 Выйти из партии", "leave")
                return kb.adjust(1).as_markup()
            add("🙋 Присоединиться", "join")
            add("🚪 Выйти", "leave")
            if state["status"] == "lobby":
                add("▶️ Начать игру", "start")
                lobby_settings()
                return kb.adjust(2, 2, 1).as_markup()
            else:
                if session.game == "crocodile":
                    add("🔐 Моё слово", "secret")
                else:
                    pages = word_games.page_count(state)
                    for page in range(pages):
                        suffix = f" · {page + 1}/{pages}" if pages > 1 else ""
                        add("🎭 Персонажи" + suffix, "secret", page)
                if rules["allow_skip"]:
                    add("⏭ Пропустить", "skip")
            return kb.adjust(2).as_markup()
        if not private and state["status"] == "confirm":
            add("👍 Исключить", "confirm", 1)
            add("👎 Оставить", "confirm", 0)
            return kb.adjust(2).as_markup()
        if join_url:
            kb.button(text="🙋 Вступить", url=join_url)
            if (rules.get("early_start", True) or state.get("manual_lobby")) and not state["creator_left"]:
                add("▶️ Начать игру", "start")
            if not state.get("manual_lobby"):
                add("⏱ Продлить на 3 минуты", "extend")
            add("▶️ Включить таймер" if state.get("manual_lobby") else "⏸ Отключить автостарт", "manual")
            lobby_settings()
            return kb.adjust(1).as_markup()
        if session.game == "spy":
            return self.spy_controls(state, add, private, private_url, page)
        if session.game == "bunker":
            return self.bunker_controls(session, rules, add, targets, private, private_url)
        night = ROLES[state["players"][str(self.tg_id)]["role"]].night if private and targets else None
        prefix = night.button if night else "🗳"
        for uid in targets:
            if private and uid == self.tg_id:
                add(night.self_button, "vote", uid)
            else:
                add(f"{prefix} {state['players'][str(uid)]['name']}"[:60], "vote", uid)
        if private:
            if state["status"] == "lobby" or rules["allow_leave"]:
                add("🚪 Выйти из партии", "leave")
        elif state["status"] == "day":
            add("🤚 Не голосовать", "vote")
        if private:
            return kb.adjust(1).as_markup() if kb.export() else None
        rows = [2] * (len(targets) // 2)
        if len(targets) % 2:
            rows.append(1)
        return kb.adjust(*rows, 1).as_markup()

    def spy_controls(self, state, add, private, private_url, page):
        kb = self.builder
        if private:
            if state["players"][str(self.tg_id)].get("left"):
                return None
            if spy.can_guess(state, self.tg_id):
                locations = state["locations"]
                start = page * SPY_PAGE_SIZE
                end = min(start + SPY_PAGE_SIZE, len(locations))
                for index in range(start, end):
                    add(locations[index], "guess", index)
                navigation = 0
                if page > 0:
                    add("◀️ Назад", "locations", page - 1)
                    navigation += 1
                if end < len(locations):
                    add("Вперёд ▶️", "locations", page + 1)
                    navigation += 1
                add("🚪 Выйти из партии", "leave")
                rows = [1] * (end - start)
                if navigation:
                    rows.append(navigation)
                return kb.adjust(*rows, 1).as_markup()
            add("🚪 Выйти из партии", "leave")
        elif state["status"] == "vote":
            for uid, player in state["players"].items():
                if player["alive"]:
                    add(f"🗳 {player['name']}"[:60], "vote", int(uid))
        if not private and private_url:
            kb.button(text="🎴 Моя карточка", url=private_url)
        return kb.adjust(1).as_markup() if kb.export() else None

    def bunker_controls(self, session, rules, add, targets, private, private_url):
        state = session.state
        status = state["status"]
        players = state["players"]
        kb = self.builder
        if private:
            player = players[str(self.tg_id)]
            if status == "reveal":
                for index in targets:
                    category = list(CATEGORIES)[index - 1]
                    add(f"🗂 {CATEGORIES[category]}", "reveal", index)
            elif status == "discussion" and targets:
                special = SPECIALS[player["special"]]
                for uid in targets:
                    label = special if uid == self.tg_id else f"{special} · {players[str(uid)]['name']}"
                    add(label[:60], "special", uid)
            if not player.get("left") and (status == "lobby" or rules["allow_leave"]):
                add("🚪 Выйти из партии", "leave")
        elif private_url:
            kb.button(text="🎴 Моя карточка", url=private_url)
            kb.button(text="👥 Карточки игроков", callback_data=CardsCall(session=session.id))

        if status == "vote" and private == rules["secret_vote"]:
            if not private:
                targets = [*state["candidates"], 0]
            for uid in targets:
                label = f"🗳 {players[str(uid)]['name']}" if uid else "🤚 Воздержаться"
                add(label[:60], "vote", uid)
        if not kb.export():
            return None
        if not private and private_url:
            return kb.adjust(2, 1).as_markup()
        return kb.adjust(1).as_markup()
