from aiogram.utils.keyboard import InlineKeyboardBuilder


class BotIKB:
    def __init__(self, tg_id: int | None):
        self.tg_id = tg_id
        self.builder = InlineKeyboardBuilder()
