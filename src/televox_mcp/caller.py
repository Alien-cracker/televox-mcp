"""Telegram P2P voice calling and real-time two-way AI conversation engine."""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pytgcalls import PyTgCalls
from pytgcalls.exceptions import (
    CallBusy,
    CallDeclined,
    CallDiscarded,
    TimedOutAnswer,
)
from pytgcalls.pytgcalls_session import PyTgCallsSession
from pytgcalls.types import (
    CallConfig,
    ChatUpdate,
    Device,
    Direction,
    MediaStream,
    RecordStream,
    StreamEnded,
    StreamFrames,
    Update,
)
from pytgcalls.types.raw import AudioParameters
from telethon import TelegramClient

from .audio.capture import (
    INCOMING_CHANNELS,
    INCOMING_SAMPLE_RATE,
    INCOMING_SAMPLE_WIDTH,
)
from .audio.detector import SpeechTurnDetector
from .audio.playback import build_call_audio, probe_duration
from .config import Settings
from .providers.gemini import GeminiClient
from .providers.kokoro import synthesize_call_audio_sync
from .providers.whisper import WhisperTranscriber

logger = logging.getLogger(__name__)

CallStatus = Literal["answered", "no_answer", "declined", "busy", "error"]
CallLifecycleState = Literal[
    "idle",
    "connecting",
    "playing_opening",
    "listening",
    "ai_responding",
    "ending",
    "error",
]

_PLAYBACK_SLACK = 30.0
_SETUP_SLACK = 60.0
_POST_PLAYBACK_ECHO_GUARD_S = 0.35
_MAX_PENDING_SEGMENTS = 16


@dataclass
class CallResult:
    status: CallStatus
    detail: str | None = None
    text_sent: bool = False


class SessionNotAuthorizedError(Exception):
    """The Telegram session file is missing or not logged in."""


class TelegramCaller:
    """Manages Telegram P2P calls, two-way Gemini voice turns, and text messages."""

    def __init__(
        self,
        settings: Settings,
        *,
        transcriber: WhisperTranscriber | None = None,
        gemini: GeminiClient | None = None,
    ) -> None:
        self._settings = settings
        self._client: TelegramClient | None = None
        self._calls: PyTgCalls | None = None

        self._transcriber = transcriber or WhisperTranscriber(
            model_size=settings.whisper_model,
            language=settings.whisper_language,
        )
        self._gemini = gemini or GeminiClient(
            api_key=settings.gemini_api_key,
            models=settings.gemini_models,
            timeout=settings.gemini_timeout,
            system_prompt=settings.gemini_system_prompt,
        )

        # StreamEnded and LEFT_CALL represent distinct lifecycle events.
        self._stream_over: dict[int, asyncio.Event] = {}
        self._call_ended: dict[int, asyncio.Event] = {}

        # Per-call incoming audio capture & two-way conversation state.
        self._listening_calls: set[int] = set()
        self._turn_active: set[int] = set()
        self._detectors: dict[int, SpeechTurnDetector] = {}
        self._segment_queues: dict[int, asyncio.Queue[bytes | None]] = {}
        self._worker_tasks: dict[int, asyncio.Task[None]] = {}
        self._frame_counts: dict[int, int] = {}
        self._conversations: dict[int, list[dict[str, Any]]] = {}
        self._opening_texts: dict[int, str] = {}
        self._custom_prompts: dict[int, str | None] = {}
        self._turn_counts: dict[int, int] = {}

        # Observable live call status (for `get_call_status` / `end_call`).
        self._state: CallLifecycleState = "idle"
        self._active_user_id: int | None = None
        self._call_started_at: float | None = None
        self._last_transcript: str = ""
        self._last_ai_reply: str = ""
        self._last_error: str = ""
        self._bg_call_task: asyncio.Task[CallResult] | None = None

        self._lock = asyncio.Lock()
        self._connect_lock = asyncio.Lock()

    def get_status(self) -> dict[str, Any]:
        """Return a structured snapshot of the current/most recent call state."""
        uid = self._active_user_id
        in_call = uid is not None and self._state in (
            "connecting",
            "playing_opening",
            "listening",
            "ai_responding",
            "ending",
        )
        duration_s = (
            round(time.monotonic() - self._call_started_at, 2)
            if in_call and self._call_started_at is not None
            else 0.0
        )
        mode = (
            "two_way_gemini"
            if self._gemini.configured
            else "transcribe_only"
        )
        return {
            "state": self._state,
            "in_call": in_call,
            "incoming_capture_active": uid is not None and uid in self._listening_calls,
            "frames_received": self._frame_counts.get(uid, 0) if uid is not None else 0,
            "turns_completed": self._turn_counts.get(uid, 0) if uid is not None else 0,
            "history_messages": len(self._conversations.get(uid, [])) if uid is not None else 0,
            "mode": mode if in_call else "none",
            "duration_seconds": duration_s,
            "last_transcript": self._last_transcript,
            "last_ai_reply": self._last_ai_reply,
            "last_error": self._last_error,
        }

    async def start_call_background(
        self,
        audio: Path,
        repeat: int,
        *,
        text: str | None = None,
        opening_text: str | None = None,
        system_prompt: str | None = None,
    ) -> dict[str, Any]:
        """Launch a two-way voice call in the background and return immediately."""
        if self._lock.locked() or (
            self._bg_call_task is not None and not self._bg_call_task.done()
        ):
            status = self.get_status()
            status["already_in_call"] = True
            return status

        self._last_error = ""
        self._last_transcript = ""
        self._last_ai_reply = ""
        self._state = "connecting"
        self._active_user_id = self._settings.target_user_id
        self._call_started_at = time.monotonic()

        self._bg_call_task = asyncio.create_task(
            self.call_and_play(
                audio,
                repeat=repeat,
                text=text,
                opening_text=opening_text,
                system_prompt=system_prompt,
            ),
            name=f"televox-bg-call-{self._settings.target_user_id}",
        )
        status = self.get_status()
        status["already_in_call"] = False
        return status

    async def end_active_call(self) -> dict[str, Any]:
        """Signal the active call to end, clean up workers, and hang up."""
        uid = self._active_user_id or self._settings.target_user_id
        had_call = uid in self._call_ended or (
            self._bg_call_task is not None and not self._bg_call_task.done()
        )
        if not had_call:
            status = self.get_status()
            status["ended"] = False
            status["detail"] = "no active call"
            return status

        self._state = "ending"
        call_event = self._call_ended.get(uid)
        if call_event is not None:
            call_event.set()

        await self._stop_incoming_capture(uid)
        await self._hangup(uid)

        if self._bg_call_task is not None and not self._bg_call_task.done():
            try:
                await asyncio.wait_for(self._bg_call_task, timeout=10.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                self._bg_call_task.cancel()
                await asyncio.gather(self._bg_call_task, return_exceptions=True)

        self._bg_call_task = None
        self._state = "idle"
        self._active_user_id = None
        self._call_started_at = None

        status = self.get_status()
        status["ended"] = True
        status["detail"] = "active call ended and cleaned up"
        return status

    async def _ensure_connected(self) -> PyTgCalls:
        async with self._connect_lock:
            return await self._ensure_connected_locked()

    async def _ensure_connected_locked(self) -> PyTgCalls:
        if self._calls is not None and self._client is not None:
            if not self._client.is_connected():
                await self._client.connect()
            return self._calls

        settings = self._settings
        client = TelegramClient(
            settings.session_path,
            settings.api_id,
            settings.api_hash,
            proxy=settings.proxy,
        )
        await client.connect()

        if not await client.is_user_authorized():
            await client.disconnect()
            raise SessionNotAuthorizedError(
                f"Telegram session at '{settings.session_path}' is not authorized. "
                "Run `televox-mcp login` once to sign in."
            )

        me = await client.get_me()
        logger.info("Connected to Telegram as user id=%s", getattr(me, "id", "?"))

        # stdout is reserved exclusively for MCP JSON-RPC.
        PyTgCallsSession.notice_displayed = True

        calls = PyTgCalls(client)
        calls.add_handler(self._on_update)
        await calls.start()

        self._client = client
        self._calls = calls
        return calls

    async def _await_or_call_ended(
        self,
        coro: Any,
        call_ended: asyncio.Event,
    ) -> tuple[bool, Any]:
        """Run a coroutine/Future unless the call ends first."""
        if call_ended.is_set():
            if hasattr(coro, "close"):
                coro.close()
            return False, None
        work_task = asyncio.ensure_future(coro)
        end_task = asyncio.create_task(call_ended.wait())
        try:
            done, _ = await asyncio.wait(
                {work_task, end_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if end_task in done and work_task not in done:
                work_task.cancel()
                await asyncio.gather(work_task, return_exceptions=True)
                return False, None
            return True, work_task.result()
        finally:
            for task in (work_task, end_task):
                if not task.done():
                    task.cancel()
            await asyncio.gather(work_task, end_task, return_exceptions=True)

    async def _play_tts_reply(
        self,
        user_id: int,
        reply_text: str,
        call_ended: asyncio.Event,
    ) -> tuple[bool, float, float]:
        """Synthesize reply via Kokoro off-loop and play into the active P2P call.

        Returns `(played_ok, kokoro_ms, playback_start_monotonic)`.
        """
        if self._calls is None or call_ended.is_set():
            return False, 0.0, 0.0

        raw_wav: Path | None = None
        call_wav: Path | None = None
        try:
            t_synth0 = time.monotonic()
            completed, synth_result = await self._await_or_call_ended(
                asyncio.to_thread(
                    synthesize_call_audio_sync,
                    self._settings,
                    reply_text,
                ),
                call_ended,
            )
            kokoro_ms = (time.monotonic() - t_synth0) * 1000.0
            if not completed or call_ended.is_set():
                return False, kokoro_ms, 0.0
            raw_wav, call_wav, duration = synth_result

            stream_finished = self._stream_over.get(user_id)
            if stream_finished is None:
                return False, kokoro_ms, 0.0
            stream_finished.clear()

            detector = self._detectors.get(user_id)
            if detector is not None:
                detector.reset()

            stream = MediaStream(
                call_wav,
                audio_flags=MediaStream.Flags.REQUIRED,
                video_flags=MediaStream.Flags.IGNORE,
            )
            playback_started_at = time.monotonic()
            logger.info(
                "KOKORO REPLY PLAYING (duration=%.2fs, synth=%.0fms)",
                duration,
                kokoro_ms,
            )
            await self._calls.play(user_id, stream)

            stream_wait = asyncio.create_task(stream_finished.wait())
            end_wait = asyncio.create_task(call_ended.wait())
            try:
                done, _ = await asyncio.wait(
                    {stream_wait, end_wait},
                    timeout=duration + _PLAYBACK_SLACK,
                    return_when=asyncio.FIRST_COMPLETED,
                )
            finally:
                for task in (stream_wait, end_wait):
                    if not task.done():
                        task.cancel()
                await asyncio.gather(stream_wait, end_wait, return_exceptions=True)

            if call_ended.is_set():
                return False, kokoro_ms, playback_started_at
            if not done:
                logger.warning("Timed out waiting for Kokoro reply playback completion")
                return False, kokoro_ms, playback_started_at

            logger.info("KOKORO REPLY PLAYBACK COMPLETED")
            try:
                await asyncio.wait_for(
                    call_ended.wait(),
                    timeout=_POST_PLAYBACK_ECHO_GUARD_S,
                )
                return False, kokoro_ms, playback_started_at
            except asyncio.TimeoutError:
                return True, kokoro_ms, playback_started_at
        except Exception as exc:
            self._last_error = f"TTS/playback error: {type(exc).__name__}"
            logger.exception("Failed to synthesize or play Kokoro reply: %s", type(exc).__name__)
            return False, 0.0, 0.0
        finally:
            if raw_wav is not None:
                raw_wav.unlink(missing_ok=True)
            if call_wav is not None:
                call_wav.unlink(missing_ok=True)

    @staticmethod
    def _drain_pending_segments(queue: asyncio.Queue[bytes | None]) -> None:
        """Drop stale speech segments accumulated while a turn was executing."""
        while True:
            try:
                item = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            queue.task_done()
            if item is None:
                try:
                    queue.put_nowait(None)
                except asyncio.QueueFull:
                    pass
                return

    async def _start_incoming_capture(
        self,
        user_id: int,
        *,
        opening_text: str | None = None,
        system_prompt: str | None = None,
    ) -> None:
        """Enable P2P incoming PCM recording and start background conversation worker."""
        assert self._calls is not None
        await self._transcriber.ensure_loaded()

        self._detectors[user_id] = SpeechTurnDetector(self._settings.vad)
        self._conversations[user_id] = []
        self._opening_texts[user_id] = opening_text or ""
        self._custom_prompts[user_id] = system_prompt
        self._turn_counts[user_id] = 0
        self._turn_active.discard(user_id)

        queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=_MAX_PENDING_SEGMENTS)
        self._segment_queues[user_id] = queue
        self._frame_counts[user_id] = 0
        self._worker_tasks[user_id] = asyncio.create_task(
            self._conversation_worker(user_id, queue),
            name=f"televox-convo-{user_id}",
        )
        self._listening_calls.add(user_id)
        self._state = "listening"

        await self._calls.record(
            user_id,
            RecordStream(
                audio=True,
                audio_parameters=AudioParameters(
                    bitrate=INCOMING_SAMPLE_RATE,
                    channels=INCOMING_CHANNELS,
                ),
            ),
        )
        mode = (
            "two-way Gemini voice"
            if self._gemini.configured
            else "transcribe-only (no Gemini API key)"
        )
        logger.info(
            "Incoming audio capture enabled (%d Hz, mono, s16le; mode=%s)",
            INCOMING_SAMPLE_RATE,
            mode,
        )

    def _enqueue_segment(self, chat_id: int, pcm_bytes: bytes) -> None:
        duration_s = len(pcm_bytes) / (
            INCOMING_SAMPLE_RATE * INCOMING_CHANNELS * INCOMING_SAMPLE_WIDTH
        )
        logger.info(
            "SPEECH SEGMENT COMPLETED (duration=%.2fs, bytes=%d)",
            duration_s,
            len(pcm_bytes),
        )
        queue = self._segment_queues.get(chat_id)
        if queue is None:
            return
        try:
            queue.put_nowait(pcm_bytes)
        except asyncio.QueueFull:
            logger.warning("Transcription queue full; dropping oldest segment")
            try:
                queue.get_nowait()
                queue.put_nowait(pcm_bytes)
            except (asyncio.QueueEmpty, asyncio.QueueFull):
                pass

    async def _conversation_worker(
        self,
        user_id: int,
        queue: asyncio.Queue[bytes | None],
    ) -> None:
        while True:
            segment = await queue.get()
            if segment is None:
                queue.task_done()
                return

            call_ended = self._call_ended.get(user_id)
            try:
                if call_ended is None or call_ended.is_set():
                    return

                t_turn0 = time.monotonic()
                t_whisper0 = t_turn0
                text, avg_logprob, no_speech_prob = await asyncio.to_thread(
                    self._transcriber.transcribe_pcm_sync, segment
                )
                whisper_ms = (time.monotonic() - t_whisper0) * 1000.0
                if not text:
                    logger.info("WHISPER TRANSCRIPT: (empty / no speech detected)")
                    continue
                if not self._transcriber.is_confident(text, avg_logprob, no_speech_prob):
                    logger.info(
                        "WHISPER TRANSCRIPT (low confidence, avg_logprob=%.2f, no_speech=%.2f): %s",
                        avg_logprob,
                        no_speech_prob,
                        text,
                    )
                    continue

                self._last_transcript = text
                logger.info("WHISPER TRANSCRIPT (%.0fms): %s", whisper_ms, text)

                if call_ended.is_set() or not self._gemini.configured:
                    continue

                self._turn_active.add(user_id)
                self._state = "ai_responding"
                try:
                    history = self._conversations.setdefault(user_id, [])
                    t_gemini0 = time.monotonic()
                    completed, reply_text = await self._await_or_call_ended(
                        self._gemini.generate_reply(
                            text,
                            history,
                            opening_text=self._opening_texts.get(user_id, ""),
                            custom_prompt=self._custom_prompts.get(user_id),
                        ),
                        call_ended,
                    )
                    gemini_ms = (time.monotonic() - t_gemini0) * 1000.0
                    if not completed or call_ended.is_set() or not reply_text:
                        continue

                    self._last_ai_reply = reply_text
                    played, kokoro_ms, playback_started_at = await self._play_tts_reply(
                        user_id, reply_text, call_ended
                    )
                    if played:
                        first_audio_ms = (playback_started_at - t_turn0) * 1000.0
                        total_turn_ms = (time.monotonic() - t_turn0) * 1000.0
                        self._turn_counts[user_id] = self._turn_counts.get(user_id, 0) + 1
                        logger.info(
                            "TURN_TIMING turn=%d whisper_ms=%.0f gemini_ms=%.0f "
                            "kokoro_ms=%.0f time_to_first_audio_ms=%.0f total_turn_ms=%.0f",
                            self._turn_counts[user_id],
                            whisper_ms,
                            gemini_ms,
                            kokoro_ms,
                            first_audio_ms,
                            total_turn_ms,
                        )
                        logger.info(
                            "CONVERSATION TURN %d COMPLETED - resuming listening",
                            self._turn_counts[user_id],
                        )
                finally:
                    detector = self._detectors.get(user_id)
                    if detector is not None:
                        detector.reset()
                    self._drain_pending_segments(queue)
                    self._turn_active.discard(user_id)
                    if not call_ended.is_set() and user_id in self._listening_calls:
                        self._state = "listening"

            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._last_error = f"conversation worker error: {type(exc).__name__}"
                logger.exception("Conversation worker error: %s", type(exc).__name__)
            finally:
                queue.task_done()

    async def _stop_incoming_capture(self, user_id: int) -> None:
        """Stop capturing, cancel/drain worker, and clear per-call history & buffers."""
        self._listening_calls.discard(user_id)
        self._turn_active.discard(user_id)

        detector = self._detectors.pop(user_id, None)
        call_ended = self._call_ended.get(user_id)
        if detector is not None and (call_ended is None or not call_ended.is_set()):
            trailing = detector.flush()
            if trailing is not None:
                self._enqueue_segment(user_id, trailing)

        queue = self._segment_queues.pop(user_id, None)
        task = self._worker_tasks.pop(user_id, None)
        total_frames = self._frame_counts.pop(user_id, 0)
        completed_turns = self._turn_counts.pop(user_id, 0)

        if queue is not None and task is not None:
            try:
                queue.put_nowait(None)
            except asyncio.QueueFull:
                task.cancel()
            try:
                await asyncio.wait_for(task, timeout=10.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        elif task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        self._conversations.pop(user_id, None)
        self._opening_texts.pop(user_id, None)
        self._custom_prompts.pop(user_id, None)

        if total_frames or completed_turns:
            logger.info(
                "Stopped incoming audio capture (%d frames received, %d Gemini voice turns completed)",
                total_frames,
                completed_turns,
            )

    async def _on_update(self, _: PyTgCalls, update: Update) -> None:
        """Capture incoming P2P audio frames and track stream/call lifecycle events."""
        try:
            if isinstance(update, StreamFrames):
                if (
                    update.direction == Direction.INCOMING
                    and update.device == Device.MICROPHONE
                    and update.chat_id in self._listening_calls
                    and update.chat_id not in self._turn_active
                ):
                    detector = self._detectors.get(update.chat_id)
                    if detector is not None:
                        self._frame_counts[update.chat_id] = (
                            self._frame_counts.get(update.chat_id, 0) + len(update.frames)
                        )
                        for frame in update.frames:
                            speech_started, segment = detector.feed(frame.frame)
                            if speech_started:
                                logger.info("INCOMING SPEECH DETECTED")
                            if segment is not None:
                                self._enqueue_segment(update.chat_id, segment)
                            elif detector.last_discard_reason:
                                logger.info(
                                    "Speech candidate discarded (%s)",
                                    detector.last_discard_reason,
                                )
                                detector.last_discard_reason = ""
                return

            logger.info(
                "CALL UPDATE: type=%s status=%r",
                type(update).__name__,
                getattr(update, "status", None),
            )

            if isinstance(update, StreamEnded):
                stream_event = self._stream_over.get(update.chat_id)
                if stream_event is not None:
                    stream_event.set()
            elif (
                isinstance(update, ChatUpdate)
                and bool(update.status & ChatUpdate.Status.LEFT_CALL)
            ):
                logger.info("Call-left event received")
                call_event = self._call_ended.get(update.chat_id)
                if call_event is not None:
                    call_event.set()
        except Exception:
            logger.exception("Error in call update handler")

    async def call_and_play(
        self,
        audio: Path,
        repeat: int,
        text: str | None = None,
        opening_text: str | None = None,
        system_prompt: str | None = None,
    ) -> CallResult:
        """Send optional pre-call text, place a call, play opening audio, and converse."""
        async with self._lock:
            text_sent = False
            user_id = self._settings.target_user_id
            self._active_user_id = user_id
            self._call_started_at = time.monotonic()
            self._state = "connecting"
            self._last_error = ""

            try:
                await self._ensure_connected()
                if text:
                    text_sent = await self._send_precall_text(text)

                result = await self._call_and_play(
                    audio,
                    repeat,
                    opening_text=opening_text or text,
                    system_prompt=system_prompt,
                )
                result.text_sent = text_sent
                return result
            except SessionNotAuthorizedError:
                self._state = "error"
                self._last_error = "Telegram session not authorized"
                raise
            except Exception as exc:
                self._state = "error"
                self._last_error = repr(exc)
                logger.exception("Unexpected error while calling")
                return CallResult(status="error", detail=repr(exc), text_sent=text_sent)
            finally:
                self._stream_over.pop(user_id, None)
                self._call_ended.pop(user_id, None)
                if self._state != "error":
                    self._state = "idle"
                self._active_user_id = None
                self._call_started_at = None

    async def send_text(self, text: str) -> None:
        """Send a plain text message to the configured target user."""
        await self._ensure_connected()
        assert self._client is not None
        await self._client.send_message(
            self._settings.target_user_id,
            text,
            parse_mode=None,
        )
        logger.info("Text message sent (%d chars)", len(text))

    async def _send_precall_text(self, text: str) -> bool:
        try:
            await self.send_text(text)
            return True
        except Exception:
            logger.warning("Could not send the pre-call text message", exc_info=True)
            return False

    async def _call_and_play(
        self,
        audio: Path,
        repeat: int,
        *,
        opening_text: str | None = None,
        system_prompt: str | None = None,
    ) -> CallResult:
        settings = self._settings
        calls = await self._ensure_connected()
        user_id = settings.target_user_id

        call_audio = await build_call_audio(audio, repeat, settings.repeat_pause)
        try:
            duration = await probe_duration(call_audio)
            logger.info("Prepared call audio: duration=%.2fs", duration)

            stream_finished = asyncio.Event()
            call_ended = asyncio.Event()
            self._stream_over[user_id] = stream_finished
            self._call_ended[user_id] = call_ended

            stream = MediaStream(
                call_audio,
                audio_flags=MediaStream.Flags.REQUIRED,
                video_flags=MediaStream.Flags.IGNORE,
            )

            logger.info("Placing outgoing call (timeout=%.0fs)", settings.answer_timeout)
            try:
                await asyncio.wait_for(
                    calls.play(
                        user_id,
                        stream,
                        config=CallConfig(timeout=int(settings.answer_timeout)),
                    ),
                    timeout=settings.answer_timeout + _SETUP_SLACK,
                )
            except TimedOutAnswer:
                await self._hangup(user_id)
                return CallResult(status="no_answer", detail="callee did not answer in time")
            except asyncio.TimeoutError:
                await self._hangup(user_id)
                return CallResult(status="no_answer", detail="call setup timed out")
            except CallBusy:
                return CallResult(status="busy", detail="callee is on another call")
            except CallDeclined:
                return CallResult(status="declined", detail="callee declined the call")
            except CallDiscarded:
                return CallResult(status="declined", detail="call was discarded")

            self._state = "playing_opening"
            logger.info("Call setup complete; expected opening audio duration %.1fs", duration)

            preload_task = asyncio.create_task(self._transcriber.ensure_loaded())
            stream_wait = asyncio.create_task(stream_finished.wait())
            call_wait = asyncio.create_task(call_ended.wait())

            try:
                done, _ = await asyncio.wait(
                    {stream_wait, call_wait},
                    timeout=duration + _PLAYBACK_SLACK,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if not done:
                    logger.warning("Timed out waiting for opening audio stream completion")
                    return CallResult(
                        status="error",
                        detail="timed out waiting for audio stream completion",
                    )
                if call_ended.is_set():
                    return CallResult(
                        status="answered",
                        detail="call ended before opening audio completion",
                    )

                await asyncio.sleep(_POST_PLAYBACK_ECHO_GUARD_S)
                if call_ended.is_set():
                    return CallResult(
                        status="answered",
                        detail="call ended right after opening audio completion",
                    )

                logger.info(
                    "Opening audio finished; enabling incoming audio capture "
                    "and waiting until a participant ends the call."
                )
                await self._start_incoming_capture(
                    user_id,
                    opening_text=opening_text,
                    system_prompt=system_prompt,
                )
                await call_ended.wait()
                logger.info("Call ended by a participant")
                return CallResult(
                    status="answered",
                    detail="opening message played; call ended by a participant",
                )
            finally:
                for task in (stream_wait, call_wait, preload_task):
                    if not task.done():
                        task.cancel()
                await asyncio.gather(
                    stream_wait,
                    call_wait,
                    preload_task,
                    return_exceptions=True,
                )
                self._state = "ending"
                await self._stop_incoming_capture(user_id)
                logger.info("Cleaning up call")
                await self._hangup(user_id)
        finally:
            call_audio.unlink(missing_ok=True)

    async def _hangup(self, user_id: int) -> None:
        if self._calls is None:
            return
        try:
            await self._calls.leave_call(user_id)
        except Exception:
            logger.debug("leave_call: not in a call", exc_info=True)

    async def aclose(self) -> None:
        """Hang up any active calls, stop workers, close HTTP pool, and disconnect."""
        if self._bg_call_task is not None and not self._bg_call_task.done():
            for ev in self._call_ended.values():
                ev.set()
            try:
                await asyncio.wait_for(self._bg_call_task, timeout=10.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                self._bg_call_task.cancel()
                await asyncio.gather(self._bg_call_task, return_exceptions=True)
        self._bg_call_task = None

        for user_id in list(self._worker_tasks.keys()):
            await self._stop_incoming_capture(user_id)

        # Ensure any still-registered native PyTgCalls/ntgcalls calls are stopped before disconnect.
        if self._calls is not None:
            active_ids: set[int] = set()
            if self._active_user_id is not None:
                active_ids.add(self._active_user_id)
            try:
                binding = getattr(self._calls, "_binding", None)
                if binding is not None and hasattr(binding, "calls"):
                    active_ids.update(int(cid) for cid in await binding.calls())
            except Exception:
                logger.debug("Could not enumerate active ntgcalls bindings", exc_info=True)
            for uid in active_ids:
                await self._hangup(uid)

        self._conversations.clear()
        self._opening_texts.clear()
        self._custom_prompts.clear()
        self._listening_calls.clear()
        self._turn_active.clear()
        self._state = "idle"
        self._active_user_id = None
        self._call_started_at = None

        try:
            await self._gemini.aclose()
        except Exception:
            logger.debug("Error closing Gemini HTTP client", exc_info=True)

        if self._client is not None:
            try:
                await self._client.disconnect()
            except Exception:
                logger.debug("Error disconnecting Telegram client", exc_info=True)

        self._client = None
        self._calls = None
