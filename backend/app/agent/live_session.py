import asyncio
import json
import time
from datetime import datetime, timezone
from typing import Any, Callable

from fastapi import WebSocket, WebSocketDisconnect
from google import genai
from google.cloud import firestore
from google.genai import types

from app.agent.prompts import SYSTEM_INSTRUCTION
from app.agent.session_registry import session_registry
from app.agent.tools import TOOL_DECLARATIONS, ToolExecutor, record_turn_metric
from app.core.config import Settings
from app.core.firestore import get_firestore_client
from app.core.logging import get_logger
from app.schemas.common import DEFAULT_STORE_ID

logger = get_logger(__name__)

INPUT_AUDIO_MIME_TYPE = "audio/pcm;rate=16000"


def build_live_config(settings: Settings) -> types.LiveConnectConfig:
    """Build Gemini Live configuration with stabilized voice and controlled 10-tool function calling."""
    return types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        temperature=0.4,
        enable_affective_dialog=False,
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        system_instruction=SYSTEM_INSTRUCTION,
        tools=[types.Tool(function_declarations=TOOL_DECLARATIONS)],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name=settings.gemini_voice
                )
            )
        ),
        realtime_input_config=types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(
                silence_duration_ms=500,
                prefix_padding_ms=150,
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
        store_id: str = DEFAULT_STORE_ID,
        client_factory: Callable[[Settings], Any] | None = None,
        db_factory: Callable[[], firestore.Client] | None = None,
    ) -> None:
        self.websocket = websocket
        self.session_id = session_id
        self.settings = settings
        self.store_id = store_id
        self.client_factory = client_factory or create_genai_client
        self.db_factory = db_factory or get_firestore_client
        self._stop_event = asyncio.Event()
        self._ws_send_lock = asyncio.Lock()

        self._live_session: Any | None = None
        self._db: firestore.Client | None = None
        self._tool_executor: ToolExecutor | None = None
        self._canceled_tool_ids: set[str] = set()

        self._turn_index = 1
        self._turn_anchor_ts: float | None = None
        self._first_audio_sent = False
        self._last_first_audio_ms: float | None = None
        self._last_tool_latency_ms: float | None = None
        self._turn_interrupted = False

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

    async def push_external_notification(self, payload: dict[str, Any]) -> None:
        """Push an out-of-band approval resolution to the client UI and active Gemini Live turn."""
        await self.send_json(payload)
        if self._live_session is not None and payload.get("spoken_notice"):
            try:
                await self._live_session.send_realtime_input(
                    text=f"[SYSTEM NOTICE FOR SHOPKEEPER] {payload['spoken_notice']}"
                )
            except Exception:
                logger.debug("Unable to push spoken approval notice to closed Gemini session")

    def _mark_turn_anchor(self) -> None:
        if self._turn_anchor_ts is None:
            self._turn_anchor_ts = time.perf_counter()

    def _reset_turn_state(self, advance_turn: bool = True) -> None:
        if advance_turn:
            self._turn_index += 1
        self._turn_anchor_ts = None
        self._first_audio_sent = False
        self._last_first_audio_ms = None
        self._last_tool_latency_ms = None
        self._turn_interrupted = False

    def _ensure_session_doc(self) -> None:
        if self._db is None:
            return
        try:
            self._db.collection("sessions").document(self.session_id).set(
                {
                    "session_id": self.session_id,
                    "store_id": self.store_id,
                    "operator_user_id": "user_staff_1",
                    "status": "ACTIVE",
                    "active_pending_id": None,
                    "last_committed_tx_id": None,
                    "started_at": datetime.now(timezone.utc),
                    "ended_at": None,
                }
            )
        except Exception:
            logger.warning("Failed to persist session start in Firestore")

    def _close_session_doc(self) -> None:
        if self._db is None:
            return
        try:
            self._db.collection("sessions").document(self.session_id).update(
                {"status": "CLOSED", "ended_at": datetime.now(timezone.utc)}
            )
        except Exception:
            pass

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

        try:
            self._db = self.db_factory()
            self._tool_executor = ToolExecutor(
                db=self._db,
                store_id=self.store_id,
                session_id=self.session_id,
            )
            self._ensure_session_doc()
        except Exception as exc:
            logger.warning("Firestore unavailable at session start: %s", exc)

        client = self.client_factory(self.settings)
        config = build_live_config(self.settings)
        session_registry.register(self.session_id, self)

        try:
            async with client.aio.live.connect(
                model=self.settings.gemini_live_model,
                config=config,
            ) as live_session:
                self._live_session = live_session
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
                    if task.cancelled():
                        continue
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
            self._live_session = None
            session_registry.unregister(self.session_id)
            self._close_session_doc()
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
        """Continuously receive Gemini Live turns and forward audio/transcripts/tool events."""
        while not self._stop_event.is_set():
            received_any = False
            async for server_msg in live_session.receive():
                received_any = True
                if self._stop_event.is_set():
                    break
                await self._handle_server_message(live_session, server_msg)

            if not received_any:
                break

    async def _handle_server_message(self, live_session: Any, server_msg: Any) -> None:
        cancellation = getattr(server_msg, "tool_call_cancellation", None)
        if cancellation and getattr(cancellation, "ids", None):
            for cid in cancellation.ids:
                self._canceled_tool_ids.add(cid)
                if self._tool_executor:
                    self._tool_executor.record_cancellation(cid)
                await self.send_json(
                    {
                        "type": "tool_event",
                        "tool": "unknown",
                        "status": "canceled",
                        "payload": {"tool_call_id": cid},
                    }
                )

        tool_call = getattr(server_msg, "tool_call", None)
        if tool_call and getattr(tool_call, "function_calls", None):
            await self._handle_tool_calls(live_session, tool_call.function_calls)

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
                self._turn_interrupted = True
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
                self._last_first_audio_ms = latency_ms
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
                if self._db is not None and self._last_first_audio_ms is not None:
                    try:
                        await asyncio.to_thread(
                            record_turn_metric,
                            self._db,
                            store_id=self.store_id,
                            session_id=self.session_id,
                            turn_index=self._turn_index,
                            first_audio_latency_ms=self._last_first_audio_ms,
                            tool_latency_ms=self._last_tool_latency_ms,
                            interrupted=self._turn_interrupted,
                        )
                    except Exception:
                        pass
                await self.send_json(
                    {
                        "type": "turn_complete",
                        "turn_index": self._turn_index,
                    }
                )
                self._reset_turn_state(advance_turn=True)

    async def _handle_tool_calls(self, live_session: Any, function_calls: list[Any]) -> None:
        if self._tool_executor is None:
            return

        function_responses: list[types.FunctionResponse] = []
        for fc in function_calls:
            call_id = getattr(fc, "id", None)
            name = getattr(fc, "name", "")
            args = dict(getattr(fc, "args", None) or {})

            if call_id and call_id in self._canceled_tool_ids:
                self._canceled_tool_ids.discard(call_id)
                continue

            await self.send_json(
                {
                    "type": "tool_event",
                    "tool": name,
                    "status": "started",
                    "payload": args,
                }
            )

            result, latency_ms = await asyncio.to_thread(
                self._tool_executor.execute, name, args
            )
            self._last_tool_latency_ms = latency_ms

            if call_id and call_id in self._canceled_tool_ids:
                self._canceled_tool_ids.discard(call_id)
                # Note: If execute_transaction/undo_transaction already committed in the thread,
                # it is NOT silently rolled back; status remains authoritative in Firestore.
                continue

            await self.send_json(
                {
                    "type": "tool_event",
                    "tool": name,
                    "status": "completed" if result.get("ok") else "error",
                    "payload": result,
                }
            )

            if name == "prepare_transaction" and result.get("ok") and result.get("pending_tx"):
                await self.send_json(
                    {
                        "type": "pending_tx",
                        "pending_tx": result["pending_tx"],
                    }
                )
            elif name == "confirm_transaction" and result.get("ok"):
                await self.send_json(
                    {
                        "type": "pending_tx_status",
                        "pending_id": result.get("pending_id"),
                        "version": result.get("version"),
                        "status": result.get("status"),
                    }
                )
            elif name in {"execute_transaction", "undo_transaction", "request_approval", "send_whatsapp_hisaab"} and result.get("ok"):
                if name == "send_whatsapp_hisaab":
                    await self.send_json(
                        {
                            "type": "whatsapp_notice",
                            "message": result.get("display_message")
                            or f"Sent to {result.get('customer_name')} on WhatsApp successfully",
                            "customer_name": result.get("customer_name"),
                            "sent_to": result.get("sent_to"),
                        }
                    )
                await self.send_json({"type": "state_sync", "scope": "all"})

            function_responses.append(
                types.FunctionResponse(
                    id=call_id,
                    name=name,
                    response=result,
                )
            )

        if function_responses:
            await live_session.send_tool_response(function_responses=function_responses)
