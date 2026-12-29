import httpx2
from pydantic import TypeAdapter, ValidationError

from app.core.schemas import GameAccount, GameHeartbeatResult, GameSession
from app.exception.base import CoreError
from config import settings


client = httpx2.AsyncClient(
    base_url=settings.core_url,
    headers={'platform': 'telegram'},
    timeout=10.0,
)


async def _request(method: str, path: str, response_type, **kwargs):
    try:
        response = await client.request(method, f'/games/{path}', **kwargs)
        if not response.is_success:
            raise CoreError(response.status_code)
        return TypeAdapter(response_type).validate_json(response.content)
    except httpx2.HTTPError as error:
        raise CoreError(503) from error
    except ValidationError as error:
        raise CoreError(502) from error


async def game_account(tg_id: int) -> GameAccount:
    return await _request('GET', f'account/{tg_id}', GameAccount)


async def game_heartbeat(instance: str) -> GameHeartbeatResult:
    return await _request('POST', 'heartbeat', GameHeartbeatResult, json={'instance': instance})


async def game_session_create(chat_id: int, thread_id: int, game: str, state: dict) -> GameSession:
    return await _request('POST', 'sessions', GameSession, json={
        'chat_id': chat_id, 'thread_id': thread_id, 'game': game, 'state': state,
    })


async def game_sessions() -> list[GameSession]:
    return await _request('GET', 'sessions', list[GameSession])


async def game_session(session_id: int) -> GameSession:
    return await _request('GET', f'sessions/{session_id}', GameSession)


async def game_session_update(session_id: int, version: int, state: dict) -> GameSession:
    return await _request('PUT', f'sessions/{session_id}', GameSession, json={
        'version': version, 'state': state,
    })
