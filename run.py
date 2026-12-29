import asyncio
from contextlib import suppress

from aiogram import Bot

from app.core.client import client
from app.service.timers import GameTimers
from app.logging.base import botlog
from app.tg.handlers.base import base_router
from config import bot, dp, to_menu_cmds


@dp.startup()
async def start(bot: Bot):
    await bot.delete_webhook(drop_pending_updates=False)
    await to_menu_cmds()
    dp['worker'] = asyncio.create_task(GameTimers(bot).run())
    botlog.start()


@dp.shutdown()
async def stop():
    worker = dp['worker']
    worker.cancel()
    with suppress(asyncio.CancelledError):
        await worker


@botlog.logger.catch(reraise=True)
async def main():
    botlog.logger.info('Бот запускается')
    try:
        dp.include_router(base_router)
        async with client, bot.context():
            await dp.start_polling(bot, close_bot_session=False)
    except Exception as error:
        botlog.logger.critical(error)
        raise
    finally:
        botlog.stop()


if __name__ == '__main__':
    asyncio.run(main())
