"""Tests for agent/main.py prewarm hook and session configuration."""

from __future__ import annotations

import os
from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from livekit.agents import JobContext, JobProcess
from main import SamvaadReceptionist, entrypoint, prewarm, server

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
    "GEMINI_MAX_OUTPUT_TOKENS": "150",
}


def test_prewarm_hook_initializes_plugins_into_proc_userdata():
    """Verify that prewarm constructs STT, LLM, and TTS with low thinking and max output tokens."""
    proc = MagicMock(spec=JobProcess)
    proc.userdata = {}

    with patch.dict(os.environ, MOCK_ENV, clear=True):
        prewarm(proc)

        assert "stt" in proc.userdata
        assert "llm" in proc.userdata
        assert "tts" in proc.userdata

        llm_instance = proc.userdata["llm"]
        assert llm_instance.model == "gemini-3.5-flash-lite"
        assert llm_instance._opts.max_output_tokens == 150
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

        # Verified shutdown callback registered
        mock_ctx.add_shutdown_callback.assert_called_once_with(mock_client_instance.aclose)

        # Verified SamvaadReceptionist received the client and room name
        mock_receptionist_cls.assert_called_once_with(
            client=mock_client_instance, room_name="call-room-test-123"
        )

        # Verified session started with agent and room_options
        mock_session_instance.start.assert_awaited_once()
        _, kwargs = mock_session_instance.start.call_args
        assert kwargs["agent"] == mock_agent_instance
        assert kwargs["room"] == mock_ctx.room
        assert kwargs["room_options"].close_on_disconnect is True
        assert kwargs["room_options"].delete_room_on_close is True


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


async def test_entrypoint_handles_premature_disconnect_during_say():
    """Verify that a RuntimeError during session.say (e.g. caller already hung up) does not raise."""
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



