import asyncio

from aiogram.exceptions import TelegramAPIError

from app.logging.base import botlog
from app.logic.games import HEARTBEAT_SECONDS, SYNC_SECONDS, now
from app.service.games import GamesService


class GameTimers:
    def __init__(self, bot):
        self.service = GamesService(bot)

    async def tick(self, sid):
        try:
            if self.service.deadlines.get(sid, 0) <= now():
                await self.service.change(sid, self.service.logic.expire(sid))
            else:
                await self.service.remind(sid)
        except Exception:
            botlog.logger.exception("Ошибка таймера партии", session_id=sid)

    async def run(self):
        previous = None
        initialized = False
        last_pulse = last_sync = 0
        while True:
            try:
                if now() - last_pulse >= HEARTBEAT_SECONDS:
                    pulse = await self.service.logic.heartbeat()
                    if not initialized:
                        previous = pulse
                        initialized = True
                    last_pulse = now()
                if now() - last_sync >= SYNC_SECONDS:
                    for row in await self.service.logic.active():
                        self.service.schedule(row)
                        if not self.service.ready.is_set():
                            try:
                                await self.service.change(
                                    row.id, self.service.logic.recover(row.id, previous), restored=True,
                                )
                            except TelegramAPIError:
                                botlog.logger.warning("Не удалось опубликовать партию", session_id=row.id)
                    self.service.ready.set()
                    last_sync = now()
                timestamp = now()
                await asyncio.gather(*(self.tick(sid) for sid, deadline in list(self.service.deadlines.items())
                                       if deadline <= timestamp or (
                                           self.service.reminder_times.get(sid, deadline) <= timestamp
                                           and not self.service.reminders.get(sid, (None, True))[1]
                                       )))
            except Exception:
                botlog.logger.exception("Ошибка синхронизации с Core")
                await asyncio.sleep(4)
            await asyncio.sleep(1)
