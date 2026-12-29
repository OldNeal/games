from pydantic import BaseModel


class GameAccount(BaseModel):
    id: int


class GameHeartbeatResult(BaseModel):
    previous: int | None


class GameSession(BaseModel):
    id: int
    chat_id: int
    thread_id: int
    game: str
    version: int
    state: dict
