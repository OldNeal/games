class BotError(Exception):
    pass


class CoreError(BotError):
    def __init__(self, status: int):
        self.status = status
        super().__init__({
            403: "Аккаунт заблокирован.",
            404: "Партия или аккаунт Нила не найдены.",
            409: "В этой теме уже идёт игра или состояние партии изменилось.",
        }.get(status, "Core временно недоступен. Попробуйте ещё раз."))
