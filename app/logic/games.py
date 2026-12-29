import secrets
import time
from uuid import uuid4

from app.exception.base import CoreError
from app.exception.games import GameError, StaleBoardError
from app.logic import mafia
from app.logic.configuration import DEFAULTS, GROUPS, config, new_party_config
from app.logic.base import BaseLogic
from app.validate.games import MafiaSession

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
    if timestamp - (previous or s["deadline"]) > MAX_DOWNTIME:
        mafia.cancel(s)
        s["events"] = [{"text": "Игра отменена из-за долгого простоя Амона.", "to": None}]
    else:
        if s["status"] == "farewell":
            mafia.resume_legacy(s, timestamp)
        else:
            stopped = previous if previous is not None else timestamp
            stopped = max(stopped, s.get("phase_started", stopped))
            remaining = max(0, s["deadline"] - stopped)
            s["deadline"] = timestamp + remaining
            s["events"].append({"text": f"Амон вернулся. Осталось {remaining} с.", "to": None})


class GamesLogic(BaseLogic):
    async def create(self, thread_id: int) -> MafiaSession:
        await self.client.game_account(self.tg_id)
        state = mafia.new(self.tg_id, now())
        state["invite"] = secrets.token_hex(10)
        state["title"] = self.chat.title or "Мафия"
        row = await self.client.game_session_create(self.chat.id, thread_id, "mafia", state)
        row.state["config"] = new_party_config(row.state["config"])
        return MafiaSession.model_validate(row, from_attributes=True)

    async def configure(self, sid, thread_id, changes, call=None):
        def apply(row):
            state = row.state
            if (self.chat.id, thread_id) != (row.chat_id, row.thread_id):
                raise GameError("Откройте настройки в теме партии.")
            if call:
                if call.revision != state.get("config_revision", 0):
                    raise GameError("Настройки изменились. Откройте /settings ещё раз.")
                items = GROUPS[call.group][1]
                if call.action == "reset_all":
                    patch = DEFAULTS
                elif call.action == "reset":
                    patch = {key: item.default_value for key, item in items.items()}
                elif call.action in ("input", "json_input"):
                    patch = changes
                else:
                    item = items.get(call.key)
                    if item is None:
                        raise GameError("Неизвестный параметр.")
                    if call.action == "toggle" and isinstance(item.default_value, bool):
                        value = not config(state)[call.key]
                    elif call.action == "default":
                        value = item.default_value
                    else:
                        raise GameError("Неизвестное действие.")
                    patch = {call.key: value}
            else:
                patch = changes
            mafia.configure(state, patch, now())

        return await self.change(sid, apply)

    async def active(self) -> list[MafiaSession]:
        return [MafiaSession.model_validate(row, from_attributes=True)
                for row in await self.client.game_sessions() if row.game == "mafia"]

    async def heartbeat(self):
        return (await self.client.game_heartbeat(INSTANCE)).previous

    async def save(self, row: MafiaSession) -> MafiaSession:
        saved = await self.client.game_session_update(row.id, row.version, row.state)
        return MafiaSession.model_validate(saved, from_attributes=True)

    async def change(self, sid, apply):
        for attempt in range(3):
            row = MafiaSession.model_validate(await self.client.game_session(sid), from_attributes=True)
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
            mafia.join(state, self.tg_id, self.user.full_name[:60])

        return await self.change(sid, enroll)

    async def endgame(self, sid, chat_id):
        def apply(row):
            if row.chat_id != chat_id:
                raise GameError("Эта кнопка устарела.")
            mafia.cancel(row.state)

        return await self.change(sid, apply)

    async def action(self, call, thread_id, message_id):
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
            if call.action == "leave" and dm:
                if now() >= state["deadline"]:
                    raise GameError("Фаза завершается. Откройте /mygames ещё раз.")
                mafia.leave(state, uid, now())
            elif call.action == "start" and not dm:
                if uid != state["creator"]:
                    raise GameError("Начать досрочно может только создатель.")
                mafia.start(state, now())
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
            if row.state["deadline"] > now():
                return False
            mafia.expire(row.state, now())

        return await self.change(sid, timeout)

    async def recover(self, sid, previous):
        return await self.change(sid, lambda row: restore(row.state, previous, now()))
