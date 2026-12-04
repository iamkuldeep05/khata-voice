from fastapi import APIRouter, WebSocket

from app.agent.live_session import VoiceSessionBridge
from app.core.config import get_settings

router = APIRouter()


@router.websocket("/ws/voice/{session_id}")
async def voice_websocket(websocket: WebSocket, session_id: str) -> None:
    """Bidirectional WebSocket endpoint bridging browser audio and Gemini Live."""
    await websocket.accept()
    settings = get_settings()
    bridge = VoiceSessionBridge(
        websocket=websocket,
        session_id=session_id,
        settings=settings,
    )
    await bridge.run()
