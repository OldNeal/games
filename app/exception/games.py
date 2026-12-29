from app.exception.base import BotError


class GameError(BotError):
    pass


class StaleBoardError(GameError):
    pass
