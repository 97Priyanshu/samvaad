"""Tests for agent/config.py validation and fail-fast behavior."""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest
from config import REQUIRED_ENV_VARS, Settings, load_config


MOCK_VALID_ENV = {
    "LIVEKIT_URL": "wss://test.livekit.cloud",
    "LIVEKIT_API_KEY": "test_lk_key",
    "LIVEKIT_API_SECRET": "test_lk_secret",
    "BACKEND_BASE_URL": "http://127.0.0.1:8000",
    "AGENT_API_KEY": "test_agent_key",
    "SARVAM_API_KEY": "test_sarvam_key",
    "GEMINI_API_KEY": "test_gemini_key",
}


def test_config_loads_successfully_when_all_variables_present():
    """Verify that settings are correctly loaded when all required variables are set."""
    with patch.dict(os.environ, MOCK_VALID_ENV, clear=True):
        settings = load_config(reload=True, load_env=False)
        assert isinstance(settings, Settings)
        assert settings.LIVEKIT_URL == "wss://test.livekit.cloud"
        assert settings.BACKEND_BASE_URL == "http://127.0.0.1:8000"
        assert settings.SARVAM_API_KEY == "test_sarvam_key"
        assert settings.GEMINI_API_KEY == "test_gemini_key"
        assert settings.SARVAM_STT_LANGUAGE == "hi-IN"
        assert settings.SARVAM_TTS_SPEAKER == "shubh"


def test_missing_single_required_var_raises_clear_error():
    """Verify that omitting a single required variable raises ValueError naming that variable."""
    env_without_sarvam = {k: v for k, v in MOCK_VALID_ENV.items() if k != "SARVAM_API_KEY"}

    with patch.dict(os.environ, env_without_sarvam, clear=True):
        with pytest.raises(ValueError) as exc_info:
            load_config(reload=True, load_env=False)

        error_msg = str(exc_info.value)
        assert "Missing required environment variable(s)" in error_msg
        assert "SARVAM_API_KEY" in error_msg
        assert "agent/.env.example" in error_msg


def test_missing_multiple_required_vars_lists_all_in_error():
    """Verify that omitting multiple variables lists all of them in the fail-fast error."""
    with patch.dict(os.environ, {}, clear=True):
        with pytest.raises(ValueError) as exc_info:
            load_config(reload=True, load_env=False)

        error_msg = str(exc_info.value)
        for var in REQUIRED_ENV_VARS:
            assert var in error_msg


def test_backend_url_fallback_for_backward_compatibility():
    """Verify that BACKEND_URL acts as fallback if BACKEND_BASE_URL is not set."""
    env = {k: v for k, v in MOCK_VALID_ENV.items() if k != "BACKEND_BASE_URL"}
    env["BACKEND_URL"] = "http://backend.internal:8000"

    with patch.dict(os.environ, env, clear=True):
        settings = load_config(reload=True, load_env=False)
        assert settings.BACKEND_BASE_URL == "http://backend.internal:8000"
