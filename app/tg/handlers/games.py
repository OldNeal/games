from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from app.service.games import GamesService
from app.tg.callback.games import CardsCall, GameCall, HistoryCall, PrivateGameCall, RoleCall, SettingsCall
from app.tg.middlewares import BotLogMiddleware, ExceptionMiddleware, MafiaMuteMiddleware, ServiceMiddleware
from config import cmds


class SettingsInput(StatesGroup):
    value = State()


games_router = Router(name="games")
games_router.message.outer_middleware(MafiaMuteMiddleware(GamesService))
for observer in (games_router.message, games_router.callback_query):
    observer.middleware(BotLogMiddleware())
    observer.middleware(ExceptionMiddleware())
    observer.middleware(ServiceMiddleware(GamesService))


@games_router.message(Command(*cmds, ignore_case=True))
async def command(message: Message, command: CommandObject, service: GamesService, state: FSMContext = None):
    if state and command.command.lower() == "settings":
        await state.clear()
    await service.command(command.command.lower(), command.args or "")


def word_game_in_progress(message: Message):
    thread_id = (message.message_thread_id or 0) if message.is_topic_message else 0
    row = GamesService.word_parties.get((message.chat.id, thread_id))
    return row is not None and row.state["status"] == "playing"


@games_router.message(F.text, ~F.text.startswith("/"), word_game_in_progress)
async def group_text(message: Message, service: GamesService, state: FSMContext = None):
    if state and await state.get_state() == SettingsInput.value.state:
        await state.clear()
    await service.group_text(message.text.strip())


@games_router.message(SettingsInput.value, F.text, F.chat.type != "private", ~F.text.startswith("/"))
async def setting_value(message: Message, service: GamesService, state: FSMContext):
    data = await state.get_data()
    call = SettingsCall.unpack(data["setting"])
    await service.settings(call, args=message.text.strip(), state=state, editor_id=data["editor_id"])


@games_router.message(F.chat.type == "private", F.text, ~F.text.startswith("/"))
async def private_text(message: Message, service: GamesService):
    await service.private_text(message.text.strip())


@games_router.callback_query(SettingsCall.filter())
async def settings(callback: CallbackQuery, callback_data: SettingsCall, service: GamesService, state: FSMContext):
    editor_id = await service.settings(callback_data, state=state)
    if editor_id is not None:
        await state.set_data({"setting": callback_data.pack(), "editor_id": editor_id})
        await state.set_state(SettingsInput.value)


@games_router.callback_query(RoleCall.filter())
async def role(callback: CallbackQuery, callback_data: RoleCall, service: GamesService):
    await service.role(callback_data.role)


@games_router.callback_query(CardsCall.filter())
async def cards(callback: CallbackQuery, callback_data: CardsCall, service: GamesService):
    await service.bunker_cards(callback_data)


@games_router.callback_query(HistoryCall.filter())
async def history(callback: CallbackQuery, callback_data: HistoryCall, service: GamesService):
    await service.history(callback_data)


@games_router.callback_query(PrivateGameCall.filter(F.action == "locations"))
async def spy_page(callback: CallbackQuery, callback_data: PrivateGameCall, service: GamesService):
    await service.spy_page(callback_data)


@games_router.callback_query(GameCall.filter())
@games_router.callback_query(PrivateGameCall.filter())
async def action(callback: CallbackQuery, callback_data: GameCall, service: GamesService):
    await service.action(callback_data)
