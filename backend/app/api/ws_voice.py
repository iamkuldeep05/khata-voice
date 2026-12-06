from fastapi import APIRouter, WebSocket

from app.agent.live_session import VoiceSessionBridge
from app.core.auth import verify_access_token
from app.core.config import get_settings

router = APIRouter()


@router.websocket("/ws/voice/{session_id}")
async def voice_websocket(websocket: WebSocket, session_id: str) -> None:
    """Authenticated bidirectional WebSocket endpoint bridging browser audio and Gemini Live."""
    settings = get_settings()

    token = websocket.query_params.get("token")
    if not token:
        auth_header = websocket.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()

    user = verify_access_token(token, settings) if token else None
    if user is None:
        await websocket.close(code=4401, reason="Authentication required")
        return

    await websocket.accept()
    bridge = VoiceSessionBridge(
        websocket=websocket,
        session_id=session_id,
        settings=settings,
        store_id=user.store_id,
    )
    await bridge.run()
