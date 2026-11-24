"""Unit tests for agent/call_logger.py.

Tests:
1. Outcome derivation for every outcome (BOOKED, RESCHEDULED, CANCELLED, EMERGENCY, HANDOFF, INFO, OTHER).
2. Precedence in outcome derivation when multiple tools execute.
3. Turn and metric assembly (user STT delay, agent LLM TTFT, TTS TTFB, and total response latency).
4. Null metrics when unavailable (never guessed).
5. Failed sync handling (retry once, log masked data and room name only, never raise).
6. Summary generation with LLM and timeout/failure fallback to templated summary.
7. CallLogger lifecycle and shutdown hook idempotency.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from call_logger import (
    CallLogger,
    TEMPLATED_SUMMARIES,
    ToolResult,
    derive_outcome,
    generate_summary,
)
from clinic_client import BackendUnavailable, ClinicClient
from livekit.agents import llm
from livekit.agents.metrics import (
    EOUMetrics,
    LLMMetrics,
    STTMetrics,
    TTSMetrics,
)

pytestmark = pytest.mark.anyio


# ============================================================================
# 1. Outcome Derivation Tests (Every Outcome & Precedence)
# ============================================================================


class TestOutcomeDerivation:
    """Test deterministic outcome derivation for all 7 outcomes and edge cases."""

    def test_outcome_booked(self) -> None:
        """booked -> BOOKED."""
        assert derive_outcome(["book_appointment"]) == "BOOKED"
        assert derive_outcome([ToolResult(name="book_appointment", success=True)]) == "BOOKED"
        assert derive_outcome([{"name": "book_appointment", "success": True}]) == "BOOKED"

    def test_outcome_rescheduled(self) -> None:
        """reschedule -> RESCHEDULED."""
        assert derive_outcome(["reschedule_appointment"]) == "RESCHEDULED"
        assert derive_outcome([ToolResult(name="reschedule_appointment", success=True)]) == "RESCHEDULED"
        assert derive_outcome([{"name": "reschedule_appointment", "success": True}]) == "RESCHEDULED"

    def test_outcome_cancelled(self) -> None:
        """cancel -> CANCELLED."""
        assert derive_outcome(["cancel_appointment"]) == "CANCELLED"
        assert derive_outcome([ToolResult(name="cancel_appointment", success=True)]) == "CANCELLED"
        assert derive_outcome([{"name": "cancel_appointment", "success": True}]) == "CANCELLED"

    def test_outcome_emergency(self) -> None:
        """emergency ticket -> EMERGENCY."""
        assert derive_outcome([ToolResult(name="create_ticket", category="EMERGENCY")]) == "EMERGENCY"
        assert derive_outcome([{"name": "create_ticket", "category": "EMERGENCY"}]) == "EMERGENCY"
        assert derive_outcome([{"name": "create_ticket", "priority": "URGENT"}]) == "EMERGENCY"
        assert derive_outcome(["emergency_ticket"]) == "EMERGENCY"

    def test_outcome_handoff(self) -> None:
        """human ticket -> HANDOFF."""
        assert derive_outcome([ToolResult(name="create_ticket", category="HUMAN_REQUESTED")]) == "HANDOFF"
        assert derive_outcome([{"name": "create_ticket", "category": "HUMAN_REQUESTED"}]) == "HANDOFF"
        assert derive_outcome([{"name": "create_ticket", "category": "COMPLAINT"}]) == "HANDOFF"
        assert derive_outcome(["human_ticket"]) == "HANDOFF"

    def test_outcome_info_doctors_slots_clinic_info(self) -> None:
        """only clinic-info or doctors/slots -> INFO."""
        # Single info tools
        assert derive_outcome(["get_doctors"]) == "INFO"
        assert derive_outcome(["get_available_slots"]) == "INFO"
        assert derive_outcome(["get_clinic_info"]) == "INFO"
        assert derive_outcome(["get_upcoming_appointments"]) == "INFO"

        # Combination of info tools
        assert (
            derive_outcome(
                [
                    ToolResult(name="get_doctors", success=True),
                    ToolResult(name="get_available_slots", success=True),
                    ToolResult(name="get_clinic_info", success=True),
                ]
            )
            == "INFO"
        )

    def test_outcome_other(self) -> None:
        """else OTHER (no tools, empty, or unmapped tools)."""
        assert derive_outcome([]) == "OTHER"
        assert derive_outcome(["unknown_tool"]) == "OTHER"

    def test_outcome_unsuccessful_tools_ignored(self) -> None:
        """Failed tool attempts do not produce successful outcomes."""
        tools = [
            ToolResult(name="book_appointment", success=False),
            ToolResult(name="cancel_appointment", success=False),
        ]
        assert derive_outcome(tools) == "OTHER"

        dict_tools = [
            {"name": "book_appointment", "success": False},
            {"name": "get_doctors", "success": True},
        ]
        assert derive_outcome(dict_tools) == "INFO"

    def test_outcome_precedence(self) -> None:
        """Verify strict priority ordering when multiple actions take place."""
        # Booking beats info
        assert derive_outcome(["get_doctors", "get_available_slots", "book_appointment"]) == "BOOKED"

        # Reschedule beats info
        assert derive_outcome(["get_upcoming_appointments", "reschedule_appointment"]) == "RESCHEDULED"

        # Cancel beats info
        assert derive_outcome(["get_upcoming_appointments", "cancel_appointment"]) == "CANCELLED"

        # Booking beats reschedule and cancel
        assert derive_outcome(["cancel_appointment", "book_appointment"]) == "BOOKED"
        assert derive_outcome(["reschedule_appointment", "book_appointment"]) == "BOOKED"

        # Reschedule beats cancel
        assert derive_outcome(["cancel_appointment", "reschedule_appointment"]) == "RESCHEDULED"

        # Emergency ticket beats handoff and info
        assert (
            derive_outcome(
                [
                    ToolResult(name="get_clinic_info", success=True),
                    ToolResult(name="create_ticket", category="EMERGENCY"),
                ]
            )
            == "EMERGENCY"
        )

        # Human ticket beats info
        assert (
            derive_outcome(
                [
                    ToolResult(name="get_doctors", success=True),
                    ToolResult(name="create_ticket", category="HUMAN_REQUESTED"),
                ]
            )
            == "HANDOFF"
        )


# ============================================================================
# 2. Turn & Metric Assembly Tests
# ============================================================================


class TestTurnAndMetricAssembly:
    """Test proper correlation of conversation items with latency telemetry."""

    @pytest.fixture
    def mock_client(self) -> AsyncMock:
        client = AsyncMock(spec=ClinicClient)
        client.sync_call = AsyncMock()
        return client

    def test_user_turn_with_stt_metric(self, mock_client: AsyncMock) -> None:
        """User turn collects text, role, and attaches stt_ms."""
        logger_inst = CallLogger(room_name="test-room-1", client=mock_client)

        # STT metric arrives via EOUMetrics
        eou = EOUMetrics(
            timestamp=100.0,
            end_of_utterance_delay=0.18,
            transcription_delay=0.145,
            on_user_turn_completed_delay=0.01,
        )
        logger_inst.on_metrics_collected(eou)

        # User message item arrives
        user_msg = llm.ChatMessage(
            role="user",
            content=["Doctor Sharma ke slots dekhne hain"],
        )
        logger_inst.on_conversation_item_added(user_msg)

        assert len(logger_inst.turns) == 1
        turn = logger_inst.turns[0]
        assert turn["role"] == "user"
        assert turn["text"] == "Doctor Sharma ke slots dekhne hain"
        assert turn["stt_ms"] == 145
        assert turn["llm_ttft_ms"] is None
        assert turn["tts_ttfb_ms"] is None
        assert turn["total_latency_ms"] is None

    def test_agent_turn_total_latency_definition(self, mock_client: AsyncMock) -> None:
        """Agent turn calculates total latency from user turn commit to first agent audio."""
        logger_inst = CallLogger(room_name="test-room-2", client=mock_client)

        # 1. User turn committed at t = 100.0 with STT delay = 120ms
        user_msg = llm.ChatMessage(role="user", content=["Haan, book kar do"])
        user_msg.created_at = 100.0
        user_msg.metrics = {"transcript_delay": 0.120}
        logger_inst.on_conversation_item_added(user_msg)

        # 2. LLM TTFT arrives = 0.220s (220ms)
        llm_m = LLMMetrics(
            label="gemini",
            request_id="req-1",
            timestamp=100.5,
            duration=0.5,
            ttft=0.220,
            cancelled=False,
            completion_tokens=20,
            prompt_tokens=40,
            prompt_cached_tokens=0,
            total_tokens=60,
            tokens_per_second=40.0,
        )
        logger_inst.on_metrics_collected(llm_m)

        # 3. TTS TTFB arrives = 0.130s (130ms)
        tts_m = TTSMetrics(
            label="sarvam",
            request_id="req-2",
            timestamp=100.8,
            ttfb=0.130,
            duration=1.0,
            audio_duration=1.2,
            cancelled=False,
            characters_count=45,
            streamed=True,
        )
        logger_inst.on_metrics_collected(tts_m)

        # 4. Agent message item arrives with first audio at t = 100.5 (500 ms total latency)
        agent_msg = llm.ChatMessage(
            role="assistant",
            content=["Ji, appointment confirm ho gayi hai."],
        )
        agent_msg.metrics = {"started_speaking_at": 100.5}
        logger_inst.on_conversation_item_added(agent_msg)

        assert len(logger_inst.turns) == 2
        agent_turn = logger_inst.turns[1]
        assert agent_turn["role"] == "agent"
        assert agent_turn["text"] == "Ji, appointment confirm ho gayi hai."
        assert agent_turn["stt_ms"] is None
        assert agent_turn["llm_ttft_ms"] == 220
        assert agent_turn["tts_ttfb_ms"] == 130
        # Total latency = 100.5 - 100.0 = 500 ms
        assert agent_turn["total_latency_ms"] == 500

    def test_agent_turn_total_latency_includes_tool_and_two_llm_calls(
        self, mock_client: AsyncMock
    ) -> None:
        """Total latency includes tool time and both LLM calls (~10.7 s total vs 7.3 s second-LLM-only)."""
        logger_inst = CallLogger(room_name="test-room-tool-latency", client=mock_client)

        # User confirms booking at t = 100.0
        user_msg = llm.ChatMessage(role="user", content=["Haan, book kar do"])
        user_msg.created_at = 100.0
        user_msg.metrics = {"transcript_delay": 0.250}
        logger_inst.on_conversation_item_added(user_msg)

        # Record slow tool execution (e.g. book_appointment takes ~1.2 s)
        logger_inst.record_tool_result("book_appointment", success=True, phone="9826123456")

        # Second LLM TTFT arrives (e.g. 6.8s)
        llm_m = LLMMetrics(
            label="gemini",
            request_id="llm-call-2",
            timestamp=109.5,
            duration=7.0,
            ttft=6.800,
            cancelled=False,
            completion_tokens=25,
            prompt_tokens=80,
            prompt_cached_tokens=0,
            total_tokens=105,
            tokens_per_second=15.0,
        )
        logger_inst.on_metrics_collected(llm_m)

        # TTS TTFB arrives (0.35s)
        tts_m = TTSMetrics(
            label="sarvam",
            request_id="tts-call-2",
            timestamp=110.4,
            ttfb=0.350,
            duration=1.2,
            audio_duration=1.5,
            cancelled=False,
            characters_count=50,
            streamed=True,
        )
        logger_inst.on_metrics_collected(tts_m)

        # Agent first audio frame plays at t = 110.7 (10.7 s after caller stopped speaking)
        agent_msg = llm.ChatMessage(
            role="assistant",
            content=["Aapki appointment Dr. Sharma ke saath book ho gayi hai."],
        )
        agent_msg.metrics = {"started_speaking_at": 110.7}
        logger_inst.on_conversation_item_added(agent_msg)

        agent_turn = logger_inst.turns[1]
        assert agent_turn["role"] == "agent"
        # Keeps llm_ttft_ms and tts_ttfb_ms as they are
        assert agent_turn["llm_ttft_ms"] == 6800
        assert agent_turn["tts_ttfb_ms"] == 350
        # Total latency reflects full 10.7 s from user turn commit to first agent audio
        assert agent_turn["total_latency_ms"] == 10700

    def test_stt_ms_from_transcript_delay_log_record(self, mock_client: AsyncMock) -> None:
        """stt_ms is captured from LiveKit logger transcript_delay extra attribute."""
        logger_inst = CallLogger(room_name="test-room-stt-log", client=mock_client)
        mock_session = MagicMock()
        logger_inst.attach(mock_session)

        try:
            # LiveKit logs transcript_delay at DEBUG level
            livekit_logger = logging.getLogger("livekit.agents")
            orig_level = livekit_logger.level
            livekit_logger.setLevel(logging.DEBUG)
            try:
                livekit_logger.debug(
                    "received user transcript",
                    extra={"transcript_delay": 0.354, "language": "hi"},
                )

                user_msg = llm.ChatMessage(role="user", content=["Clinic kab khulta hai?"])
                logger_inst.on_conversation_item_added(user_msg)

                assert len(logger_inst.turns) == 1
                assert logger_inst.turns[0]["stt_ms"] == 354
            finally:
                livekit_logger.setLevel(orig_level)
        finally:
            logger_inst.detach()

    def test_metrics_arriving_after_conversation_item_are_backfilled(
        self, mock_client: AsyncMock
    ) -> None:
        """When metrics events fire slightly after conversation_item_added, they backfill properly."""
        logger_inst = CallLogger(room_name="test-room-backfill", client=mock_client)

        # User message arrives first at t = 10.0
        user_msg = llm.ChatMessage(role="user", content=["Hello"])
        user_msg.created_at = 10.0
        logger_inst.on_conversation_item_added(user_msg)
        assert logger_inst.turns[0]["stt_ms"] is None

        # STT metric arrives shortly after
        stt_m = STTMetrics(
            label="sarvam",
            request_id="stt-1",
            timestamp=10.0,
            duration=0.175,
            audio_duration=0.5,
            streamed=True,
        )
        logger_inst.on_metrics_collected(stt_m)
        assert logger_inst.turns[0]["stt_ms"] == 175

        # Agent message arrives first at t = 10.4 (400 ms latency)
        agent_msg = llm.ChatMessage(role="assistant", content=["Namaste!"])
        agent_msg.created_at = 10.4
        agent_msg.metrics = {"tts_node_ttfb": 0.100}
        logger_inst.on_conversation_item_added(agent_msg)
        assert logger_inst.turns[1]["llm_ttft_ms"] is None
        assert logger_inst.turns[1]["total_latency_ms"] == 400

        # LLM TTFT arrives
        llm_m = LLMMetrics(
            label="gemini",
            request_id="llm-1",
            timestamp=10.3,
            duration=0.3,
            ttft=0.200,
            cancelled=False,
            completion_tokens=10,
            prompt_tokens=20,
            prompt_cached_tokens=0,
            total_tokens=30,
            tokens_per_second=33.3,
        )
        logger_inst.on_metrics_collected(llm_m)
        assert logger_inst.turns[1]["llm_ttft_ms"] == 200
        assert logger_inst.turns[1]["total_latency_ms"] == 400


# ============================================================================
# 3. Null Metrics When Unavailable (Never Guess)
# ============================================================================


class TestNullMetricsWhenUnavailable:
    """Ensure missing telemetry leaves fields null and never estimates or guesses."""

    @pytest.fixture
    def mock_client(self) -> AsyncMock:
        return AsyncMock(spec=ClinicClient)

    def test_text_only_turns_have_null_audio_metrics(self, mock_client: AsyncMock) -> None:
        """In text-only turns, STT, TTS, and total response latency remain null."""
        logger_inst = CallLogger(room_name="room-text-only", client=mock_client)

        user_msg = llm.ChatMessage(role="user", content=["Clinic timings kya hain?"])
        logger_inst.on_conversation_item_added(user_msg)

        # Only LLM TTFT might exist in text mode
        llm_m = LLMMetrics(
            label="gemini",
            request_id="llm-text",
            timestamp=50.0,
            duration=0.4,
            ttft=0.180,
            cancelled=False,
            completion_tokens=15,
            prompt_tokens=25,
            prompt_cached_tokens=0,
            total_tokens=40,
            tokens_per_second=37.5,
        )
        logger_inst.on_metrics_collected(llm_m)

        agent_msg = llm.ChatMessage(
            role="assistant",
            content=["Clinic subah 9 se shaam 7 baje tak khula hai."],
        )
        logger_inst.on_conversation_item_added(agent_msg)

        user_turn = logger_inst.turns[0]
        assert user_turn["stt_ms"] is None
        assert user_turn["total_latency_ms"] is None

        agent_turn = logger_inst.turns[1]
        assert agent_turn["stt_ms"] is None
        assert agent_turn["llm_ttft_ms"] == 180
        assert agent_turn["tts_ttfb_ms"] is None
        # Total latency is null because EOU delay and TTS TTFB were never provided
        assert agent_turn["total_latency_ms"] is None

    def test_initial_greeting_has_null_eou_and_total_latency(self, mock_client: AsyncMock) -> None:
        """Initial receptionist greeting has TTS TTFB but null total latency and STT."""
        logger_inst = CallLogger(room_name="room-greeting", client=mock_client)

        tts_m = TTSMetrics(
            label="sarvam",
            request_id="tts-greet",
            timestamp=1.0,
            ttfb=0.115,
            duration=1.5,
            audio_duration=1.8,
            cancelled=False,
            characters_count=60,
            streamed=True,
        )
        logger_inst.on_metrics_collected(tts_m)

        greeting_msg = llm.ChatMessage(
            role="assistant",
            content=["Namaste! Main Samvaad clinic ki receptionist hoon."],
        )
        logger_inst.on_conversation_item_added(greeting_msg)

        assert len(logger_inst.turns) == 1
        turn = logger_inst.turns[0]
        assert turn["role"] == "agent"
        assert turn["stt_ms"] is None
        assert turn["llm_ttft_ms"] is None
        assert turn["tts_ttfb_ms"] == 115
        assert turn["total_latency_ms"] is None


# ============================================================================
# 4. Failed Sync Never Raises & Retries Once
# ============================================================================


class TestFailedSyncHandling:
    """Verify that sync failures retry once and never crash or hang shutdown."""

    async def test_sync_retries_once_on_initial_failure(self) -> None:
        """A transient error on attempt 1 succeeds on attempt 2."""
        mock_client = AsyncMock(spec=ClinicClient)
        # Attempt 1 fails, Attempt 2 succeeds
        mock_client.sync_call.side_effect = [
            BackendUnavailable("503 Service Unavailable"),
            MagicMock(id=1, room_name="room-retry"),
        ]

        logger_inst = CallLogger(room_name="room-retry", client=mock_client)
        logger_inst.caller_phone = "+91 98261 23456"

        # Should not raise
        await logger_inst.on_shutdown()

        assert mock_client.sync_call.call_count == 2

    async def test_permanent_sync_failure_does_not_raise(self) -> None:
        """When both attempts fail, on_shutdown catches the error and does not raise."""
        mock_client = AsyncMock(spec=ClinicClient)
        mock_client.sync_call.side_effect = BackendUnavailable("Connection refused")

        logger_inst = CallLogger(room_name="room-fail-perm", client=mock_client)
        logger_inst.caller_phone = "+91 98261 99999"

        # Crucial test: must not raise or hang
        await logger_inst.on_shutdown()

        # Called twice (attempt 1 + retry 1)
        assert mock_client.sync_call.call_count == 2

    async def test_sync_logs_mask_sensitive_data(self, caplog: pytest.LogCaptureFixture) -> None:
        """Verify errors are logged with room name and masked phone only."""
        mock_client = AsyncMock(spec=ClinicClient)
        mock_client.sync_call.side_effect = Exception("Fatal backend timeout")

        logger_inst = CallLogger(room_name="room-privacy-check", client=mock_client)
        raw_phone = "+91 98261 44556"
        logger_inst.caller_phone = raw_phone

        with caplog.at_level(logging.WARNING):
            await logger_inst.on_shutdown()

        # Check logs for room name and masked phone
        logs = caplog.text
        assert "room-privacy-check" in logs
        assert "******4556" in logs
        # The unmasked phone digits must NEVER be logged
        assert "9826144556" not in logs
        assert "98261 44556" not in logs


# ============================================================================
# 5. Summary Generation & Fallback Tests
# ============================================================================


class TestSummaryGeneration:
    """Test LLM summary generation with timeout >= 10s and empty summary fallback."""

    async def test_empty_transcript_returns_empty_summary(self) -> None:
        """Empty transcript returns fallback empty summary without calling LLM."""
        mock_llm = MagicMock()
        summary = await generate_summary(transcript="", outcome="BOOKED", llm_instance=mock_llm)
        assert summary == ""
        mock_llm.chat.assert_not_called()

    async def test_llm_summary_success(self) -> None:
        """LLM successfully produces a concise summary."""
        mock_stream = AsyncMock()
        mock_stream.collect.return_value = MagicMock(
            text="Caller booked a morning slot with Dr. Sharma for general checkup."
        )

        mock_llm = MagicMock()
        mock_llm.chat.return_value = mock_stream

        summary = await generate_summary(
            transcript="Caller: Appointment chahiye.\nReceptionist: Book ho gayi.",
            outcome="BOOKED",
            llm_instance=mock_llm,
        )
        assert summary == "Caller booked a morning slot with Dr. Sharma for general checkup."

    async def test_llm_summary_timeout_falls_back_to_empty_summary(self) -> None:
        """When LLM times out, function falls back to empty summary."""

        async def _slow_collect() -> Any:
            await asyncio.sleep(10.0)  # Simulate slow response
            return MagicMock(text="Too late")

        mock_stream = MagicMock()
        mock_stream.collect = _slow_collect

        mock_llm = MagicMock()
        mock_llm.chat.return_value = mock_stream

        # Timeout set to 0.1s for fast test execution
        summary = await generate_summary(
            transcript="Caller: Hello",
            outcome="RESCHEDULED",
            llm_instance=mock_llm,
            timeout=0.1,
        )
        assert summary == ""

    async def test_llm_exception_falls_back_to_empty_summary(self) -> None:
        """When LLM raises an API exception, falls back to empty summary."""
        mock_stream = AsyncMock()
        mock_stream.collect.side_effect = RuntimeError("API quota exceeded")

        mock_llm = MagicMock()
        mock_llm.chat.return_value = mock_stream

        summary = await generate_summary(
            transcript="Caller: Emergency",
            outcome="EMERGENCY",
            llm_instance=mock_llm,
        )
        assert summary == ""

    async def test_generate_summary_default_timeout_is_at_least_10s(self) -> None:
        """Verify default timeout parameter of generate_summary is at least 10s."""
        import inspect
        sig = inspect.signature(generate_summary)
        timeout_param = sig.parameters["timeout"]
        assert timeout_param.default >= 10.0

    async def test_custom_fallback_respected(self) -> None:
        """If a caller passes a specific fallback string, it is returned on failure."""
        mock_stream = AsyncMock()
        mock_stream.collect.side_effect = RuntimeError("Failed")
        mock_llm = MagicMock()
        mock_llm.chat.return_value = mock_stream

        summary = await generate_summary(
            transcript="Test",
            outcome="BOOKED",
            llm_instance=mock_llm,
            fallback="Custom fallback summary",
        )
        assert summary == "Custom fallback summary"

    async def test_summary_failure_does_not_prevent_sync_call(self) -> None:
        """A failure in summary generation (exception or timeout) never prevents sync_call from running."""
        mock_client = AsyncMock(spec=ClinicClient)
        mock_llm = MagicMock()
        mock_llm.chat.side_effect = RuntimeError("Gemini connection error")

        logger_inst = CallLogger(
            room_name="room-summary-failure-resilience",
            client=mock_client,
            llm_instance=mock_llm,
        )
        logger_inst.record_tool_result("book_appointment", success=True, phone="9826198765")
        logger_inst.on_conversation_item_added(llm.ChatMessage(role="user", content=["Slot chahiye"]))
        logger_inst.on_conversation_item_added(llm.ChatMessage(role="assistant", content=["Ji booked"]))

        # Shutdown must complete and sync_call must be called despite summary failure
        await logger_inst.on_shutdown()

        mock_client.sync_call.assert_awaited_once()
        kwargs = mock_client.sync_call.call_args.kwargs
        assert kwargs["summary"] == ""
        assert kwargs["outcome"] == "BOOKED"
        assert kwargs["caller_phone"] == "9826198765"
        assert len(kwargs["turns"]) == 2


# ============================================================================
# 6. CallLogger Full Lifecycle & Caller Phone Extraction
# ============================================================================


class TestCallLoggerLifecycle:
    """Test shutdown idempotency and caller phone capture from speech."""

    async def test_on_shutdown_is_idempotent(self) -> None:
        """Repeated invocations of on_shutdown only sync the call once."""
        mock_client = AsyncMock(spec=ClinicClient)
        logger_inst = CallLogger(room_name="room-idempotent", client=mock_client)

        await logger_inst.on_shutdown()
        await logger_inst.on_shutdown()
        await logger_inst.on_shutdown()

        assert mock_client.sync_call.call_count == 1

    def test_caller_phone_extracted_from_user_speech(self) -> None:
        """Caller phone number spoken in user transcript is captured."""
        mock_client = MagicMock(spec=ClinicClient)
        logger_inst = CallLogger(room_name="room-phone-regex", client=mock_client)
        assert logger_inst.caller_phone == ""

        user_msg = llm.ChatMessage(
            role="user",
            content=["Mera phone number 9826123456 hai"],
        )
        logger_inst.on_conversation_item_added(user_msg)

        assert logger_inst.caller_phone == "9826123456"

    async def test_sync_call_payload_structure(self) -> None:
        """Verify parameters passed to ClinicClient.sync_call match backend contract."""
        mock_client = AsyncMock(spec=ClinicClient)
        logger_inst = CallLogger(room_name="room-payload-test", client=mock_client)
        logger_inst.record_tool_result("book_appointment", success=True, phone="9876543210")

        user_msg = llm.ChatMessage(role="user", content=["Slot chahiye"])
        agent_msg = llm.ChatMessage(role="assistant", content=["Booked"])
        logger_inst.on_conversation_item_added(user_msg)
        logger_inst.on_conversation_item_added(agent_msg)

        await logger_inst.on_shutdown()

        mock_client.sync_call.assert_called_once()
        kwargs = mock_client.sync_call.call_args.kwargs
        assert kwargs["room_name"] == "room-payload-test"
        assert kwargs["caller_phone"] == "9876543210"
        assert kwargs["outcome"] == "BOOKED"
        assert kwargs["started_at"] is not None
        assert kwargs["ended_at"] is not None
        assert len(kwargs["turns"]) == 2
        assert kwargs["turns"][0]["role"] == "user"
        assert kwargs["turns"][1]["role"] == "agent"
        assert kwargs["summary"] == ""
