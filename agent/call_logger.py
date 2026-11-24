"""Call logger for Samvaad voice receptionist sessions.

Captures real-time conversation turns, telemetry metrics (STT delay, LLM TTFT,
TTS TTFB, total response latency), outcome determination, and LLM summary,
then synchronizes the complete call log to the Django backend on session shutdown.

Key responsibilities:
1. Turn & metric collection: Listen to `conversation_item_added`, `metrics_collected`,
   and `agent_state_changed` events, matching per-turn latency best-effort.
   Fields remain None when unavailable (never guessed).
   Total latency is measured strictly as the elapsed time from the end of the
   caller's speech (user turn committed) to the first agent audio, ensuring it
   fully includes tool execution and both LLM calls.
2. Deterministic outcome derivation based on tool success:
   - booked -> BOOKED
   - reschedule -> RESCHEDULED
   - cancel -> CANCELLED
   - emergency ticket -> EMERGENCY
   - human ticket -> HANDOFF
   - only clinic-info or doctors/slots -> INFO
   - else OTHER
3. Summary generation: 1-2 sentence English summary via LLM with a 5s timeout,
   falling back to templated outcome summary on failure or timeout.
4. Resilient shutdown sync: Registered as a JobContext shutdown callback. Retries
   once on failure, logs errors with masked data and room name only, and never
   raises or hangs shutdown.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
import re
from typing import Any, Sequence

from livekit.agents import llm
from livekit.agents.metrics import (
    EOUMetrics,
    LLMMetrics,
    STTMetrics,
    TTSMetrics,
)

from clinic_client import ClinicClient, mask_phone

logger = logging.getLogger("samvaad.call_logger")

# Fallback summaries built deterministically from call outcome
TEMPLATED_SUMMARIES: dict[str, str] = {
    "BOOKED": "Caller successfully booked an appointment.",
    "RESCHEDULED": "Caller rescheduled an existing appointment.",
    "CANCELLED": "Caller cancelled an existing appointment.",
    "EMERGENCY": "Caller reported a medical emergency; ticket escalated to staff.",
    "HANDOFF": "Caller requested human staff assistance; support ticket created.",
    "INFO": "Caller inquired about clinic information or doctor availability.",
    "OTHER": "Call completed.",
}

# Regex to detect 10-digit Indian phone numbers stated in conversation
PHONE_REGEX = re.compile(r"(?:\+?91[\s-]?)?[6-9]\d{9}")


class ToolResult:
    """Represents a recorded tool execution result during a call."""

    def __init__(
        self,
        name: str,
        success: bool = True,
        phone: str = "",
        category: str = "",
        priority: str = "",
        extra: dict[str, Any] | None = None,
    ) -> None:
        self.name = name
        self.success = success
        self.phone = phone
        self.category = category
        self.priority = priority
        self.extra = extra or {}

    def __repr__(self) -> str:
        return f"ToolResult(name='{self.name}', success={self.success}, category='{self.category}')"


def derive_outcome(
    succeeded_tools: Sequence[ToolResult | dict[str, Any] | str],
) -> str:
    """Deterministically derive the call outcome from the tools that succeeded during the call.

    Outcome precedence:
    1. booked -> BOOKED
    2. reschedule -> RESCHEDULED
    3. cancel -> CANCELLED
    4. emergency ticket -> EMERGENCY
    5. human ticket -> HANDOFF
    6. only clinic-info or doctors/slots -> INFO
    7. else OTHER

    Args:
        succeeded_tools: Sequence of tool records or tool names that succeeded.

    Returns:
        One of: BOOKED, RESCHEDULED, CANCELLED, EMERGENCY, HANDOFF, INFO, OTHER.
    """
    if not succeeded_tools:
        return "OTHER"

    # Normalize tool representations
    normalized: list[dict[str, Any]] = []
    for item in succeeded_tools:
        if isinstance(item, ToolResult):
            if item.success:
                normalized.append(
                    {
                        "name": item.name,
                        "category": item.category,
                        "priority": item.priority,
                    }
                )
        elif isinstance(item, dict):
            if item.get("success", True):
                normalized.append(
                    {
                        "name": item.get("name", ""),
                        "category": item.get("category", ""),
                        "priority": item.get("priority", ""),
                    }
                )
        elif isinstance(item, str):
            normalized.append(
                {
                    "name": item,
                    "category": "",
                    "priority": "",
                }
            )

    if not normalized:
        return "OTHER"

    tool_names = [t["name"] for t in normalized]

    # 1. Booked appointment
    if any(name in ("book_appointment", "booked") for name in tool_names):
        return "BOOKED"

    # 2. Rescheduled appointment
    if any(name in ("reschedule_appointment", "reschedule", "rescheduled") for name in tool_names):
        return "RESCHEDULED"

    # 3. Cancelled appointment
    if any(name in ("cancel_appointment", "cancel", "cancelled") for name in tool_names):
        return "CANCELLED"

    # 4. Emergency ticket
    for t in normalized:
        if t["name"] in ("create_ticket", "emergency_ticket", "ticket"):
            cat = str(t.get("category", "")).upper()
            pri = str(t.get("priority", "")).upper()
            if cat == "EMERGENCY" or pri == "URGENT" or t["name"] == "emergency_ticket":
                return "EMERGENCY"

    # 5. Human ticket / handoff
    for t in normalized:
        if t["name"] in ("create_ticket", "human_ticket", "ticket"):
            cat = str(t.get("category", "")).upper()
            if cat != "EMERGENCY":
                return "HANDOFF"

    # 6. Only clinic-info or doctors/slots
    info_tools = {
        "get_clinic_info",
        "get_doctors",
        "get_available_slots",
        "get_upcoming_appointments",
        "clinic_info",
        "doctors",
        "slots",
    }
    if all(name in info_tools for name in tool_names):
        return "INFO"

    return "OTHER"


async def generate_summary(
    transcript: str,
    outcome: str = "",
    llm_instance: Any = None,
    timeout: float = 10.0,
    fallback: str = "",
) -> str:
    """Generate a 1-2 sentence English summary for staff from the final transcript.

    Uses the LLM with a timeout of at least 10s. If the LLM call times out, raises,
    or the transcript is empty, returns the fallback summary (default empty string "").
    """
    if not transcript or not transcript.strip() or llm_instance is None:
        return fallback

    try:
        chat_ctx = llm.ChatContext()
        chat_ctx.add_message(
            role="system",
            content=(
                "You are an assistant for a medical clinic. Generate a concise 1-2 sentence "
                "English summary of this patient receptionist call for clinic staff. "
                "State only what the caller wanted and what was accomplished. Do not add assumptions."
            ),
        )
        chat_ctx.add_message(
            role="user",
            content=f"Call outcome: {outcome}\n\nCall Transcript:\n{transcript}",
        )

        stream = llm_instance.chat(chat_ctx=chat_ctx)
        resp = await asyncio.wait_for(stream.collect(), timeout=timeout)
        text = resp.text.strip()
        if text:
            return text
        return fallback
    except Exception as exc:
        logger.warning(
            "LLM summary generation failed or timed out (%s: %s). Using fallback summary: '%s'",
            type(exc).__name__,
            exc,
            fallback,
        )
        return fallback


class CallLogger:
    """Manages telemetry, turn collection, outcome derivation, and backend synchronization.

    One CallLogger instance is created per LiveKit session.
    """

    def __init__(
        self,
        room_name: str,
        client: ClinicClient,
        llm_instance: Any = None,
        started_at: datetime | None = None,
        llm_timeout: float = 10.0,
    ) -> None:
        self.room_name = room_name
        self.client = client
        self.llm = llm_instance
        self.llm_timeout = max(10.0, float(llm_timeout))
        self.started_at = (
            started_at.isoformat()
            if started_at is not None
            else datetime.now(timezone.utc).isoformat()
        )
        self.ended_at: str | None = None
        self.caller_phone: str = ""
        self.sentiment: str = ""
        self.turns: list[dict[str, Any]] = []
        self.succeeded_tools: list[ToolResult] = []

        # Intermediate metric tracking for turns
        self._pending_user_turn_committed_at: float | None = None
        self._last_user_turn_committed_at: float | None = None
        self._pending_agent_first_audio_at: float | None = None
        self._last_agent_audio_start_time: float | None = None
        self._pending_stt_delay: float | None = None
        self._pending_llm_ttft: float | None = None
        self._pending_tts_ttfb: float | None = None
        self._stt_log_handler: logging.Handler | None = None
        self._session: Any | None = None

        self._synced: bool = False
        self._sync_lock = asyncio.Lock()

    def record_tool_result(
        self,
        name: str,
        success: bool = True,
        phone: str = "",
        category: str = "",
        priority: str = "",
        extra: dict[str, Any] | None = None,
    ) -> None:
        """Record the outcome of a tool invocation."""
        if phone:
            self.caller_phone = phone

        result = ToolResult(
            name=name,
            success=success,
            phone=phone,
            category=category,
            priority=priority,
            extra=extra,
        )
        if success:
            self.succeeded_tools.append(result)
            logger.debug("Recorded successful tool: %s", result)
        else:
            logger.debug("Recorded unsuccessful tool: %s", result)

    def attach(self, session: Any) -> None:
        """Attach event listeners to an active AgentSession."""
        self._session = session
        session.on("conversation_item_added", self.on_conversation_item_added)
        session.on("metrics_collected", self.on_metrics_collected)
        session.on("agent_state_changed", self.on_agent_state_changed)
        self._install_stt_log_handler()

    def detach(self) -> None:
        """Detach event listeners and log handlers."""
        if self._stt_log_handler is not None:
            for logger_name in ("livekit.agents", "livekit.agents.voice"):
                try:
                    logging.getLogger(logger_name).removeHandler(self._stt_log_handler)
                except Exception:
                    pass
            self._stt_log_handler = None

    def _install_stt_log_handler(self) -> None:
        """Install logging handler on livekit.agents to capture transcript_delay from audio recognition."""
        if self._stt_log_handler is not None:
            return

        class _TranscriptDelayHandler(logging.Handler):
            def __init__(self, callback: Any) -> None:
                super().__init__()
                self.callback = callback

            def emit(self, record: logging.LogRecord) -> None:
                delay = getattr(record, "transcript_delay", None)
                if delay is not None and isinstance(delay, (int, float)) and delay > 0:
                    self.callback(float(delay))

        self._stt_log_handler = _TranscriptDelayHandler(self.record_transcript_delay)
        for logger_name in ("livekit.agents", "livekit.agents.voice"):
            livekit_logger = logging.getLogger(logger_name)
            livekit_logger.addHandler(self._stt_log_handler)

    def record_transcript_delay(self, delay: float) -> None:
        """Record transcript delay reported for user speech."""
        if delay is not None and delay > 0:
            self._pending_stt_delay = float(delay)
            if self.turns and self.turns[-1]["role"] == "user" and self.turns[-1]["stt_ms"] is None:
                self.turns[-1]["stt_ms"] = int(round(delay * 1000))

    def on_agent_state_changed(self, ev: Any) -> None:
        """Handle agent_state_changed events to capture first agent audio start."""
        new_state = getattr(ev, "new_state", None)
        if new_state == "speaking":
            if self._session is not None and getattr(self._session, "_filler_active", False):
                # Ignore filler speech
                return
            created_at = getattr(ev, "created_at", None)
            now_ts = float(created_at) if created_at is not None else time.perf_counter()
            if self._pending_agent_first_audio_at is None:
                self._pending_agent_first_audio_at = now_ts
                self._last_agent_audio_start_time = now_ts

    def on_metrics_collected(self, ev: Any) -> None:
        """Handle LiveKit metrics_collected events (EOU, STT, LLM, TTS)."""
        metric = getattr(ev, "metrics", ev)

        if isinstance(metric, EOUMetrics) or getattr(metric, "type", None) == "eou_metrics":
            tx_delay = getattr(metric, "transcription_delay", None)
            if tx_delay is None:
                tx_delay = getattr(metric, "transcript_delay", None)
            if tx_delay is not None and tx_delay > 0:
                self.record_transcript_delay(tx_delay)

        elif isinstance(metric, STTMetrics) or getattr(metric, "type", None) == "stt_metrics":
            duration = getattr(metric, "duration", None)
            if duration is not None and duration > 0:
                self.record_transcript_delay(duration)

        elif isinstance(metric, LLMMetrics) or getattr(metric, "type", None) == "llm_metrics":
            ttft = getattr(metric, "ttft", None)
            if ttft is not None and ttft >= 0:
                self._pending_llm_ttft = ttft
                # If an agent turn was just recorded without llm_ttft_ms, backfill it
                if self.turns and self.turns[-1]["role"] == "agent" and self.turns[-1]["llm_ttft_ms"] is None:
                    self.turns[-1]["llm_ttft_ms"] = int(round(ttft * 1000))

        elif isinstance(metric, TTSMetrics) or getattr(metric, "type", None) == "tts_metrics":
            ttfb = getattr(metric, "ttfb", None)
            if ttfb is not None and ttfb >= 0:
                self._pending_tts_ttfb = ttfb
                # If an agent turn was just recorded without tts_ttfb_ms, backfill it
                if self.turns and self.turns[-1]["role"] == "agent" and self.turns[-1]["tts_ttfb_ms"] is None:
                    self.turns[-1]["tts_ttfb_ms"] = int(round(ttfb * 1000))
                    self._try_recalculate_agent_turn_total_latency(self.turns[-1])

    def on_conversation_item_added(self, ev: Any) -> None:
        """Handle conversation_item_added events to record user and agent turns."""
        item = getattr(ev, "item", ev)
        role_raw = getattr(item, "role", None)
        if not role_raw:
            return

        role_str = str(role_raw).lower()
        if role_str == "assistant":
            role = "agent"
        elif role_str == "user":
            role = "user"
        elif role_str == "agent":
            role = "agent"
        else:
            # Ignore system or tool call items
            return

        # Extract text content
        text = ""
        if hasattr(item, "text_content") and item.text_content:
            text = item.text_content
        elif hasattr(item, "raw_text_content") and item.raw_text_content:
            text = item.raw_text_content
        elif hasattr(item, "content"):
            content = item.content
            if isinstance(content, list):
                text_parts = [c for c in content if isinstance(c, str)]
                text = "\n".join(text_parts)
            elif isinstance(content, str):
                text = content

        text = text.strip()
        if not text:
            return

        item_metrics: dict[str, Any] = getattr(item, "metrics", {}) or {}

        if role == "user":
            # Extract stated phone number from user utterance if caller phone not yet set
            if not self.caller_phone:
                match = PHONE_REGEX.search(text)
                if match:
                    self.caller_phone = match.group(0).strip()

            # Reset filler state on session for new user turn
            if self._session is not None:
                setattr(self._session, "_filler_spoken_this_turn", False)
                setattr(self._session, "_last_filler_speech_id", None)

            # STT latency matching (from transcript_delay, transcription_delay, or pending delay)
            stt_delay = item_metrics.get("transcript_delay")
            if stt_delay is None:
                stt_delay = item_metrics.get("transcription_delay")
            if stt_delay is None and hasattr(item, "extra"):
                stt_delay = (getattr(item, "extra", {}) or {}).get("transcript_delay")
            if stt_delay is None:
                stt_delay = self._pending_stt_delay

            stt_ms = int(round(stt_delay * 1000)) if stt_delay is not None and stt_delay > 0 else None
            self._pending_stt_delay = None

            # Capture user turn committed timestamp (end of caller speech)
            user_committed_at: float | None = None
            if item_metrics.get("user_turn_committed_at") is not None:
                user_committed_at = float(item_metrics["user_turn_committed_at"])
            elif item_metrics.get("stopped_speaking_at") is not None:
                user_committed_at = float(item_metrics["stopped_speaking_at"])
            elif hasattr(item, "created_at") and getattr(item, "created_at", None) is not None:
                user_committed_at = float(item.created_at)

            self._pending_user_turn_committed_at = (
                user_committed_at if user_committed_at is not None else time.perf_counter()
            )
            self._last_user_turn_committed_at = self._pending_user_turn_committed_at
            self._pending_agent_first_audio_at = None

            turn = {
                "role": "user",
                "text": text,
                "stt_ms": stt_ms,
                "llm_ttft_ms": None,
                "tts_ttfb_ms": None,
                "total_latency_ms": None,
            }
            self.turns.append(turn)

        elif role == "agent":
            # LLM TTFT matching
            llm_ttft = item_metrics.get("llm_node_ttft")
            if llm_ttft is None:
                llm_ttft = self._pending_llm_ttft
            llm_ttft_ms = int(round(llm_ttft * 1000)) if llm_ttft is not None and llm_ttft >= 0 else None
            self._pending_llm_ttft = None

            # TTS TTFB matching
            tts_ttfb = item_metrics.get("tts_node_ttfb")
            if tts_ttfb is None:
                tts_ttfb = self._pending_tts_ttfb
            tts_ttfb_ms = int(round(tts_ttfb * 1000)) if tts_ttfb is not None and tts_ttfb >= 0 else None
            self._pending_tts_ttfb = None

            # Measure total latency: end of caller's speech (user turn committed) to first agent audio
            total_latency_ms: int | None = None

            # Retrieve first agent audio timestamp from item metrics or captured event
            agent_first_audio_at: float | None = None
            if item_metrics.get("first_audio_at") is not None:
                agent_first_audio_at = float(item_metrics["first_audio_at"])
            elif item_metrics.get("started_speaking_at") is not None:
                agent_first_audio_at = float(item_metrics["started_speaking_at"])
            elif self._pending_agent_first_audio_at is not None:
                agent_first_audio_at = self._pending_agent_first_audio_at
            elif (
                tts_ttfb_ms is not None
                and hasattr(item, "created_at")
                and getattr(item, "created_at", None) is not None
            ):
                agent_first_audio_at = float(item.created_at)

            # Calculate total latency if both timestamps are measured and valid
            if (
                self._pending_user_turn_committed_at is not None
                and agent_first_audio_at is not None
                and agent_first_audio_at >= self._pending_user_turn_committed_at
            ):
                total_latency_ms = int(
                    round((agent_first_audio_at - self._pending_user_turn_committed_at) * 1000)
                )
            elif item_metrics.get("total_latency_ms") is not None:
                total_latency_ms = int(item_metrics["total_latency_ms"])

            if agent_first_audio_at is not None:
                self._last_agent_audio_start_time = agent_first_audio_at

            self._pending_user_turn_committed_at = None
            self._pending_agent_first_audio_at = None

            turn = {
                "role": "agent",
                "text": text,
                "stt_ms": None,
                "llm_ttft_ms": llm_ttft_ms,
                "tts_ttfb_ms": tts_ttfb_ms,
                "total_latency_ms": total_latency_ms,
            }
            self.turns.append(turn)

    def _try_recalculate_agent_turn_total_latency(self, turn: dict[str, Any]) -> None:
        """Attempt to compute total latency if first agent audio timestamp becomes available."""
        if turn.get("total_latency_ms") is not None:
            return

        audio_at = self._last_agent_audio_start_time or self._pending_agent_first_audio_at
        user_committed = self._last_user_turn_committed_at

        if audio_at is not None and user_committed is not None and audio_at >= user_committed:
            turn["total_latency_ms"] = int(round((audio_at - user_committed) * 1000))

    def derive_outcome(self) -> str:
        """Derive the deterministic outcome for this call."""
        return derive_outcome(self.succeeded_tools)

    def format_transcript(self) -> str:
        """Format the stored conversation turns as an English transcript string."""
        lines = []
        for turn in self.turns:
            role_label = "Caller" if turn["role"] == "user" else "Samvaad Receptionist"
            lines.append(f"{role_label}: {turn['text']}")
        return "\n".join(lines)

    async def on_shutdown(self, reason: str = "") -> None:
        """Session shutdown hook to sync transcript, summary, outcome and metrics.

        Guaranteed to execute once, even if the caller hangs up abruptly. Retries
        sync once on failure and never raises or crashes shutdown.
        """
        async with self._sync_lock:
            if self._synced:
                return
            self._synced = True

        self.detach()
        self.ended_at = datetime.now(timezone.utc).isoformat()
        outcome = self.derive_outcome()

        logger.info(
            "Session shutting down for room '%s' (reason='%s'). Outcome: %s, Turns: %d",
            self.room_name,
            reason or "normal",
            outcome,
            len(self.turns),
        )

        transcript = self.format_transcript()
        summary = ""
        try:
            summary = await generate_summary(
                transcript=transcript,
                outcome=outcome,
                llm_instance=self.llm,
                timeout=self.llm_timeout,
                fallback="",
            )
        except Exception as exc:
            logger.warning(
                "LLM summary generation failed (%s: %s). Falling back to empty summary.",
                type(exc).__name__,
                exc,
            )
            summary = ""

        await self._sync_with_retry(
            room_name=self.room_name,
            caller_phone=self.caller_phone,
            started_at=self.started_at,
            ended_at=self.ended_at,
            turns=self.turns,
            summary=summary,
            outcome=outcome,
            sentiment=self.sentiment,
        )

    async def _sync_with_retry(
        self,
        room_name: str,
        caller_phone: str,
        started_at: str | None,
        ended_at: str | None,
        turns: list[dict[str, Any]],
        summary: str,
        outcome: str,
        sentiment: str,
    ) -> None:
        """Sync call data to the backend, retrying once on failure without raising."""
        masked_phone = mask_phone(caller_phone)

        # Attempt 1
        try:
            await self.client.sync_call(
                room_name=room_name,
                caller_phone=caller_phone,
                started_at=started_at,
                ended_at=ended_at,
                summary=summary,
                outcome=outcome,
                sentiment=sentiment,
                turns=turns,
            )
            logger.info(
                "Call sync succeeded for room '%s' (caller_phone=%s, outcome=%s, turns=%d)",
                room_name,
                masked_phone,
                outcome,
                len(turns),
            )
            return
        except Exception as exc1:
            logger.warning(
                "Call sync attempt 1 failed for room '%s' (caller_phone=%s, outcome=%s): %s. Retrying once...",
                room_name,
                masked_phone,
                outcome,
                exc1,
            )

        # Attempt 2 (retry once)
        try:
            await self.client.sync_call(
                room_name=room_name,
                caller_phone=caller_phone,
                started_at=started_at,
                ended_at=ended_at,
                summary=summary,
                outcome=outcome,
                sentiment=sentiment,
                turns=turns,
            )
            logger.info(
                "Call sync succeeded on retry for room '%s' (caller_phone=%s, outcome=%s)",
                room_name,
                masked_phone,
                outcome,
            )
        except Exception as exc2:
            logger.error(
                "Call sync failed permanently after retry for room '%s' (caller_phone=%s, outcome=%s): %s",
                room_name,
                masked_phone,
                outcome,
                exc2,
            )
            # Never raise during shutdown


__all__ = [
    "CallLogger",
    "TEMPLATED_SUMMARIES",
    "ToolResult",
    "derive_outcome",
    "generate_summary",
]
