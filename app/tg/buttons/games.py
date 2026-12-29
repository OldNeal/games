from app.tg.buttons.base import BotIKB
from app.logic.configuration import GROUPS, TYPE_INFO, config
from app.tg.callback.games import GameCall, HistoryCall, PrivateGameCall, RoleCall, SettingsCall
from app.role_metadata import ROLES


class GamesIKB(BotIKB):
    def settings(self, row, group, screen="show", key=""):
        revision = row.state.get("config_revision", 0)

        def add(text, action="show", parameter="", tab=group):
            call = SettingsCall(session=row.id, revision=revision, group=tab, action=action,
                                key=parameter, tg_id=self.tg_id)
            self.builder.button(text=text, callback_data=call)

        if screen == "input":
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

        _, items = GROUPS[group]
        for parameter, item in items.items():
            action = "toggle" if isinstance(item.default_value, bool) else "input"
            add(f"{item.emodzi} {item.name}", action, parameter)
        add("🔩 Сбросить группу параметров", "reset")
        for tab, (name, _) in GROUPS.items():
            add(f"✅ {name}" if tab == group else name, tab=tab)
        add("🔩 Сбросить все настройки", "reset_all")
        add("🧾 Редактировать через JSON", "json")
        add("↩️ К набору", "close")
        rows = [2] * (len(items) // 2)
        if len(items) % 2:
            rows.append(1)
        return self.builder.adjust(*rows, 1, 4, 1, 1, 1).as_markup()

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

    def menu(self):
        self.builder.button(text="🎭 Роли", callback_data=RoleCall(role="list"))
        return self.builder.as_markup()

    def roles(self):
        for role, item in ROLES.items():
            self.builder.button(text=item.title, callback_data=RoleCall(role=role))
        return self.builder.adjust(2).as_markup()

    def controls(self, session, join_url=None, targets=(), private=False):
        state = session.state
        kb = self.builder

        def add(text, action, target=0):
            data = dict(action=action, session=session.id, phase=state["phase"], target=target)
            call = PrivateGameCall(tg_id=self.tg_id, **data) if private else GameCall(**data)
            kb.button(text=text, callback_data=call)

        if not private and state["status"] == "confirm":
            add("👍 Исключить", "confirm", 1)
            add("👎 Оставить", "confirm", 0)
            return kb.adjust(2).as_markup()
        if join_url:
            kb.button(text="🙋 Вступить", url=join_url)
            if config(state)["early_start"] and not state["creator_left"]:
                add("▶️ Начать игру", "start")
            kb.button(text=f"{TYPE_INFO.emodzi} Настройки", callback_data=SettingsCall(
                session=session.id, revision=state.get("config_revision", 0), group="timers",
            ))
        night = ROLES[state["players"][str(self.tg_id)]["role"]].night if private and targets else None
        prefix = night.button if night else "🗳"
        for uid in targets:
            if private and uid == self.tg_id:
                add(night.self_button, "vote", uid)
            else:
                add(f"{prefix} {state['players'][str(uid)]['name']}"[:60], "vote", uid)
        if private:
            if state["status"] == "lobby" or config(state)["allow_leave"]:
                add("🚪 Выйти из партии", "leave")
        elif state["status"] == "day":
            add("🤚 Не голосовать", "vote")
        if private or join_url:
            return kb.adjust(1).as_markup() if kb.export() else None
        rows = [2] * (len(targets) // 2)
        if len(targets) % 2:
            rows.append(1)
        return kb.adjust(*rows, 1).as_markup()
