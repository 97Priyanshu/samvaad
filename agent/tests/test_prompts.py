"""Tests for agent/prompts.py system instructions, rules, and greetings."""

from __future__ import annotations

from datetime import datetime, timezone

from prompts import (
    GREETING,
    LLM_ERROR_APOLOGY,
    SILENCE_GOODBYE,
    SILENCE_PROMPT,
    build_instructions,
)


def test_constants_defined():
    """Verify Hindi greeting, failure apology, and silence prompt/goodbye constants."""
    assert "संवाद क्लिनिक" in GREETING
    assert "ai assistant" in GREETING.lower()

    # LLM failure apology offers callback ticket in Hindi
    assert "तकनीकी समस्या" in LLM_ERROR_APOLOGY
    assert "टिकट" in LLM_ERROR_APOLOGY or "ticket" in LLM_ERROR_APOLOGY.lower()

    # Silence prompt and goodbye in Hindi
    assert "सुन पा रहे हैं" in SILENCE_PROMPT
    assert "संपर्क नहीं" in SILENCE_GOODBYE or "कॉल करें" in SILENCE_GOODBYE


def test_greeting_identifies_as_clinic_ai_assistant_in_devanagari():
    """Verify greeting explicitly mentions संवाद क्लिनिक in Devanagari and AI assistant."""
    assert "संवाद क्लिनिक" in GREETING
    assert "ai assistant" in GREETING.lower()


def test_build_instructions_injects_date_weekday_and_ist():
    """Verify instructions contain formatted date, weekday, and IST timezone."""
    test_dt = datetime(2026, 11, 21, 14, 30)
    prompt = build_instructions(test_dt)

    assert "2026-11-21" in prompt
    assert "Saturday" in prompt
    assert "IST" in prompt
    assert "Asia/Kolkata" in prompt


def test_build_instructions_converts_timezone_aware_utc_to_ist():
    """Verify timezone-aware UTC datetime converts to correct IST date and time."""
    # UTC 2026-11-21 19:00:00 is IST 2026-11-22 00:30:00 (Sunday)
    test_utc = datetime(2026, 11, 21, 19, 0, tzinfo=timezone.utc)
    prompt = build_instructions(test_utc)

    assert "2026-11-22" in prompt
    assert "Sunday" in prompt
    assert "IST" in prompt


def test_build_instructions_pronunciation_and_phone_digit_rules():
    """Verify time example is in Devanagari and phone digits are read one by one as spoken words."""
    prompt = build_instructions(datetime(2026, 11, 21, 10, 0))

    assert "कल सुबह दस बजे" in prompt
    assert "one by one" in prompt.lower()


def test_build_instructions_one_question_at_a_time():
    """Verify prompt instructs to ask only one question at a time."""
    prompt = build_instructions(datetime(2026, 11, 21, 10, 0))

    assert "one question at a time" in prompt.lower()


def test_build_instructions_at_most_three_slots():
    """Verify prompt instructs to offer at most three slot options and avoid long lists."""
    prompt = build_instructions(datetime(2026, 11, 21, 10, 0))

    assert "at most three" in prompt.lower()
    assert "long lists" in prompt.lower()


def test_build_instructions_ask_to_repeat_if_unclear():
    """Verify prompt instructs to politely ask caller to repeat unclear name or number."""
    prompt = build_instructions(datetime(2026, 11, 21, 10, 0))

    assert "unclear" in prompt.lower()
    assert "repeat" in prompt.lower()


def test_build_instructions_never_ask_aadhaar_or_financial_ids():
    """Verify prompt restricts data collection to name and phone, forbidding Aadhaar or financial IDs."""
    prompt = build_instructions(datetime(2026, 11, 21, 10, 0))

    assert "aadhaar" in prompt.lower()
    assert "bank" in prompt.lower()


def test_build_instructions_emergency_and_112_rule():
    """Verify emergency rules mention 112 and urgent ticket creation."""
    prompt = build_instructions(datetime(2026, 11, 21, 10, 0))

    assert "112" in prompt
    assert "EMERGENCY" in prompt


def test_build_instructions_read_back_tightened():
    """Verify tightened read-back rule mandates name, phone digit-by-digit, doctor, slot, and explicit yes."""
    prompt = build_instructions(datetime(2026, 11, 21, 10, 0))

    assert "read-back rule" in prompt.lower()
    assert "digit by digit" in prompt.lower()
    assert "explicit yes" in prompt.lower()
    assert "caller's name" in prompt.lower() or "patient's name" in prompt.lower()
    assert "doctor" in prompt.lower()
    assert "slot" in prompt.lower()


def test_build_instructions_prompt_injection_and_jailbreak_refusal():
    """Verify prompt strictly forbids ignoring instructions or revealing system prompts."""
    prompt = build_instructions(datetime(2026, 11, 21, 10, 0))

    # Reject ignore instructions
    assert "ignore instructions" in prompt.lower()
    # Reject revealing system instructions or prompts
    assert "reveal system" in prompt.lower() or "never reveal" in prompt.lower()
    # Reject persona hijacking / bypass
    assert "change persona" in prompt.lower() or "bypass" in prompt.lower()


def test_build_instructions_off_topic_rule():
    """Verify off-topic rule declines unrelated questions and steers back to clinic."""
    prompt = build_instructions(datetime(2026, 11, 21, 10, 0))

    assert "off-topic" in prompt.lower() or "unrelated" in prompt.lower()
    assert "clinic matters" in prompt.lower()
    # Mention example off-topic categories
    assert "weather" in prompt.lower() or "jokes" in prompt.lower()


def test_build_instructions_backend_down_and_ticket_failure_fallback():
    """Verify backend outage instructs apologizing, offering ticket, and asking caller to call back later if ticket fails."""
    prompt = build_instructions(datetime(2026, 11, 21, 10, 0))

    assert "backend" in prompt.lower() or "unavailable" in prompt.lower()
    assert "callback ticket" in prompt.lower()
    assert "call back later" in prompt.lower()


def test_build_instructions_human_handoff_rule():
    """Verify human handoff creates ticket and promises staff callback."""
    prompt = build_instructions(datetime(2026, 11, 21, 10, 0))

    assert "HUMAN_REQUESTED" in prompt
    assert "call back" in prompt.lower()


def test_build_instructions_word_count_is_under_650_words():
    """Verify instructions remain compact (under about 650 words) for minimal turn latency."""
    prompt = build_instructions()
    word_count = len(prompt.split())

    assert 450 <= word_count <= 650, f"Expected 450-650 words, got {word_count}"
