from aiogram.filters.callback_data import CallbackData


class GameCall(CallbackData, prefix="game"):
    action: str
    session: int
    phase: int
    target: int = 0


class PrivateGameCall(GameCall, prefix="pg"):
    tg_id: int


class RoleCall(CallbackData, prefix="role"):
    role: str


class HistoryCall(CallbackData, prefix="history"):
    session: int
    page: int = -1


class SettingsCall(CallbackData, prefix="settings"):
    session: int
    revision: int
    group: str
    action: str = "show"
    key: str = ""
    tg_id: int = 0
