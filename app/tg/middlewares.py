from html import escape

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery

from app.exception.base import BotError
from app.exception.games import GameError
from app.logging.base import botlog
from app.tg.callback.games import PrivateGameCall


class ServiceMiddleware(BaseMiddleware):
    def __init__(self, service):
        self.service = service

    async def __call__(self, handler, event, data):
        callback = isinstance(event, CallbackQuery)
        data["service"] = self.service(
            bot=event.bot, user=event.from_user,
            message=None if callback else event, callback=event if callback else None,
        )
        return await handler(event, data)


class MafiaMuteMiddleware(BaseMiddleware):
    def __init__(self, service):
        self.service = service

    async def __call__(self, handler, event, data):
        if event.chat.type == "supergroup" and event.content_type in {
            "text", "photo", "video", "animation", "sticker", "audio", "voice",
            "video_note", "document", "poll", "dice", "contact", "location", "venue",
        }:
            service = self.service(bot=event.bot, user=event.from_user, message=event)
            await service.mutes.on_message(service)
        return await handler(event, data)


class BotLogMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        if isinstance(event, CallbackQuery):
            botlog.callback(tg_id=event.from_user.id)
        else:
            text = event.text
            if event.chat.type == "private" and text and not text.startswith("/"):
                text = "[личное сообщение]"
            botlog.message(text, chat_id=event.chat.id, tg_id=event.from_user.id)
        return await handler(event, data)


class ExceptionMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        try:
            call = data.get("callback_data")
            if isinstance(call, PrivateGameCall) and call.tg_id != event.from_user.id:
                raise GameError("Эта кнопка предназначена другому игроку.")
            return await handler(event, data)
        except BotError as exc:
            text = str(exc)
        except TelegramAPIError:
            botlog.logger.exception("Ошибка Telegram")
            return
        except Exception:
            botlog.logger.exception("Ошибка при обработке игры")
            text = "Непредвиденная ошибка бота"
        if isinstance(event, CallbackQuery):
            await event.answer(f"⚠️ {text}"[:190], show_alert=True)
        else:
            await event.answer(f"⚠️ {escape(text)}")

