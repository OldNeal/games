import secrets
import time
from uuid import uuid4

from app.exception.base import CoreError
from app.exception.games import GameError, StaleBoardError
from app.logic import bunker, bunker_config, configuration, mafia, spy, spy_config, word_games
from app.logic.base import BaseLogic
from app.logic.word_config import CONFIGS as WORD_GAMES
from app.validate.games import PartySession

RULES = {"mafia": mafia, "bunker": bunker, "spy": spy, **dict.fromkeys(WORD_GAMES, word_games)}
CONFIGS = {"mafia": configuration, "bunker": bunker_config, "spy": spy_config, **WORD_GAMES}
MANUAL_LOBBY_DEADLINE = 2**31 - 1
LOBBY_EXTENSION_SECONDS = 180
MAX_DOWNTIME = 86400
HEARTBEAT_SECONDS = 15
SYNC_SECONDS = 120
INSTANCE = uuid4().hex
END = {"finished", "cancelled"}


def now():
    return int(time.time())


def restore(s, previous, timestamp):
    if s.get("instance") == INSTANCE:
        return False
    s["instance"] = INSTANCE
    if s.get("game") in WORD_GAMES:
        s["events"].append({"text": "Амон вернулся. Можно продолжать.", "to": None})
    elif timestamp - (previous or s["deadline"]) > MAX_DOWNTIME:
        RULES[s.get("game", "mafia")].cancel(s)
        s["events"] = [{"text": "Игра отменена из-за долгого простоя Амона.", "to": None}]
    else:
        if s.get("manual_lobby") and s["status"] == "lobby":
            s["deadline"] = MANUAL_LOBBY_DEADLINE
            s["events"].append({"text": "Амон вернулся. Набор открыт без таймера.", "to": None})
        elif s["status"] == "farewell":
            mafia.resume_legacy(s, timestamp)
        else:
            stopped = previous if previous is not None else timestamp
            stopped = max(stopped, s.get("phase_started", stopped))
            remaining = max(0, s["deadline"] - stopped)
            s["deadline"] = timestamp + remaining
            s["events"].append({"text": f"Амон вернулся. Осталось {remaining} с.", "to": None})


class GamesLogic(BaseLogic):
    async def create(self, thread_id: int, game: str = "mafia") -> PartySession:
        await self.client.game_account(self.tg_id)
        if game in WORD_GAMES:
            state = word_games.new(self.tg_id, now(), game)
        else:
            state = RULES[game].new(self.tg_id, now())
            state["invite"] = secrets.token_hex(10)
        state["title"] = self.chat.title or {
            "bunker": "Бункер", "mafia": "Мафия", "spy": "Шпион",
            "crocodile": "Крокодил", "whoami": "Кто я?",
        }[game]
        row = await self.client.game_session_create(self.chat.id, thread_id, game, state)
        row.state["config"] = CONFIGS[game].new_party_config(row.state["config"])
        return PartySession.model_validate(row, from_attributes=True)

    async def configure(self, sid, thread_id, changes, call=None):
        def apply(row):
            state = row.state
            if (self.chat.id, thread_id) != (row.chat_id, row.thread_id):
                raise GameError("Откройте настройки в теме партии.")
            catalog = CONFIGS[row.game]
            if call:
                if call.revision != state.get("config_revision", 0):
                    raise GameError("Настройки изменились. Откройте /settings ещё раз.")
                items = catalog.GROUPS[call.group][1]
                if call.action == "reset_all":
                    patch = catalog.DEFAULTS
                elif call.action == "reset":
                    patch = {key: item.default_value for key, item in items.items()}
                elif call.action in ("input", "json_input"):
                    patch = changes
                else:
                    item = items.get(call.key)
                    if item is None:
                        raise GameError("Неизвестный параметр.")
                    if call.action == "toggle" and isinstance(item.default_value, bool):
                        value = not catalog.config(state)[call.key]
                    elif call.action.startswith("pick") and call.action[4:].isdigit():
                        index = int(call.action[4:])
                        if index >= len(item.choices):
                            raise GameError("Выберите значение из списка.")
                        value = list(item.choices)[index]
                    elif call.action == "default":
                        value = item.default_value
                    else:
                        raise GameError("Неизвестное действие.")
                    patch = {call.key: value}
            else:
                patch = changes
            RULES[row.game].configure(state, patch, now())
            if state.get("manual_lobby"):
                state["deadline"] = MANUAL_LOBBY_DEADLINE

        return await self.change(sid, apply)

    async def lobby_control(self, call, thread_id, message_id):
        def apply(row):
            state = row.state
            if (self.chat.id, thread_id) != (row.chat_id, row.thread_id):
                raise GameError("Откройте исходную тему партии.")
            if (state["status"] != "lobby" or call.phase != state["phase"]
                    or message_id != state.get("message") or now() >= state["deadline"]):
                raise GameError("Набор завершён или кнопка устарела.")
            if call.action == "extend":
                if state.get("manual_lobby"):
                    raise GameError("Набор уже открыт без таймера.")
                state["deadline"] += LOBBY_EXTENSION_SECONDS
            elif call.action == "manual":
                state["manual_lobby"] = not state.get("manual_lobby", False)
                if state["manual_lobby"]:
                    state["deadline"] = MANUAL_LOBBY_DEADLINE
                else:
                    state["phase_started"] = now()
                    state["deadline"] = now() + state["config"]["lobby_seconds"]
            else:
                raise GameError("Действие недоступно.")

        return await self.change(call.session, apply)

    async def active(self) -> list[PartySession]:
        return [PartySession.model_validate(row, from_attributes=True)
                for row in await self.client.game_sessions() if row.game in RULES]

    async def heartbeat(self):
        return (await self.client.game_heartbeat(INSTANCE)).previous

    async def save(self, row: PartySession) -> PartySession:
        saved = await self.client.game_session_update(row.id, row.version, row.state)
        return PartySession.model_validate(saved, from_attributes=True)

    async def change(self, sid, apply):
        for attempt in range(3):
            row = PartySession.model_validate(await self.client.game_session(sid), from_attributes=True)
            if row.game not in RULES:
                raise GameError("Игра недоступна.")
            if row.game == "bunker":
                row.state["card_updates"] = []
            before = row.state["status"]
            if before in END:
                raise GameError("Эта партия завершена.")
            row.state["events"] = []
            try:
                if apply(row) is False:
                    return row, None
            except ValueError as exc:
                raise GameError(str(exc)) from exc
            try:
                return await self.save(row), before
            except CoreError as exc:
                if exc.status != 409 or attempt == 2:
                    raise

    async def join(self, sid, invite):
        await self.client.game_account(self.tg_id)

        def enroll(row):
            state = row.state
            if not invite or state.get("invite") != invite:
                raise GameError("Откройте ссылку из сообщения о наборе.")
            if state["deadline"] <= now():
                raise GameError("Набор завершён.")
            RULES[row.game].join(state, self.tg_id, self.user.full_name[:60])

        return await self.change(sid, enroll)

    async def endgame(self, sid, chat_id):
        def apply(row):
            if row.chat_id != chat_id:
                raise GameError("Эта кнопка устарела.")
            RULES[row.game].cancel(row.state)

        return await self.change(sid, apply)

    async def guess(self, current, text):
        uid = self.tg_id

        def apply(row):
            state = row.state
            if row.game not in WORD_GAMES or state["phase"] != current.state["phase"]:
                return False
            if row.game == "whoami":
                player = state["players"].get(str(uid))
                if not player or player["revision"] != current.state["players"][str(uid)]["revision"]:
                    return False
            return word_games.guess(state, uid, self.user.full_name[:60], text)

        return await self.change(current.id, apply)

    def word_action(self, row, action, admin):
        state = row.state
        uid = self.tg_id
        if action in ("start", "end"):
            access = state["config"][f"{action}_access"]
            creator = uid == state["creator"]
            if not {"creator": creator, "admin": admin, "managers": creator or admin,
                    "players": uid in row.players, "any": True}[access]:
                raise GameError("Настройки партии не разрешают вам это действие.")
        if action == "start":
            word_games.start(state, now())
        elif action == "end":
            word_games.cancel(state)
        elif action == "join":
            word_games.join(state, uid, self.user.full_name[:60])
        elif action == "leave":
            word_games.leave(state, uid, now())
        elif action == "skip":
            word_games.skip(state, uid)
        else:
            raise GameError("Действие недоступно.")

    async def word_command(self, sid, thread_id, action, admin=False):
        def apply(row):
            if row.game not in WORD_GAMES or (self.chat.id, thread_id) != (row.chat_id, row.thread_id):
                raise GameError("Откройте тему партии.")
            self.word_action(row, action, admin)

        return await self.change(sid, apply)

    async def action(self, call, thread_id, message_id, admin=False):
        def apply(row):
            state = row.state
            uid = self.tg_id
            dm = self.chat.type == "private"
            if not dm and (self.chat.id, thread_id) != (row.chat_id, row.thread_id):
                raise GameError("Откройте исходную тему партии.")
            if not dm and call.action in ("vote", "confirm"):
                if call.phase != state["phase"] or message_id != state.get("board_message"):
                    raise StaleBoardError("Это голосование устарело. Используйте последнее табло.")
            if call.phase != state["phase"]:
                raise GameError("Эта кнопка устарела.")
            if call.action == "cancel_lobby":
                if (dm or state["status"] != "lobby" or message_id != state.get("message")
                        or call.target != state["creator"]):
                    raise GameError("Набор завершён или кнопка устарела.")
                if uid != state["creator"] and not admin:
                    raise GameError("Отменить набор могут создатель партии и администраторы группы.")
                RULES[row.game].cancel(state)
            elif row.game in WORD_GAMES:
                if dm and call.action != "leave":
                    raise GameError("Откройте тему партии.")
                source = "message" if state["status"] == "lobby" else "board_message"
                if not dm and message_id != state.get(source):
                    raise GameError("Используйте кнопки последнего табло.")
                self.word_action(row, call.action, admin)
            elif call.action == "leave" and dm:
                if now() >= state["deadline"]:
                    raise GameError("Фаза завершается. Откройте /mygames ещё раз.")
                RULES[row.game].leave(state, uid, now())
            elif call.action == "start" and not dm:
                if uid != state["creator"]:
                    raise GameError("Начать досрочно может только создатель.")
                RULES[row.game].start(state, now())
            elif row.game == "spy":
                if call.action != ("guess" if dm else "vote"):
                    raise GameError("Голосуйте в группе, а локацию выбирайте в личке.")
                spy.act(state, uid, call.action, call.target, now())
            elif row.game == "bunker":
                if call.action == "vote":
                    if dm != state["config"]["secret_vote"]:
                        raise GameError("Используйте кнопки текущего голосования.")
                elif not dm or call.action not in ("reveal", "special"):
                    raise GameError("Действие недоступно.")
                bunker.act(state, uid, call.action, call.target, now())
            elif call.action == "confirm" and not dm:
                mafia.confirm(state, uid, call.target, now())
            elif call.action == "vote" and ((dm and state["status"] == "night") or
                                           (not dm and state["status"] in ("discussion", "day"))):
                mafia.act(state, uid, call.target, now())
            else:
                raise GameError("Действие недоступно.")

        return await self.change(call.session, apply)

    async def expire(self, sid):
        def timeout(row):
            if row.game in WORD_GAMES or row.state["deadline"] > now():
                return False
            RULES[row.game].expire(row.state, now())

        return await self.change(sid, timeout)

    async def recover(self, sid, previous):
        return await self.change(sid, lambda row: restore(row.state, previous, now()))
