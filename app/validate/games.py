from app.core.schemas import GameSession


class PartySession(GameSession):
    @property
    def players(self) -> list[int]:
        return [int(uid) for uid, player in self.state["players"].items() if player["alive"]]

    @property
    def participants(self) -> list[int]:
        if self.game == "bunker" and self.state["config"]["exiles_vote"]:
            return [int(uid) for uid, player in self.state["players"].items() if not player.get("left")]
        return self.players
