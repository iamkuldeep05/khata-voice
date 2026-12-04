from typing import Any


class ActiveSessionRegistry:
    """Tracks active VoiceSessionBridge instances for real-time HITL notifications."""

    def __init__(self) -> None:
        self._sessions: dict[str, Any] = {}

    def register(self, session_id: str, bridge: Any) -> None:
        self._sessions[session_id] = bridge

    def unregister(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)

    def get(self, session_id: str) -> Any | None:
        return self._sessions.get(session_id)

    async def notify_approval_resolution(
        self,
        session_id: str | None,
        payload: dict[str, Any],
    ) -> None:
        if not session_id:
            return
        bridge = self._sessions.get(session_id)
        if bridge is not None:
            await bridge.push_external_notification(payload)


session_registry = ActiveSessionRegistry()
