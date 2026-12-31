from aiogram.filters.callback_data import CallbackData
from pydantic import field_validator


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


class CardsCall(CallbackData, prefix="cards"):
    session: int
    action: str = "open"
    page: int = 0


class SettingsCall(CallbackData, prefix="settings"):
    session: int
    revision: int
    group: str
    action: str = "show"
    key: str = ""
    tg_id: int = 0

    @field_validator("key")
    @classmethod
    def expand_key(cls, key):
        if key.startswith("c_"):
            return "category_" + key[2:]
        if key.startswith("s_"):
            return "special_" + key[2:]
        return key

    def pack(self):
        # Telegram ограничивает callback_data 64 байтами.
        key = self.key.replace("category_", "c_").replace("special_", "s_")
        compact = self.model_copy(update={"key": key})
        return super(SettingsCall, compact).pack()
