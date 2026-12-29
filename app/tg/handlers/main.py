from aiogram import Router

from app.tg.handlers.games import games_router


main_router = Router(name="main")
main_router.include_router(games_router)
