"""Tests for agent/main.py prewarm hook, session configuration, and resilience."""

from __future__ import annotations

import asyncio
from dataclasses import replace
import os
from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from config import get_config
from livekit.agents import JobContext, JobProcess, ModelSettings, llm, room_io
from main import (
    SamvaadReceptionist,
    build_session_connect_options,
    create_agent_session,
    entrypoint,
    prewarm,
    server,
)
from prompts import (
    GREETING,
    LLM_ERROR_APOLOGY,
    SILENCE_GOODBYE,
    SILENCE_PROMPT,
)

pytestmark = pytest.mark.anyio

MOCK_ENV = {
    "LIVEKIT_URL": "wss://test.livekit.cloud",
    "LIVEKIT_API_KEY": "test_lk_key",
    "LIVEKIT_API_SECRET": "test_lk_secret",
    "BACKEND_BASE_URL": "http://127.0.0.1:8000",
    "AGENT_API_KEY": "test_agent_key",
    "SARVAM_API_KEY": "test_sarvam_key",
    "GEMINI_API_KEY": "test_gemini_key",
    "GEMINI_MODEL": "gemini-3.5-flash-lite",
    "GEMINI_THINKING_LEVEL": "low",
    "GEMINI_MAX_OUTPUT_TOKENS": "800",
}


def test_prewarm_hook_initializes_plugins_and_ssl_context():
    """Verify prewarm constructs STT, LLM (800 max tokens), TTS, and prewarms SSL context."""
    proc = MagicMock(spec=JobProcess)
    proc.userdata = {}

    with patch.dict(os.environ, MOCK_ENV, clear=True):
        prewarm(proc)

        assert "stt" in proc.userdata
        assert "llm" in proc.userdata
        assert "tts" in proc.userdata
        assert "ssl_context" in proc.userdata

        llm_instance = proc.userdata["llm"]
        assert llm_instance.model == "gemini-3.5-flash-lite"
        assert llm_instance._opts.max_output_tokens == 800
        assert llm_instance._opts.thinking_config == {"thinking_level": "low"}


def test_server_setup_fnc_is_configured_with_prewarm():
    """Verify that the AgentServer instance has prewarm registered as setup_fnc."""
    assert server.setup_fnc is prewarm


def test_receptionist_instructions_built_at_session_init():
    """Verify build_instructions is invoked per session start, injecting current date."""
    with patch("main.build_instructions") as mock_build:
        mock_build.return_value = "custom instructions"
        agent = SamvaadReceptionist()
        mock_build.assert_called_once()
        assert agent.instructions == "custom instructions"


def test_receptionist_has_eight_clinic_tools():
    """Verify SamvaadReceptionist registers all 8 clinic function tools."""
    agent = SamvaadReceptionist()
    tool_names = [t.info.name for t in agent.tools]
    assert len(tool_names) == 8
    expected = [
        "get_doctors",
        "get_available_slots",
        "book_appointment",
        "get_upcoming_appointments",
        "cancel_appointment",
        "reschedule_appointment",
        "get_clinic_info",
        "create_ticket",
    ]
    for name in expected:
        assert name in tool_names


async def test_receptionist_llm_node_catches_failure_and_yields_apology():
    """Verify that if LLM generation raises or times out, llm_node yields Hindi apology instead of silence."""
    agent = SamvaadReceptionist()
    mock_chat_ctx = MagicMock(spec=llm.ChatContext)
    mock_settings = MagicMock(spec=ModelSettings)

    async def _failing_generator(*args, **kwargs):
        raise TimeoutError("Gemini connection timed out")
        yield  # Make it an async generator

    with patch("livekit.agents.Agent.default.llm_node", side_effect=_failing_generator):
        chunks = []
        async for chunk in agent.llm_node(mock_chat_ctx, [], mock_settings):
            chunks.append(chunk)

        assert len(chunks) == 1
        assert chunks[0] == LLM_ERROR_APOLOGY
        assert "तकनीकी समस्या" in chunks[0]
        assert "टिकट" in chunks[0] or "ticket" in chunks[0].lower()


async def test_receptionist_llm_node_yields_normal_chunks_on_success():
    """Verify that llm_node yields normal stream chunks when LLM generation succeeds."""
    agent = SamvaadReceptionist()
    mock_chat_ctx = MagicMock(spec=llm.ChatContext)
    mock_settings = MagicMock(spec=ModelSettings)

    async def _successful_generator(*args, **kwargs):
        yield "नमस्ते, "
        yield "मैं आपकी क्या मदद कर सकता हूँ?"

    with patch("livekit.agents.Agent.default.llm_node", side_effect=_successful_generator):
        chunks = []
        async for chunk in agent.llm_node(mock_chat_ctx, [], mock_settings):
            chunks.append(chunk)

        assert chunks == ["नमस्ते, ", "मैं आपकी क्या मदद कर सकता हूँ?"]


async def test_entrypoint_registers_client_shutdown_and_passes_to_agent():
    """Verify entrypoint initializes ClinicClient, registers shutdown, and passes to SamvaadReceptionist."""
    mock_ctx = MagicMock(spec=JobContext)
    mock_ctx.connect = AsyncMock()
    mock_ctx.room = MagicMock()
    mock_ctx.room.name = "call-room-test-123"
    mock_ctx.room.on = MagicMock()
    mock_ctx.shutdown = MagicMock()
    mock_ctx.add_shutdown_callback = MagicMock()
    mock_ctx.proc = MagicMock()
    mock_ctx.proc.userdata = {}

    with (
        patch.dict(os.environ, MOCK_ENV, clear=True),
        patch("main.ClinicClient") as mock_client_cls,
        patch("main.AgentSession") as mock_session_cls,
        patch("main.SamvaadReceptionist") as mock_receptionist_cls,
    ):
        mock_client_instance = MagicMock()
        mock_client_cls.return_value = mock_client_instance

        mock_session_instance = MagicMock()
        mock_session_instance.on = MagicMock()
        mock_session_instance.start = AsyncMock()
        mock_session_instance.say = AsyncMock()
        mock_session_cls.return_value = mock_session_instance

        mock_agent_instance = MagicMock()
        mock_receptionist_cls.return_value = mock_agent_instance

        await entrypoint(mock_ctx)

        # Verified connect called
        mock_ctx.connect.assert_awaited_once()

        # Verified ClinicClient created once
        mock_client_cls.assert_called_once()

        # Verified single async shutdown callback registered (coroutine function)
        mock_ctx.add_shutdown_callback.assert_called_once()
        shutdown_cb = mock_ctx.add_shutdown_callback.call_args[0][0]
        import inspect
        assert inspect.iscoroutinefunction(shutdown_cb)

        # Verified awaiting the callback closes the client cleanly
        mock_client_instance.aclose = AsyncMock()
        mock_client_instance.sync_call = AsyncMock()
        await shutdown_cb("test_reason")
        mock_client_instance.aclose.assert_awaited_once()

        # Verified SamvaadReceptionist received the client, room name, and call_logger
        mock_receptionist_cls.assert_called_once()
        _, rec_kwargs = mock_receptionist_cls.call_args
        assert rec_kwargs["client"] == mock_client_instance
        assert rec_kwargs["room_name"] == "call-room-test-123"
        assert rec_kwargs["call_logger"] is not None

        # Verified session started with agent and room_options
        mock_session_instance.start.assert_awaited_once()
        _, kwargs = mock_session_instance.start.call_args
        assert kwargs["agent"] == mock_agent_instance
        assert kwargs["room"] == mock_ctx.room
        assert kwargs["room_options"].close_on_disconnect is True
        assert kwargs["room_options"].delete_room_on_close is True


async def test_entrypoint_configures_session_connect_options_and_away_timeout():
    """Verify AgentSession is configured with 10s away timeout, 12s LLM timeout, and max_retry=1."""
    mock_ctx = MagicMock(spec=JobContext)
    mock_ctx.connect = AsyncMock()
    mock_ctx.room = MagicMock()
    mock_ctx.room.name = "call-room-opts-test"
    mock_ctx.room.on = MagicMock()
    mock_ctx.shutdown = MagicMock()
    mock_ctx.add_shutdown_callback = MagicMock()
    mock_ctx.proc = MagicMock()
    mock_ctx.proc.userdata = {}

    with (
        patch.dict(os.environ, MOCK_ENV, clear=True),
        patch("main.ClinicClient"),
        patch("main.AgentSession") as mock_session_cls,
        patch("main.SamvaadReceptionist"),
    ):
        mock_session_instance = MagicMock()
        mock_session_instance.on = MagicMock()
        mock_session_instance.start = AsyncMock()
        mock_session_instance.say = AsyncMock()
        mock_session_cls.return_value = mock_session_instance

        await entrypoint(mock_ctx)

        # Inspect AgentSession kwargs
        _, session_kwargs = mock_session_cls.call_args
        assert session_kwargs["user_away_timeout"] == 10.0

        conn_options = session_kwargs["conn_options"]
        assert conn_options is not None
        assert conn_options.llm_conn_options.max_retry == 1
        assert conn_options.llm_conn_options.timeout == 12.0


async def test_entrypoint_silence_handler_prompts_at_10s_and_says_goodbye_at_25s():
    """Verify inactivity handler prompts caller on away (10s) and says goodbye after 25s total silence."""
    mock_ctx = MagicMock(spec=JobContext)
    mock_ctx.connect = AsyncMock()
    mock_ctx.room = MagicMock()
    mock_ctx.room.name = "call-room-silence-test"
    mock_ctx.room.on = MagicMock()
    mock_ctx.shutdown = MagicMock()
    mock_ctx.add_shutdown_callback = MagicMock()
    mock_ctx.proc = MagicMock()
    mock_ctx.proc.userdata = {}

    session_handlers = {}

    def mock_on(event, fn=None):
        def dec(f):
            session_handlers[event] = f
            return f
        if fn:
            session_handlers[event] = fn
            return fn
        return dec

    with (
        patch.dict(os.environ, MOCK_ENV, clear=True),
        patch("main.ClinicClient"),
        patch("main.AgentSession") as mock_session_cls,
        patch("main.SamvaadReceptionist"),
        patch("main.get_config", return_value=replace(get_config(), SILENCE_GOODBYE_DELAY_SECONDS=0.01)),
    ):
        mock_session_instance = MagicMock()
        mock_session_instance.on.side_effect = mock_on
        mock_session_instance.start = AsyncMock()
        mock_session_instance.say = AsyncMock()
        mock_session_cls.return_value = mock_session_instance

        await entrypoint(mock_ctx)

        assert "user_state_changed" in session_handlers
        away_event = MagicMock()
        away_event.new_state = "away"

        # Trigger user away event (10s silence)
        session_handlers["user_state_changed"](away_event)

        # Allow prompt and 0.01s goodbye delay to execute cleanly
        await asyncio.sleep(0.05)

        # Verified 10s prompt was spoken
        mock_session_instance.say.assert_any_call(SILENCE_PROMPT, allow_interruptions=True)

        # Verified goodbye was spoken and shutdown called
        mock_session_instance.say.assert_any_call(SILENCE_GOODBYE, allow_interruptions=False)
        mock_ctx.shutdown.assert_called_with(reason="silence / user inactivity")


async def test_entrypoint_user_activity_cancels_goodbye_timer():
    """Verify user speaking cancels pending goodbye timer."""
    mock_ctx = MagicMock(spec=JobContext)
    mock_ctx.connect = AsyncMock()
    mock_ctx.room = MagicMock()
    mock_ctx.room.name = "call-room-activity-test"
    mock_ctx.room.on = MagicMock()
    mock_ctx.shutdown = MagicMock()
    mock_ctx.add_shutdown_callback = MagicMock()
    mock_ctx.proc = MagicMock()
    mock_ctx.proc.userdata = {}

    session_handlers = {}

    def mock_on(event, fn=None):
        def dec(f):
            session_handlers[event] = f
            return f
        if fn:
            session_handlers[event] = fn
            return fn
        return dec

    with (
        patch.dict(os.environ, MOCK_ENV, clear=True),
        patch("main.ClinicClient"),
        patch("main.AgentSession") as mock_session_cls,
        patch("main.SamvaadReceptionist"),
        patch("main.get_config", return_value=replace(get_config(), SILENCE_GOODBYE_DELAY_SECONDS=5.0)),
    ):
        mock_session_instance = MagicMock()
        mock_session_instance.on.side_effect = mock_on
        mock_session_instance.start = AsyncMock()
        mock_session_instance.say = AsyncMock()
        mock_session_cls.return_value = mock_session_instance

        await entrypoint(mock_ctx)

        # Trigger away
        away_event = MagicMock()
        away_event.new_state = "away"
        session_handlers["user_state_changed"](away_event)
        # Yield to let _on_user_away start and create goodbye_timer_task
        await asyncio.sleep(0.02)

        # Now caller speaks before the timer finishes
        speaking_event = MagicMock()
        speaking_event.new_state = "speaking"
        session_handlers["user_state_changed"](speaking_event)
        await asyncio.sleep(0.02)

        # Shutdown should NOT have been called for inactivity
        assert not any(
            call.kwargs.get("reason") == "silence / user inactivity"
            for call in mock_ctx.shutdown.call_args_list
        )
        assert not any(
            call.kwargs.get("reason") == "silence / user inactivity"
            for call in mock_ctx.shutdown.call_args_list
        )


async def test_entrypoint_disconnect_handlers_trigger_shutdown():
    """Verify that caller disconnect and session close trigger ctx.shutdown."""
    mock_ctx = MagicMock(spec=JobContext)
    mock_ctx.connect = AsyncMock()
    mock_ctx.room = MagicMock()
    mock_ctx.room.name = "call-room-test-456"
    session_event_handlers = {}
    room_event_handlers = {}

    def mock_session_on(event, fn=None):
        def dec(f):
            session_event_handlers[event] = f
            return f
        if fn:
            session_event_handlers[event] = fn
            return fn
        return dec

    def mock_room_on(event, fn=None):
        def dec(f):
            room_event_handlers[event] = f
            return f
        if fn:
            room_event_handlers[event] = fn
            return fn
        return dec

    mock_ctx.room.on.side_effect = mock_room_on
    mock_ctx.shutdown = MagicMock()
    mock_ctx.add_shutdown_callback = MagicMock()
    mock_ctx.proc = MagicMock()
    mock_ctx.proc.userdata = {}

    with (
        patch.dict(os.environ, MOCK_ENV, clear=True),
        patch("main.ClinicClient"),
        patch("main.AgentSession") as mock_session_cls,
        patch("main.SamvaadReceptionist"),
    ):
        mock_session_instance = MagicMock()
        mock_session_instance.on.side_effect = mock_session_on
        mock_session_instance.start = AsyncMock()
        mock_session_instance.say = AsyncMock()
        mock_session_cls.return_value = mock_session_instance

        await entrypoint(mock_ctx)

        # Ensure "close" event on session triggers shutdown
        assert "close" in session_event_handlers
        close_event = MagicMock()
        close_event.reason = "user hung up"
        session_event_handlers["close"](close_event)
        mock_ctx.shutdown.assert_called_with(reason="caller disconnected")

        # Ensure "participant_disconnected" event on room triggers shutdown
        assert "participant_disconnected" in room_event_handlers
        participant = MagicMock()
        participant.identity = "caller-1"
        room_event_handlers["participant_disconnected"](participant)
        mock_ctx.shutdown.assert_called_with(reason="participant disconnected")


def test_room_options_text_input_enabled_by_default():
    """Verify default RoomOptions enables text_input so agent accepts lk.chat messages."""
    opts = room_io.RoomOptions(close_on_disconnect=True, delete_room_on_close=True)
    text_input_opts = opts.get_text_input_options()
    assert text_input_opts is not None
    text_output_opts = opts.get_text_output_options()
    assert text_output_opts is not None


async def test_entrypoint_handles_premature_disconnect_during_say():
    """Verify that a RuntimeError during session.say does not raise out."""
    mock_ctx = MagicMock(spec=JobContext)
    mock_ctx.connect = AsyncMock()
    mock_ctx.room = MagicMock()
    mock_ctx.room.name = "call-room-test-789"
    mock_ctx.room.on = MagicMock()
    mock_ctx.shutdown = MagicMock()
    mock_ctx.add_shutdown_callback = MagicMock()
    mock_ctx.proc = MagicMock()
    mock_ctx.proc.userdata = {}

    with (
        patch.dict(os.environ, MOCK_ENV, clear=True),
        patch("main.ClinicClient"),
        patch("main.AgentSession") as mock_session_cls,
        patch("main.SamvaadReceptionist"),
    ):
        mock_session_instance = MagicMock()
        mock_session_instance.on = MagicMock()
        mock_session_instance.start = AsyncMock()
        mock_session_instance.say = AsyncMock(side_effect=RuntimeError("AgentSession is closing"))
        mock_session_cls.return_value = mock_session_instance

        # Should NOT raise RuntimeError
        await entrypoint(mock_ctx)


async def test_backend_down_at_call_start_still_greets_without_crash():
    """Verify that if backend is completely down when call connects, agent still greets cleanly."""
    mock_ctx = MagicMock(spec=JobContext)
    mock_ctx.connect = AsyncMock()
    mock_ctx.room = MagicMock()
    mock_ctx.room.name = "call-room-backend-down"
    mock_ctx.room.on = MagicMock()
    mock_ctx.shutdown = MagicMock()
    mock_ctx.add_shutdown_callback = MagicMock()
    mock_ctx.proc = MagicMock()
    mock_ctx.proc.userdata = {}

    with (
        patch.dict(os.environ, MOCK_ENV, clear=True),
        patch("main.AgentSession") as mock_session_cls,
    ):
        mock_session_instance = MagicMock()
        mock_session_instance.on = MagicMock()
        mock_session_instance.start = AsyncMock()
        mock_session_instance.say = AsyncMock()
        mock_session_cls.return_value = mock_session_instance

        # Run entrypoint with real (offline) ClinicClient pointing to unreachable port
        with patch.dict(os.environ, {"BACKEND_BASE_URL": "http://127.0.0.1:59999"}):
            await entrypoint(mock_ctx)

        # Greeting must have been spoken
        mock_session_instance.say.assert_called_with(GREETING, allow_interruptions=True)


async def test_entrypoint_custom_silence_and_llm_timeouts():
    """Verify AgentSession honors custom USER_AWAY_TIMEOUT_SECONDS and LLM_TIMEOUT_SECONDS from config."""
    mock_ctx = MagicMock(spec=JobContext)
    mock_ctx.connect = AsyncMock()
    mock_ctx.room = MagicMock()
    mock_ctx.room.name = "call-room-custom-timeouts"
    mock_ctx.room.on = MagicMock()
    mock_ctx.shutdown = MagicMock()
    mock_ctx.add_shutdown_callback = MagicMock()
    mock_ctx.proc = MagicMock()
    mock_ctx.proc.userdata = {}

    custom_cfg = replace(
        get_config(),
        USER_AWAY_TIMEOUT_SECONDS=120.0,
        SILENCE_GOODBYE_DELAY_SECONDS=300.0,
        LLM_TIMEOUT_SECONDS=15.0,
    )

    with (
        patch.dict(os.environ, MOCK_ENV, clear=True),
        patch("main.ClinicClient"),
        patch("main.AgentSession") as mock_session_cls,
        patch("main.SamvaadReceptionist"),
        patch("main.get_config", return_value=custom_cfg),
    ):
        mock_session_instance = MagicMock()
        mock_session_instance.on = MagicMock()
        mock_session_instance.start = AsyncMock()
        mock_session_instance.say = AsyncMock()
        mock_session_cls.return_value = mock_session_instance

        await entrypoint(mock_ctx)

        _, session_kwargs = mock_session_cls.call_args
        assert session_kwargs["user_away_timeout"] == 120.0

        conn_options = session_kwargs["conn_options"]
        assert conn_options is not None
        assert conn_options.llm_conn_options.timeout == 15.0


def test_build_session_connect_options_defaults_and_custom():
    """Verify build_session_connect_options honors LLM_TIMEOUT_SECONDS default and custom config."""
    with patch.dict(os.environ, MOCK_ENV, clear=True):
        conn_opts = build_session_connect_options()
        assert conn_opts.llm_conn_options.max_retry == 1
        assert conn_opts.llm_conn_options.timeout == 12.0

        custom_cfg = replace(get_config(), LLM_TIMEOUT_SECONDS=20.0)
        custom_opts = build_session_connect_options(custom_cfg)
        assert custom_opts.llm_conn_options.timeout == 20.0


async def test_create_agent_session_wires_timeouts_and_connect_options():
    """Verify create_agent_session creates AgentSession with correct options."""
    mock_llm = MagicMock()
    with patch.dict(os.environ, MOCK_ENV, clear=True):
        session = create_agent_session(llm=mock_llm)
        assert session.conn_options.llm_conn_options.timeout == 12.0
        assert session.conn_options.llm_conn_options.max_retry == 1
        assert session._opts.user_away_timeout == 10.0
        await session.aclose()


async def test_registered_shutdown_callback_is_coroutine_and_syncs_turns_and_outcome():
    """Verify registered shutdown callback is a coroutine function that awaits sync_call before exit."""
    import inspect

    mock_ctx = MagicMock(spec=JobContext)
    mock_ctx.connect = AsyncMock()
    mock_ctx.room = MagicMock()
    mock_ctx.room.name = "call-room-cb-test"
    mock_ctx.room.on = MagicMock()
    mock_ctx.shutdown = MagicMock()
    mock_ctx.add_shutdown_callback = MagicMock()
    mock_ctx.proc = MagicMock()
    mock_ctx.proc.userdata = {}

    mock_client = AsyncMock()
    mock_client.sync_call = AsyncMock()
    mock_client.aclose = AsyncMock()

    mock_llm = MagicMock()
    mock_stream = AsyncMock()
    mock_stream.collect.return_value = MagicMock(text="Caller booked Dr. Sharma morning slot.")
    mock_llm.chat.return_value = mock_stream

    with (
        patch.dict(os.environ, MOCK_ENV, clear=True),
        patch("main.ClinicClient", return_value=mock_client),
        patch("main.AgentSession") as mock_session_cls,
        patch("livekit.plugins.google.LLM", return_value=mock_llm),
    ):
        mock_session_instance = MagicMock()
        mock_session_instance.on = MagicMock()
        mock_session_instance.start = AsyncMock()
        mock_session_instance.say = AsyncMock()
        mock_session_cls.return_value = mock_session_instance

        await entrypoint(mock_ctx)

        # 1. Registered callback exists and is a coroutine function
        mock_ctx.add_shutdown_callback.assert_called_once()
        shutdown_cb = mock_ctx.add_shutdown_callback.call_args[0][0]
        assert inspect.iscoroutinefunction(shutdown_cb)

        # Retrieve CallLogger attached to session
        call_logger = getattr(mock_session_instance, "call_logger")
        assert call_logger is not None

        # 2. Populate turns and outcome
        call_logger.record_tool_result("book_appointment", success=True, phone="9826112345")
        call_logger.on_conversation_item_added(llm.ChatMessage(role="user", content=["Doctor chahiye"]))
        call_logger.on_conversation_item_added(llm.ChatMessage(role="assistant", content=["Ji bilkul"]))

        # 3. Invoke shutdown callback
        await shutdown_cb("session closed")

        # 4. Verify sync_call is awaited with turns, outcome, phone, and room
        mock_client.sync_call.assert_awaited_once()
        kwargs = mock_client.sync_call.call_args.kwargs
        assert kwargs["room_name"] == "call-room-cb-test"
        assert kwargs["caller_phone"] == "9826112345"
        assert kwargs["outcome"] == "BOOKED"
        assert len(kwargs["turns"]) == 2
        assert kwargs["turns"][0]["role"] == "user"
        assert kwargs["turns"][1]["role"] == "agent"
        assert kwargs["summary"] == "Caller booked Dr. Sharma morning slot."

        # 5. Verify client aclose was also awaited
        mock_client.aclose.assert_awaited_once()


async def test_registered_shutdown_callback_syncs_turns_even_when_summary_fails():
    """Verify sync_call runs with empty summary and full turns when summary generation fails."""
    import inspect

    mock_ctx = MagicMock(spec=JobContext)
    mock_ctx.connect = AsyncMock()
    mock_ctx.room = MagicMock()
    mock_ctx.room.name = "call-room-summary-fail"
    mock_ctx.room.on = MagicMock()
    mock_ctx.shutdown = MagicMock()
    mock_ctx.add_shutdown_callback = MagicMock()
    mock_ctx.proc = MagicMock()
    mock_ctx.proc.userdata = {}

    mock_client = AsyncMock()
    mock_client.sync_call = AsyncMock()
    mock_client.aclose = AsyncMock()

    # LLM raises an error during summary generation
    mock_llm = MagicMock()
    mock_llm.chat.side_effect = RuntimeError("Gemini 503 Service Unavailable")

    with (
        patch.dict(os.environ, MOCK_ENV, clear=True),
        patch("main.ClinicClient", return_value=mock_client),
        patch("main.AgentSession") as mock_session_cls,
        patch("livekit.plugins.google.LLM", return_value=mock_llm),
    ):
        mock_session_instance = MagicMock()
        mock_session_instance.on = MagicMock()
        mock_session_instance.start = AsyncMock()
        mock_session_instance.say = AsyncMock()
        mock_session_cls.return_value = mock_session_instance

        await entrypoint(mock_ctx)

        shutdown_cb = mock_ctx.add_shutdown_callback.call_args[0][0]
        assert inspect.iscoroutinefunction(shutdown_cb)

        call_logger = getattr(mock_session_instance, "call_logger")
        call_logger.record_tool_result("get_clinic_info", success=True)
        call_logger.on_conversation_item_added(llm.ChatMessage(role="user", content=["Timing batayein"]))
        call_logger.on_conversation_item_added(llm.ChatMessage(role="assistant", content=["9 se 7"]))

        # Execute shutdown callback
        await shutdown_cb("participant disconnected")

        # sync_call MUST still be awaited, falling back to empty summary
        mock_client.sync_call.assert_awaited_once()
        kwargs = mock_client.sync_call.call_args.kwargs
        assert kwargs["room_name"] == "call-room-summary-fail"
        assert kwargs["outcome"] == "INFO"
        assert kwargs["summary"] == ""
        assert len(kwargs["turns"]) == 2
        mock_client.aclose.assert_awaited_once()
