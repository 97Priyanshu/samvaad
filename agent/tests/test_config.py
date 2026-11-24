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
        assert settings.GEMINI_MODEL == "gemini-3.5-flash-lite"
        assert settings.GEMINI_THINKING_LEVEL == "low"
        assert settings.GEMINI_MAX_OUTPUT_TOKENS == 800
        assert settings.USER_AWAY_TIMEOUT_SECONDS == 10.0
        assert settings.SILENCE_GOODBYE_DELAY_SECONDS == 15.0
        assert settings.LLM_TIMEOUT_SECONDS == 12.0
        assert settings.TOOL_FILLER_ENABLED is True
        assert settings.LOG_LEVEL == "INFO"


def test_custom_gemini_thinking_level_and_max_output_tokens():
    """Verify custom GEMINI_THINKING_LEVEL and GEMINI_MAX_OUTPUT_TOKENS are properly parsed."""
    custom_env = dict(MOCK_VALID_ENV)
    custom_env["GEMINI_THINKING_LEVEL"] = "minimal"
    custom_env["GEMINI_MAX_OUTPUT_TOKENS"] = "200"

    with patch.dict(os.environ, custom_env, clear=True):
        settings = load_config(reload=True, load_env=False)
        assert settings.GEMINI_THINKING_LEVEL == "minimal"
        assert settings.GEMINI_MAX_OUTPUT_TOKENS == 200


def test_invalid_gemini_thinking_level_raises_error():
    """Verify unsupported thinking level raises ValueError naming allowed values."""
    invalid_env = dict(MOCK_VALID_ENV)
    invalid_env["GEMINI_THINKING_LEVEL"] = "high"

    with patch.dict(os.environ, invalid_env, clear=True):
        with pytest.raises(ValueError) as exc_info:
            load_config(reload=True, load_env=False)
        assert "Invalid GEMINI_THINKING_LEVEL" in str(exc_info.value)
        assert "'low' or 'minimal'" in str(exc_info.value)


def test_invalid_gemini_max_output_tokens_raises_error():
    """Verify non-integer or non-positive max output tokens raises ValueError."""
    for invalid_val in ["abc", "-10", "0"]:
        invalid_env = dict(MOCK_VALID_ENV)
        invalid_env["GEMINI_MAX_OUTPUT_TOKENS"] = invalid_val

        with patch.dict(os.environ, invalid_env, clear=True):
            with pytest.raises(ValueError) as exc_info:
                load_config(reload=True, load_env=False)
            assert "Invalid GEMINI_MAX_OUTPUT_TOKENS" in str(exc_info.value)


def test_custom_silence_and_llm_timeouts():
    """Verify custom silence-handling and LLM timeout settings are properly parsed."""
    custom_env = dict(MOCK_VALID_ENV)
    custom_env["USER_AWAY_TIMEOUT_SECONDS"] = "120"
    custom_env["SILENCE_GOODBYE_DELAY_SECONDS"] = "300"
    custom_env["LLM_TIMEOUT_SECONDS"] = "12.5"

    with patch.dict(os.environ, custom_env, clear=True):
        settings = load_config(reload=True, load_env=False)
        assert settings.USER_AWAY_TIMEOUT_SECONDS == 120.0
        assert settings.SILENCE_GOODBYE_DELAY_SECONDS == 300.0
        assert settings.LLM_TIMEOUT_SECONDS == 12.5


def test_invalid_silence_and_llm_timeouts_raise_error():
    """Verify non-numeric or non-positive timeouts raise ValueError."""
    for var_name in [
        "USER_AWAY_TIMEOUT_SECONDS",
        "SILENCE_GOODBYE_DELAY_SECONDS",
        "LLM_TIMEOUT_SECONDS",
    ]:
        for invalid_val in ["abc", "-5", "0"]:
            invalid_env = dict(MOCK_VALID_ENV)
            invalid_env[var_name] = invalid_val

            with patch.dict(os.environ, invalid_env, clear=True):
                with pytest.raises(ValueError) as exc_info:
                    load_config(reload=True, load_env=False)
                assert f"Invalid {var_name}" in str(exc_info.value)


def test_llm_timeout_below_gemini_minimum_raises_error():
    """Verify LLM_TIMEOUT_SECONDS below 10.0 raises ValueError mentioning Gemini minimum."""
    for invalid_val in ["8", "8.0", "9.9", "0", "-5"]:
        invalid_env = dict(MOCK_VALID_ENV)
        invalid_env["LLM_TIMEOUT_SECONDS"] = invalid_val

        with patch.dict(os.environ, invalid_env, clear=True):
            with pytest.raises(ValueError) as exc_info:
                load_config(reload=True, load_env=False)
            msg = str(exc_info.value)
            assert "Invalid LLM_TIMEOUT_SECONDS" in msg
            assert "10" in msg
            assert "Gemini" in msg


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


def test_log_level_configuration():
    """Verify custom LOG_LEVEL values are properly parsed and configure samvaad loggers."""
    import logging

    for level_name in ["DEBUG", "WARNING", "ERROR", "CRITICAL"]:
        custom_env = dict(MOCK_VALID_ENV)
        custom_env["LOG_LEVEL"] = level_name

        with patch.dict(os.environ, custom_env, clear=True):
            settings = load_config(reload=True, load_env=False)
            assert settings.LOG_LEVEL == level_name
            expected_num = getattr(logging, level_name)
            assert logging.getLogger("samvaad").level == expected_num
            assert logging.getLogger("samvaad.agent").level == expected_num
            assert logging.getLogger("samvaad.tools").level == expected_num


def test_invalid_log_level_raises_error():
    """Verify invalid LOG_LEVEL raises ValueError naming allowed values."""
    invalid_env = dict(MOCK_VALID_ENV)
    invalid_env["LOG_LEVEL"] = "INVALID_LEVEL"

    with patch.dict(os.environ, invalid_env, clear=True):
        with pytest.raises(ValueError) as exc_info:
            load_config(reload=True, load_env=False)
        msg = str(exc_info.value)
        assert "Invalid LOG_LEVEL" in msg
        assert "DEBUG" in msg
        assert "INFO" in msg


def test_tool_filler_enabled_setting():
    """Verify TOOL_FILLER_ENABLED is parsed correctly for boolean flags."""
    for raw_val, expected in [
        ("false", False),
        ("0", False),
        ("no", False),
        ("true", True),
        ("1", True),
        ("yes", True),
    ]:
        custom_env = dict(MOCK_VALID_ENV)
        custom_env["TOOL_FILLER_ENABLED"] = raw_val

        with patch.dict(os.environ, custom_env, clear=True):
            settings = load_config(reload=True, load_env=False)
            assert settings.TOOL_FILLER_ENABLED is expected


def test_config_loads_with_no_env_file_present_using_real_env():
    """Verify config loads successfully when no .env file exists and values come from environment."""
    with patch.dict(os.environ, MOCK_VALID_ENV, clear=True):
        settings = load_config(env_path="nonexistent_test.env", reload=True, load_env=True)
        assert settings.LIVEKIT_URL == "wss://test.livekit.cloud"
        assert settings.BACKEND_BASE_URL == "http://127.0.0.1:8000"


def test_config_fails_fast_when_no_env_file_present_and_variable_missing():
    """Verify clear fail-fast error when no .env file exists and a required variable is missing."""
    incomplete_env = {k: v for k, v in MOCK_VALID_ENV.items() if k != "AGENT_API_KEY"}
    with patch.dict(os.environ, incomplete_env, clear=True):
        with pytest.raises(ValueError) as exc_info:
            load_config(env_path="nonexistent_test.env", reload=True, load_env=True)
        assert "Missing required environment variable(s)" in str(exc_info.value)
        assert "AGENT_API_KEY" in str(exc_info.value)

