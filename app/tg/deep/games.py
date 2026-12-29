from aiogram.utils.deep_linking import create_start_link

from app.exception.games import GameError


class JoinDeep:
    @staticmethod
    async def url(bot, row):
        return await create_start_link(bot, f"join_{row.id}_{row.state['invite']}")

    @staticmethod
    def parse(args):
        number, _, invite = args[5:].partition("_")
        if not number.isdecimal() or len(number) > 10 or not 0 < int(number) < 2**31:
            raise GameError("Некорректная ссылка.")
        return int(number), invite
