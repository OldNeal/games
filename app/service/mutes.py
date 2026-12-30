import asyncio

from aiogram.exceptions import TelegramAPIError
from aiogram.types import ChatPermissions

from app.logging.base import botlog
from app.logic import mafia
from app.logic.configuration import config
from app.logic.games import now


class MafiaMutes:
    def __init__(self):
        self.parties = {}
        self.issued = {}

    def track(self, row):
        if row.game != "mafia":
            return
        topic = (row.chat_id, row.thread_id)
        current = self.parties.get(topic)
        if current and (current.id, current.version) > (row.id, row.version):
            return
        if row.state["status"] in ("night", "discussion", "day", "confirm"):
            self.parties[topic] = row
        else:
            self.parties.pop(topic, None)

    async def on_message(self, service):
        message = service.message
        if message.sender_chat or not service.user or service.user.is_bot:
            return
        topic = (service.chat.id, service.thread_id)
        row = self.parties.get(topic)
        if not row or not mafia.mute_reason(row.state, service.tg_id):
            return
        sid = row.id
        lock = service.locks.setdefault(sid, asyncio.Lock())
        async with lock:
            row = self.parties.get(topic)
            if not row or row.id != sid or row.state["deadline"] <= now():
                return
            uid = service.tg_id
            reason = mafia.mute_reason(row.state, uid)
            key = (row.id, uid)
            if not reason or key in self.issued:
                return
            try:
                member = await service.bot.get_chat_member(row.chat_id, uid)
                if member.status != "member":
                    return
                duration = config(row.state)["mute_seconds"]
                # Telegram treats restrictions shorter than 30 seconds as indefinite.
                until = now() + max(duration, 60)
                await service.bot.restrict_chat_member(
                    chat_id=row.chat_id, user_id=uid, until_date=until,
                    permissions=ChatPermissions(can_send_messages=False),
                )
                timer = asyncio.create_task(self.expire(service.bot, row.chat_id, key, duration, lock))
                self.issued[key] = (reason, until, timer)
            except TelegramAPIError:
                botlog.logger.warning("Не удалось выдать мут", session_id=row.id)

    async def expire(self, bot, chat_id, key, duration, lock):
        await asyncio.sleep(duration)
        async with lock:
            await self.unmute(bot, chat_id, key)

    async def release(self, bot, row):
        for key, (reason, _, timer) in list(self.issued.items()):
            sid, uid = key
            if sid != row.id or mafia.mute_reason(row.state, uid) == reason:
                continue
            timer.cancel()
            await self.unmute(bot, row.chat_id, key)

    async def unmute(self, bot, chat_id, key):
        sid, uid = key
        _, until, _ = self.issued.pop(key)
        if until <= now():
            return
        try:
            member = await bot.get_chat_member(chat_id, uid)
            if (member.status != "restricted" or member.can_send_messages
                    or not member.until_date or int(member.until_date.timestamp()) != until):
                return
            await bot.restrict_chat_member(
                chat_id=chat_id, user_id=uid,
                permissions=ChatPermissions(**dict.fromkeys(ChatPermissions.model_fields, True)),
            )
        except TelegramAPIError:
            botlog.logger.warning("Не удалось досрочно снять мут", session_id=sid)
