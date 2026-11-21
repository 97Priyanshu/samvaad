"""Tests for agent/main.py prewarm hook and session configuration."""

from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

from livekit.agents import JobProcess
from main import SamvaadReceptionist, prewarm, server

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


