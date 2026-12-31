import os
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.fsm.strategy import FSMStrategy
from aiogram.fsm.storage.memory import SimpleEventIsolation
from aiogram.types import BotCommand
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / '.env')


class Settings:
    core_url = os.environ['core_url']
    bot_token = os.environ['bot_token']
    dev_bot_token = os.getenv('dev_bot_token') or bot_token
    is_dev = os.getenv('is_dev', 'f').lower() in {'t', 'true', '1'}
    use_proxy = os.getenv('use_proxy', 'f').lower() in {'t', 'true', '1'}
    proxy_url = os.getenv('proxy_url')
    log_files_path = os.getenv('log_files_path', 'logs/')

    @property
    def token(self):
        return self.dev_bot_token if self.is_dev else self.bot_token


settings = Settings()
bot = Bot(
    token=settings.token,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True),
    session=AiohttpSession(proxy=settings.proxy_url if settings.use_proxy else None),
)
dp = Dispatcher(fsm_strategy=FSMStrategy.USER_IN_TOPIC, events_isolation=SimpleEventIsolation())

cmds = {
    'start': 'Открыть меню Амона',
    'games': 'Список игр',
    'mafia': 'Мафия',
    'bunker': 'Бункер',
    'spy': 'Шпион',
    'crocodile': 'Крокодил',
    'whoami': 'Кто я?',
    'score': 'Счёт в Крокодиле и Кто я?',
    'settings': 'Настройки партии во время набора',
    'roles': 'Роли в Мафии',
    'leave': 'Покинуть игру',
    'mygames': 'Мои игры',
    'endgame': 'Завершить партию в группе',
}


async def to_menu_cmds():
    await bot.set_my_commands([
        BotCommand(command=name, description=description)
        for name, description in cmds.items()
    ])
