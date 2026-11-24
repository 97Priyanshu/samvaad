"""Configuration loader for the Samvaad LiveKit Voice Agent.

Loads environment variables from agent/.env using python-dotenv and fails fast
with clear error messages if required variables are missing.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

REQUIRED_ENV_VARS: list[str] = [
    "LIVEKIT_URL",
    "LIVEKIT_API_KEY",
    "LIVEKIT_API_SECRET",
    "BACKEND_BASE_URL",
    "AGENT_API_KEY",
    "SARVAM_API_KEY",
    "GEMINI_API_KEY",
]


@dataclass(frozen=True)
class Settings:
    """Strongly-typed application settings."""

    # LiveKit Cloud
    LIVEKIT_URL: str
    LIVEKIT_API_KEY: str
    LIVEKIT_API_SECRET: str

    # Django Backend API
    BACKEND_BASE_URL: str
    AGENT_API_KEY: str

    # Sarvam AI (STT & TTS)
    SARVAM_API_KEY: str
    SARVAM_STT_LANGUAGE: str = "hi-IN"
    SARVAM_STT_MODEL: str = "saaras:v4"
    SARVAM_TTS_LANGUAGE: str = "hi-IN"
    SARVAM_TTS_MODEL: str = "bulbul:v3"
    SARVAM_TTS_SPEAKER: str = "shubh"

    # Google Gemini LLM
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    GEMINI_THINKING_LEVEL: str = "low"
    GEMINI_MAX_OUTPUT_TOKENS: int = 800

    # Optional OpenAI LLM fallback
    OPENAI_API_KEY: str | None = None

    # Silence handling & timeouts
    USER_AWAY_TIMEOUT_SECONDS: float = 10.0
    SILENCE_GOODBYE_DELAY_SECONDS: float = 15.0
    LLM_TIMEOUT_SECONDS: float = 12.0

    # Spoken filler for slow tools
    TOOL_FILLER_ENABLED: bool = True

    # Logging level
    LOG_LEVEL: str = "INFO"


_SETTINGS: Settings | None = None


def load_config(
    env_path: Path | str | None = None,
    override: bool = False,
    reload: bool = False,
    load_env: bool = True,
) -> Settings:
    """Load settings from .env file and environment variables.

    Fails fast with a ValueError if any required environment variable is missing or empty.
    """
    global _SETTINGS
    if _SETTINGS is not None and not reload:
        return _SETTINGS

    if load_env:
        # Determine .env path: explicit path, or agent/.env, or cwd/.env
        if env_path is not None:
            target_path = Path(env_path)
            if target_path.exists():
                load_dotenv(dotenv_path=target_path, override=override)
        else:
            agent_dir = Path(__file__).resolve().parent
            target_path = agent_dir / ".env"

            if target_path.exists():
                load_dotenv(dotenv_path=target_path, override=override)
            else:
                # Fall back to default search if agent/.env doesn't exist
                load_dotenv(override=override)

    # Check for backward-compatibility aliases
    if not os.environ.get("BACKEND_BASE_URL") and os.environ.get("BACKEND_URL"):
        os.environ["BACKEND_BASE_URL"] = os.environ["BACKEND_URL"]

    if not os.environ.get("GEMINI_API_KEY") and os.environ.get("GOOGLE_API_KEY"):
        os.environ["GEMINI_API_KEY"] = os.environ["GOOGLE_API_KEY"]

    # Validate required variables
    missing: list[str] = [
        var for var in REQUIRED_ENV_VARS if not os.environ.get(var, "").strip()
    ]

    if missing:
        missing_str = ", ".join(missing)
        raise ValueError(
            f"Missing required environment variable(s): {missing_str}. "
            f"Please configure them in your agent/.env file (see agent/.env.example)."
        )

    # Validate GEMINI_THINKING_LEVEL
    gemini_thinking_level = os.environ.get("GEMINI_THINKING_LEVEL", "low").strip().lower()
    if gemini_thinking_level not in ("low", "minimal"):
        raise ValueError(
            f"Invalid GEMINI_THINKING_LEVEL: '{gemini_thinking_level}'. Allowed values are 'low' or 'minimal'."
        )

    # Validate GEMINI_MAX_OUTPUT_TOKENS
    max_tokens_raw = os.environ.get("GEMINI_MAX_OUTPUT_TOKENS", "800").strip()
    try:
        gemini_max_output_tokens = int(max_tokens_raw)
        if gemini_max_output_tokens <= 0:
            raise ValueError
    except ValueError:
        raise ValueError(
            f"Invalid GEMINI_MAX_OUTPUT_TOKENS: '{max_tokens_raw}'. Must be a positive integer."
        )

    # Validate USER_AWAY_TIMEOUT_SECONDS
    user_away_raw = os.environ.get("USER_AWAY_TIMEOUT_SECONDS", "10").strip()
    try:
        user_away_timeout = float(user_away_raw)
        if user_away_timeout <= 0:
            raise ValueError
    except ValueError:
        raise ValueError(
            f"Invalid USER_AWAY_TIMEOUT_SECONDS: '{user_away_raw}'. Must be a positive number."
        )

    # Validate SILENCE_GOODBYE_DELAY_SECONDS
    silence_goodbye_raw = os.environ.get("SILENCE_GOODBYE_DELAY_SECONDS", "15").strip()
    try:
        silence_goodbye_delay = float(silence_goodbye_raw)
        if silence_goodbye_delay <= 0:
            raise ValueError
    except ValueError:
        raise ValueError(
            f"Invalid SILENCE_GOODBYE_DELAY_SECONDS: '{silence_goodbye_raw}'. Must be a positive number."
        )

    # Validate LLM_TIMEOUT_SECONDS
    llm_timeout_raw = os.environ.get("LLM_TIMEOUT_SECONDS", "12").strip()
    try:
        llm_timeout = float(llm_timeout_raw)
    except ValueError:
        raise ValueError(
            f"Invalid LLM_TIMEOUT_SECONDS: '{llm_timeout_raw}'. Must be a positive number."
        )
    if llm_timeout < 10.0:
        raise ValueError(
            f"Invalid LLM_TIMEOUT_SECONDS: '{llm_timeout_raw}'. "
            f"Must be at least 10.0 seconds (Gemini API requires a minimum deadline of 10s)."
        )

    # Validate TOOL_FILLER_ENABLED
    filler_raw = os.environ.get("TOOL_FILLER_ENABLED", "true").strip().lower()
    tool_filler_enabled = filler_raw in ("true", "1", "yes")

    # Validate LOG_LEVEL
    log_level_raw = os.environ.get("LOG_LEVEL", "INFO").strip().upper()
    valid_log_levels = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
    if log_level_raw not in valid_log_levels:
        raise ValueError(
            f"Invalid LOG_LEVEL: '{log_level_raw}'. Allowed values are: {', '.join(valid_log_levels)}."
        )

    settings = Settings(
        LIVEKIT_URL=os.environ["LIVEKIT_URL"].strip(),
        LIVEKIT_API_KEY=os.environ["LIVEKIT_API_KEY"].strip(),
        LIVEKIT_API_SECRET=os.environ["LIVEKIT_API_SECRET"].strip(),
        BACKEND_BASE_URL=os.environ["BACKEND_BASE_URL"].strip(),
        AGENT_API_KEY=os.environ["AGENT_API_KEY"].strip(),
        SARVAM_API_KEY=os.environ["SARVAM_API_KEY"].strip(),
        SARVAM_STT_LANGUAGE=os.environ.get("SARVAM_STT_LANGUAGE", "hi-IN").strip(),
        SARVAM_STT_MODEL=os.environ.get("SARVAM_STT_MODEL", "saaras:v4").strip(),
        SARVAM_TTS_LANGUAGE=os.environ.get("SARVAM_TTS_LANGUAGE", "hi-IN").strip(),
        SARVAM_TTS_MODEL=os.environ.get("SARVAM_TTS_MODEL", "bulbul:v3").strip(),
        SARVAM_TTS_SPEAKER=os.environ.get("SARVAM_TTS_SPEAKER", "shubh").strip(),
        GEMINI_API_KEY=os.environ["GEMINI_API_KEY"].strip(),
        GEMINI_MODEL=os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
        GEMINI_THINKING_LEVEL=gemini_thinking_level,
        GEMINI_MAX_OUTPUT_TOKENS=gemini_max_output_tokens,
        OPENAI_API_KEY=os.environ.get("OPENAI_API_KEY", "").strip() or None,
        USER_AWAY_TIMEOUT_SECONDS=user_away_timeout,
        SILENCE_GOODBYE_DELAY_SECONDS=silence_goodbye_delay,
        LLM_TIMEOUT_SECONDS=llm_timeout,
        TOOL_FILLER_ENABLED=tool_filler_enabled,
        LOG_LEVEL=log_level_raw,
    )

    configure_logging(settings.LOG_LEVEL)

    _SETTINGS = settings
    return settings


def configure_logging(level: str | None = None) -> None:
    """Configure agent's own loggers to respect the configured LOG_LEVEL."""
    lvl = (level or getattr(get_config(), "LOG_LEVEL", "INFO")).upper()
    numeric_level = getattr(logging, lvl, logging.INFO)
    logging.getLogger("samvaad").setLevel(numeric_level)
    for name in (
        "samvaad.agent",
        "samvaad.call_logger",
        "samvaad.tools",
        "samvaad.clinic_client",
    ):
        logging.getLogger(name).setLevel(numeric_level)


def get_config() -> Settings:
    """Return the cached settings instance, loading it if not yet initialized."""
    return load_config()


def __getattr__(name: str) -> Any:
    """Provide module-level attribute access to settings, failing fast on first access."""
    cfg = get_config()
    if hasattr(cfg, name):
        return getattr(cfg, name)
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")
