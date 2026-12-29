from aiogram import Router

from app.tg.handlers.main import main_router


base_router = Router(name="base")
base_router.include_router(main_router)
