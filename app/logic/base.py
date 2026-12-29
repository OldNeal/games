from app.core import client


class BaseLogic:
    client = client

    def __init__(self, user=None, chat=None):
        self.user = user
        self.chat = chat

    @property
    def tg_id(self):
        return self.user.id
