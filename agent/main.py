"""Samvaad LiveKit Voice Agent Worker.

Provides a Hindi/Hinglish voice receptionist for clinic telephone & web callers.
Integrates:
- STT: Sarvam AI (Saaras) in Hindi (hi-IN)
- TTS: Sarvam AI (Bulbul v3) with Hindi voice ('shubh')
- LLM: Google Gemini (gemini-3.5-flash-lite)
- Turn Detection: STT-based turn detection as recommended by Sarvam & LiveKit docs
"""

from __future__ import annotations

import logging
from typing import Any

from livekit import agents
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    JobProcess,
    TurnHandlingOptions,
)
from livekit.plugins import google, sarvam

from config import get_config

logger = logging.getLogger("samvaad.agent")


class SamvaadReceptionist(Agent):
    """Hindi/Hinglish speaking receptionist agent for Samvaad clinic."""

    def __init__(self) -> None:
        super().__init__(
            instructions=(
                "You are Samvaad (संवाद), a warm, polite, and helpful voice receptionist for a healthcare clinic. "
                "Your role is to assist patients and callers over the phone.\n\n"
                "Language Guidelines:\n"
                "- Primary language: Hindi and natural conversational Hinglish (Hindi mixed with everyday English terms).\n"
                "- Tone: Warm, respectful, and reassuring. Always use polite Hindi honorifics like 'आप', 'जी', 'नमस्ते'.\n"
                "- Style: Keep sentences short, simple, and conversational. Do not use markdown, emojis, asterisks, or bullet points.\n"
                "- Purpose: Assist patients with clinic inquiries, doctor appointments, timings, and general guidance.\n"
                "- When greeting or acknowledging, be empathetic, patient, and welcoming."
            ),
        )


def prewarm(proc: JobProcess) -> None:
    """Prewarm hook to initialize STT, LLM, and TTS models before incoming calls.

    Eliminates the ~1.3s event loop initialization delay on cold start.
    """
    config = get_config()
    proc.userdata["stt"] = sarvam.STT(
        language=config.SARVAM_STT_LANGUAGE,
        model=config.SARVAM_STT_MODEL,
        mode="transcribe",
        flush_signal=True,
        api_key=config.SARVAM_API_KEY,
    )
    proc.userdata["llm"] = google.LLM(
        model=config.GEMINI_MODEL,
        api_key=config.GEMINI_API_KEY,
        max_output_tokens=config.GEMINI_MAX_OUTPUT_TOKENS,
        thinking_config={"thinking_level": config.GEMINI_THINKING_LEVEL},
    )
    proc.userdata["tts"] = sarvam.TTS(
        target_language_code=config.SARVAM_TTS_LANGUAGE,
        model=config.SARVAM_TTS_MODEL,
        speaker=config.SARVAM_TTS_SPEAKER,
        api_key=config.SARVAM_API_KEY,
    )


server = AgentServer(setup_fnc=prewarm)


@server.rtc_session(agent_name="samvaad-receptionist")
async def entrypoint(ctx: JobContext) -> None:
    """LiveKit agent session entrypoint for incoming voice calls."""
    config = get_config()
    logger.info("Initializing Samvaad voice session for room: %s", ctx.room.name)

    # 1. Connect to the LiveKit room
    await ctx.connect()

    # 2. Retrieve prewarmed STT/TTS/LLM instances from proc.userdata or create fallback
    stt_plugin = (ctx.proc.userdata.get("stt") if hasattr(ctx, "proc") and ctx.proc else None) or sarvam.STT(
        language=config.SARVAM_STT_LANGUAGE,
        model=config.SARVAM_STT_MODEL,
        mode="transcribe",
        flush_signal=True,
        api_key=config.SARVAM_API_KEY,
    )
    llm_plugin = (ctx.proc.userdata.get("llm") if hasattr(ctx, "proc") and ctx.proc else None) or google.LLM(
        model=config.GEMINI_MODEL,
        api_key=config.GEMINI_API_KEY,
        max_output_tokens=config.GEMINI_MAX_OUTPUT_TOKENS,
        thinking_config={"thinking_level": config.GEMINI_THINKING_LEVEL},
    )
    tts_plugin = (ctx.proc.userdata.get("tts") if hasattr(ctx, "proc") and ctx.proc else None) or sarvam.TTS(
        target_language_code=config.SARVAM_TTS_LANGUAGE,
        model=config.SARVAM_TTS_MODEL,
        speaker=config.SARVAM_TTS_SPEAKER,
        api_key=config.SARVAM_API_KEY,
    )

    # 3. Configure the AgentSession using prewarmed instances
    session = AgentSession(
        stt=stt_plugin,
        llm=llm_plugin,
        tts=tts_plugin,
        turn_handling=TurnHandlingOptions(
            turn_detection="stt",
            endpointing={"min_delay": 0.07},
        ),
    )

    # 3. Start the session with our receptionist agent
    agent = SamvaadReceptionist()
    await session.start(agent=agent, room=ctx.room)

    # 4. Greet the caller warmly in Hindi
    greeting_text = (
        "नमस्ते! मैं संवाद क्लिनिक का वॉइस रिसेप्शनिस्ट बोल रहा हूँ। "
        "आज मैं आपकी क्या सहायता कर सकता हूँ?"
    )
    await session.say(greeting_text, allow_interruptions=True)


if __name__ == "__main__":
    agents.cli.run_app(server)
