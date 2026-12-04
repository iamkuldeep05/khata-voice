import asyncio
import json
import time
from typing import Any, Callable

from fastapi import WebSocket, WebSocketDisconnect
from google import genai
from google.genai import types

from app.agent.prompts import SYSTEM_INSTRUCTION
from app.core.config import Settings
from app.core.logging import get_logger

logger = get_logger(__name__)

INPUT_AUDIO_MIME_TYPE = "audio/pcm;rate=16000"


def build_live_config(settings: Settings) -> types.LiveConnectConfig:
    """Build Gemini Live configuration preserving existing project voice and model defaults."""
    return types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        system_instruction=SYSTEM_INSTRUCTION,
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name=settings.gemini_voice
                )
            )
        ),
    )


def create_genai_client(settings: Settings) -> genai.Client:
    """Create a Vertex AI Google Gen AI client using Application Default Credentials."""
    return genai.Client(
        vertexai=settings.google_genai_use_vertexai,
        project=settings.google_cloud_project,
        location=settings.google_cloud_location,
    )


class VoiceSessionBridge:
    """Bridges a single browser WebSocket connection with an isolated Gemini Live session."""

    def __init__(
        self,
        websocket: WebSocket,
        session_id: str,
        settings: Settings,
        client_factory: Callable[[Settings], Any] | None = None,
    ) -> None:
        self.websocket = websocket
        self.session_id = session_id
        self.settings = settings
        self.client_factory = client_factory or create_genai_client
        self._stop_event = asyncio.Event()
        self._ws_send_lock = asyncio.Lock()

        self._turn_index = 1
        self._turn_anchor_ts: float | None = None
        self._first_audio_sent = False

    async def send_json(self, payload: dict[str, Any]) -> None:
        """Send a JSON control/transcript frame safely across concurrent tasks."""
        if self._stop_event.is_set():
            return
        async with self._ws_send_lock:
            await self.websocket.send_text(json.dumps(payload, ensure_ascii=False))

    async def send_audio(self, pcm_bytes: bytes) -> None:
        """Send a 24 kHz PCM binary frame safely across concurrent tasks."""
        if self._stop_event.is_set() or not pcm_bytes:
            return
        async with self._ws_send_lock:
            await self.websocket.send_bytes(pcm_bytes)

    def _mark_turn_anchor(self) -> None:
        if self._turn_anchor_ts is None:
            self._turn_anchor_ts = time.perf_counter()

    def _reset_turn_state(self, advance_turn: bool = True) -> None:
        if advance_turn:
            self._turn_index += 1
        self._turn_anchor_ts = None
        self._first_audio_sent = False

    async def run(self) -> None:
        """Connect to Gemini Live and run bidirectional uplink/downlink pumps."""
        await self.send_json(
            {
                "type": "session_status",
                "session_id": self.session_id,
                "status": "connecting",
                "detail": "Connecting to Gemini Live...",
            }
        )

        client = self.client_factory(self.settings)
        config = build_live_config(self.settings)

        try:
            async with client.aio.live.connect(
                model=self.settings.gemini_live_model,
                config=config,
            ) as live_session:
                await self.send_json(
                    {
                        "type": "session_status",
                        "session_id": self.session_id,
                        "status": "connected",
                        "model": self.settings.gemini_live_model,
                        "voice": self.settings.gemini_voice,
                    }
                )
                logger.info(
                    "Voice session connected",
                    extra={"extra_fields": {"session_id": self.session_id}},
                )

                uplink_task = asyncio.create_task(
                    self._uplink_loop(live_session),
                    name=f"ws-uplink-{self.session_id}",
                )
                downlink_task = asyncio.create_task(
                    self._downlink_loop(live_session),
                    name=f"ws-downlink-{self.session_id}",
                )

                done, pending = await asyncio.wait(
                    {uplink_task, downlink_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                self._stop_event.set()

                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)

                for task in done:
                    exc = task.exception()
                    if exc and not isinstance(exc, (WebSocketDisconnect, asyncio.CancelledError)):
                        raise exc

        except WebSocketDisconnect:
            logger.info(
                "WebSocket disconnected",
                extra={"extra_fields": {"session_id": self.session_id}},
            )
        except Exception as exc:
            logger.exception(
                "Voice session error",
                extra={"extra_fields": {"session_id": self.session_id}},
            )
            try:
                await self.send_json(
                    {
                        "type": "error",
                        "code": "VOICE_SESSION_ERROR",
                        "message": str(exc),
                    }
                )
                await self.send_json(
                    {
                        "type": "session_status",
                        "session_id": self.session_id,
                        "status": "error",
                        "detail": str(exc),
                    }
                )
            except Exception:
                pass
        finally:
            self._stop_event.set()
            logger.info(
                "Voice session closed",
                extra={"extra_fields": {"session_id": self.session_id}},
            )

    async def _uplink_loop(self, live_session: Any) -> None:
        """Read browser PCM/control frames and forward them to Gemini Live."""
        while not self._stop_event.is_set():
            message = await self.websocket.receive()
            msg_type = message.get("type")

            if msg_type == "websocket.disconnect":
                self._stop_event.set()
                break

            raw_bytes = message.get("bytes")
            if raw_bytes is not None:
                if raw_bytes:
                    await live_session.send_realtime_input(
                        audio=types.Blob(data=raw_bytes, mime_type=INPUT_AUDIO_MIME_TYPE)
                    )
                continue

            raw_text = message.get("text")
            if raw_text is not None:
                await self._handle_client_text(live_session, raw_text)

    async def _handle_client_text(self, live_session: Any, raw_text: str) -> None:
        try:
            payload = json.loads(raw_text)
        except json.JSONDecodeError:
            await self.send_json(
                {
                    "type": "error",
                    "code": "INVALID_JSON",
                    "message": "Client control frame must be valid JSON.",
                }
            )
            return

        event_type = payload.get("type")
        if event_type == "ping":
            await self.send_json({"type": "pong", "ts": payload.get("ts")})
        elif event_type == "audio_stream_end":
            self._mark_turn_anchor()
            await live_session.send_realtime_input(audio_stream_end=True)
        elif event_type == "text_input":
            text = (payload.get("text") or "").strip()
            if text:
                self._turn_anchor_ts = time.perf_counter()
                self._first_audio_sent = False
                await live_session.send_realtime_input(text=text)
        elif event_type == "stop":
            self._stop_event.set()

    async def _downlink_loop(self, live_session: Any) -> None:
        """Continuously receive Gemini Live turns and forward audio/transcripts/events."""
        while not self._stop_event.is_set():
            received_any = False
            async for server_msg in live_session.receive():
                received_any = True
                if self._stop_event.is_set():
                    break
                await self._handle_server_message(server_msg)

            if not received_any:
                break

    async def _handle_server_message(self, server_msg: Any) -> None:
        content = getattr(server_msg, "server_content", None)

        if content:
            input_tx = getattr(content, "input_transcription", None)
            if input_tx and (input_tx.text or input_tx.finished):
                if input_tx.finished:
                    self._mark_turn_anchor()
                await self.send_json(
                    {
                        "type": "input_transcript",
                        "text": input_tx.text or "",
                        "finished": bool(input_tx.finished),
                    }
                )

            if getattr(content, "interrupted", False):
                self._first_audio_sent = False
                self._turn_anchor_ts = None
                await self.send_json(
                    {
                        "type": "interrupted",
                        "reason": "user_barge_in",
                    }
                )

        audio_bytes = getattr(server_msg, "data", None)
        if audio_bytes:
            if not self._first_audio_sent and self._turn_anchor_ts is not None:
                latency_ms = round((time.perf_counter() - self._turn_anchor_ts) * 1000.0, 1)
                self._first_audio_sent = True
                await self.send_json(
                    {
                        "type": "latency",
                        "turn_index": self._turn_index,
                        "first_audio_ms": latency_ms,
                    }
                )
            else:
                self._first_audio_sent = True
            await self.send_audio(audio_bytes)

        if content:
            output_tx = getattr(content, "output_transcription", None)
            if output_tx and (output_tx.text or output_tx.finished):
                await self.send_json(
                    {
                        "type": "output_transcript",
                        "text": output_tx.text or "",
                        "finished": bool(output_tx.finished),
                    }
                )

            if getattr(content, "turn_complete", False):
                await self.send_json(
                    {
                        "type": "turn_complete",
                        "turn_index": self._turn_index,
                    }
                )
                self._reset_turn_state(advance_turn=True)
