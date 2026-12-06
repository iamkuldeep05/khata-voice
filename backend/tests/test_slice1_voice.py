import asyncio
import json
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.auth import AuthUser, create_access_token
from app.core.config import get_settings
from app.main import app
from app.schemas.common import UserRole


def _test_ws_token() -> str:
    settings = get_settings()
    return create_access_token(
        AuthUser(
            user_id="user_staff_1",
            username="staff",
            name="Vikram Kumar",
            role=UserRole.OPERATOR,
            store_id=settings.default_store_id,
        ),
        settings,
    )


class FakeLiveSession:
    """In-memory mock of google-genai AsyncSession for Slice 1 WebSocket tests."""

    def __init__(self, turns: list[list[SimpleNamespace]]) -> None:
        self._turns = list(turns)
        self.received_audio: list[bytes] = []
        self.received_texts: list[str] = []
        self.audio_stream_ends: int = 0

    async def __aenter__(self) -> "FakeLiveSession":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def send_realtime_input(
        self,
        *,
        audio=None,
        audio_stream_end=None,
        text=None,
        **kwargs,
    ) -> None:
        if audio is not None:
            self.received_audio.append(audio.data)
        if audio_stream_end:
            self.audio_stream_ends += 1
        if text:
            self.received_texts.append(text)

    async def receive(self):
        if not self._turns:
            await asyncio.sleep(5.0)
            return
        turn_messages = self._turns.pop(0)
        for msg in turn_messages:
            await asyncio.sleep(0.005)
            yield msg


class FakeDoc:
    def set(self, *args, **kwargs):
        pass

    def update(self, *args, **kwargs):
        pass


class FakeDb:
    def collection(self, name: str):
        return SimpleNamespace(document=lambda doc_id: FakeDoc())


class FakeClient:
    def __init__(self, session: FakeLiveSession) -> None:
        self._session = session
        self.aio = SimpleNamespace(live=SimpleNamespace(connect=self._connect))

    def _connect(self, model: str, config) -> FakeLiveSession:
        return self._session


class FailingLiveSession:
    async def __aenter__(self):
        raise RuntimeError("Upstream Gemini connection refused")

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None


def test_health_endpoint() -> None:
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["service"] == "khata-voice"
    assert body["model"] == "gemini-3.8-live"
    assert body["voice"] == "Aoede"


def test_build_live_config_stabilizes_voice() -> None:
    from app.agent.live_session import build_live_config

    cfg = build_live_config(get_settings())
    assert cfg.temperature == 0.4
    assert cfg.enable_affective_dialog is False
    assert cfg.speech_config.voice_config.prebuilt_voice_config.voice_name == "Aoede"
    assert cfg.realtime_input_config.automatic_activity_detection.silence_duration_ms == 500


def test_ws_rejects_unauthenticated_connection() -> None:
    client = TestClient(app)
    try:
        with client.websocket_connect("/ws/voice/no-auth-session"):
            raise AssertionError("Expected unauthenticated WebSocket to be rejected")
    except WebSocketDisconnect as exc:
        assert exc.code == 4401


def test_ws_bidirectional_multi_turn_and_interruption() -> None:
    fake_turns = [
        [
            SimpleNamespace(
                data=None,
                server_content=SimpleNamespace(
                    input_transcription=SimpleNamespace(text="Ramesh ka 500 likho", finished=True),
                    output_transcription=None,
                    interrupted=False,
                    turn_complete=False,
                ),
            ),
            SimpleNamespace(
                data=b"\x01\x00\x02\x00",
                server_content=SimpleNamespace(
                    input_transcription=None,
                    output_transcription=SimpleNamespace(text="Ji, Ramesh ke 500", finished=False),
                    interrupted=False,
                    turn_complete=False,
                ),
            ),
            SimpleNamespace(
                data=None,
                server_content=SimpleNamespace(
                    input_transcription=None,
                    output_transcription=None,
                    interrupted=True,
                    turn_complete=True,
                ),
            ),
        ],
        [
            SimpleNamespace(
                data=b"\x03\x00\x04\x00",
                server_content=SimpleNamespace(
                    input_transcription=SimpleNamespace(text="Nahi 800 kar do", finished=True),
                    output_transcription=SimpleNamespace(text="Theek hai, 800 kar diya.", finished=True),
                    interrupted=False,
                    turn_complete=True,
                ),
            ),
        ],
    ]
    fake_session = FakeLiveSession(fake_turns)

    with (
        patch("app.agent.live_session.create_genai_client", return_value=FakeClient(fake_session)),
        patch("app.agent.live_session.get_firestore_client", return_value=FakeDb()),
    ):
        client = TestClient(app)
        with client.websocket_connect(f"/ws/voice/test-session-1?token={_test_ws_token()}") as ws:
            connecting = json.loads(ws.receive_text())
            assert connecting["type"] == "session_status"
            assert connecting["status"] == "connecting"

            connected = json.loads(ws.receive_text())
            assert connected["type"] == "session_status"
            assert connected["status"] == "connected"

            ws.send_bytes(b"\x10\x00\x20\x00")
            ws.send_text(json.dumps({"type": "audio_stream_end"}))
            ws.send_text(json.dumps({"type": "text_input", "text": "Nahi 800 kar do"}))
            ws.send_text(json.dumps({"type": "ping", "ts": 12345}))

            events: list[dict] = []
            audio_chunks: list[bytes] = []

            # Collect events until turn 2 completes and pong arrives
            while len([e for e in events if e["type"] == "turn_complete"]) < 2 or not any(
                e["type"] == "pong" for e in events
            ):
                msg = ws.receive()
                if msg.get("text") is not None:
                    events.append(json.loads(msg["text"]))
                elif msg.get("bytes") is not None:
                    audio_chunks.append(msg["bytes"])

            event_types = [e["type"] for e in events]
            assert "input_transcript" in event_types
            assert "latency" in event_types
            assert "output_transcript" in event_types
            assert "interrupted" in event_types
            assert event_types.count("turn_complete") == 2
            assert "pong" in event_types
            assert audio_chunks == [b"\x01\x00\x02\x00", b"\x03\x00\x04\x00"]
            assert fake_session.received_audio == [b"\x10\x00\x20\x00"]
            assert fake_session.audio_stream_ends == 1
            assert fake_session.received_texts == ["Nahi 800 kar do"]

            ws.send_text(json.dumps({"type": "stop"}))
            import time
            time.sleep(0.05)


def test_ws_upstream_error_emits_error_and_status() -> None:
    failing_client = SimpleNamespace(
        aio=SimpleNamespace(live=SimpleNamespace(connect=lambda **kwargs: FailingLiveSession()))
    )
    with (
        patch("app.agent.live_session.create_genai_client", return_value=failing_client),
        patch("app.agent.live_session.get_firestore_client", return_value=FakeDb()),
    ):
        client = TestClient(app)
        with client.websocket_connect(f"/ws/voice/test-session-err?token={_test_ws_token()}") as ws:
            msg1 = json.loads(ws.receive_text())
            assert msg1["status"] == "connecting"

            err = json.loads(ws.receive_text())
            assert err["type"] == "error"
            assert err["code"] == "VOICE_SESSION_ERROR"

            status = json.loads(ws.receive_text())
            assert status["type"] == "session_status"
            assert status["status"] == "error"
