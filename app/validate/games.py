from app.core.schemas import GameSession


class MafiaSession(GameSession):
    @property
    def players(self) -> list[int]:
        return [int(uid) for uid, player in self.state["players"].items() if player["alive"]]
