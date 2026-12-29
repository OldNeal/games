from aiogram.types import InlineKeyboardMarkup
from pydantic import BaseModel


class AnswerBody(BaseModel):
    text: str
    reply_markup: InlineKeyboardMarkup | None = None
    edit_message: bool = False
