from app.logic.base import BaseLogic
from app.tg.buttons.base import BotIKB
from app.validate.tg import AnswerBody


class BaseService:
    logic_class = BaseLogic
    ikb_class = BotIKB
    text_class = None

    def __init__(self, bot, user=None, message=None, callback=None):
        self.bot = bot
        self.user = user
        self.callback = callback
        self.message = message if message is not None else getattr(callback, "message", None)
        self.chat = self.message.chat if self.message is not None else None
        self.tg_id = user.id if user is not None else None
        self.logic = self.logic_class(user, self.chat)
        self.text = self.text_class

    @property
    def IKB(self):
        return self.ikb_class(self.tg_id)

    @property
    def thread_id(self):
        if self.message.is_topic_message:
            return self.message.message_thread_id or 0
        return 0

    async def answer(self, answers: list[AnswerBody], *, chat_id=None, thread_id=None, message_id=None):
        results = []
        if chat_id is None:
            chat_id = self.chat.id
            thread_id = self.thread_id
        for body in answers:
            if body.edit_message:
                result = await self.bot.edit_message_text(
                    body.text, chat_id=chat_id, message_id=message_id, reply_markup=body.reply_markup,
                )
            else:
                result = await self.bot.send_message(
                    chat_id, body.text, message_thread_id=thread_id or None, reply_markup=body.reply_markup,
                )
            results.append(result)
        return results
