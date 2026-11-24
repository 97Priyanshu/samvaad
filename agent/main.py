"""Samvaad LiveKit Voice Agent Worker.

Provides a Hindi/Hinglish voice receptionist for clinic telephone & web callers.
Integrates:
- STT: Sarvam AI (Saaras) in Hindi (hi-IN)
- TTS: Sarvam AI (Bulbul v3) with Hindi voice ('shubh')
- LLM: Google Gemini (gemini-3.5-flash-lite)
- Turn Detection: STT-based turn detection as recommended by Sarvam & LiveKit docs
"""

from __future__ import annotations

import asyncio
from datetime import datetime
import logging
import ssl
from typing import Any, AsyncIterable

from livekit import agents
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    APIConnectOptions,
    JobContext,
    JobProcess,
    ModelSettings,
    TurnHandlingOptions,
    llm,
    room_io,
)
from livekit.agents.voice.agent_session import SessionConnectOptions
from livekit.plugins import google, sarvam

from call_logger import CallLogger
from clinic_client import ClinicClient
from config import configure_logging, get_config
from prompts import (
    GREETING,
    LLM_ERROR_APOLOGY,
    SILENCE_GOODBYE,
    SILENCE_PROMPT,
    build_instructions,
)
from tools import ClinicToolsMixin

logger = logging.getLogger("samvaad.agent")


class SamvaadReceptionist(Agent, ClinicToolsMixin):
    """Hindi/Hinglish speaking receptionist agent for Samvaad clinic."""

    def __init__(
        self,
        client: ClinicClient | None = None,
        room_name: str | None = None,
        now: datetime | None = None,
        call_logger: CallLogger | None = None,
    ) -> None:
        self._client = client
        self.room_name = room_name
        self.call_logger = call_logger
        super().__init__(
            instructions=build_instructions(now),
        )

    @property
    def client(self) -> ClinicClient:
        if self._client is None:
            self._client = ClinicClient()
        return self._client

    @client.setter
    def client(self, value: ClinicClient) -> None:
        self._client = value

    async def llm_node(
        self,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool],
        model_settings: ModelSettings,
    ) -> AsyncIterable[llm.ChatChunk | str]:
        """Process text generation with LLM, catching failures/timeouts to offer apology and callback."""
        try:
            generator = Agent.default.llm_node(self, chat_ctx, tools, model_settings)
            async for chunk in generator:
                yield chunk
        except Exception as exc:
            logger.error("LLM failure or timeout in llm_node: %s", exc, exc_info=True)
            yield LLM_ERROR_APOLOGY


def build_session_connect_options(config: Any | None = None) -> SessionConnectOptions:
    """Build LiveKit SessionConnectOptions with configured LLM timeout and retries."""
    cfg = config or get_config()
    return SessionConnectOptions(
        llm_conn_options=APIConnectOptions(
            max_retry=1,
            timeout=cfg.LLM_TIMEOUT_SECONDS,
        ),
    )


def create_agent_session(
    *,
    llm: Any,
    stt: Any | None = None,
    tts: Any | None = None,
    turn_handling: TurnHandlingOptions | None = None,
    user_away_timeout: float | None = None,
    conn_options: SessionConnectOptions | None = None,
    config: Any | None = None,
    loop: asyncio.AbstractEventLoop | None = None,
) -> AgentSession:
    """Create an AgentSession configured with standard timeouts and connection options."""
    cfg = config or get_config()
    kwargs: dict[str, Any] = {
        "llm": llm,
        "user_away_timeout": user_away_timeout if user_away_timeout is not None else cfg.USER_AWAY_TIMEOUT_SECONDS,
        "conn_options": conn_options if conn_options is not None else build_session_connect_options(cfg),
    }
    if stt is not None:
        kwargs["stt"] = stt
    if tts is not None:
        kwargs["tts"] = tts
    if turn_handling is not None:
        kwargs["turn_handling"] = turn_handling
    if loop is not None:
        kwargs["loop"] = loop
    return AgentSession(**kwargs)


def prewarm(proc: JobProcess) -> None:
    """Prewarm hook to initialize STT, LLM, TTS models and SSL context before incoming calls.

    Eliminates cold-start latency and prevents SSL context initialization from stalling event loop.
    """
    config = get_config()
    configure_logging(config.LOG_LEVEL)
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
    # Prewarm default SSL context to load Windows cert store in prewarm before calls arrive
    try:
        proc.userdata["ssl_context"] = ssl.create_default_context()
    except Exception as exc:
        logger.debug("SSL prewarm error (ignored): %s", exc)


server = AgentServer(setup_fnc=prewarm)


@server.rtc_session()
async def entrypoint(ctx: JobContext) -> None:
    """LiveKit agent session entrypoint for incoming voice calls."""
    config = get_config()
    logger.info("Initializing Samvaad voice session for room: %s", ctx.room.name)

    # 1. Connect to the LiveKit room
    await ctx.connect()

    # Create single ClinicClient instance for this session in worker thread (non-blocking SSL setup)
    clinic_client = await asyncio.to_thread(ClinicClient)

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

    # 3. Configure the AgentSession using prewarmed instances, shorter LLM timeouts, and inactivity handling
    session = create_agent_session(
        stt=stt_plugin,
        llm=llm_plugin,
        tts=tts_plugin,
        turn_handling=TurnHandlingOptions(
            turn_detection="stt",
            endpointing={"min_delay": 0.07},
        ),
        config=config,
    )

    # 4. Initialize CallLogger for tracking turns, telemetry, and shutdown sync
    call_logger = CallLogger(
        room_name=ctx.room.name,
        client=clinic_client,
        llm_instance=llm_plugin,
        llm_timeout=max(10.0, config.LLM_TIMEOUT_SECONDS),
    )
    call_logger.attach(session)
    setattr(session, "call_logger", call_logger)

    goodbye_timer_task: asyncio.Task[None] | None = None

    def _cancel_timers() -> None:
        nonlocal goodbye_timer_task
        if goodbye_timer_task is not None and not goodbye_timer_task.done():
            goodbye_timer_task.cancel()
            goodbye_timer_task = None

    async def _on_shutdown(reason: str = "") -> None:
        """Async shutdown callback to finish syncing call logs before closing client and exiting job."""
        _cancel_timers()
        try:
            await call_logger.on_shutdown(reason)
        finally:
            await clinic_client.aclose()

    # Register single async shutdown callback so sync_call finishes before job exits
    ctx.add_shutdown_callback(_on_shutdown)

    # 5. Inactivity / Silence Handling: prompt after silence, polite goodbye after configured delay
    async def _on_user_away() -> None:
        nonlocal goodbye_timer_task
        logger.info(
            "Caller silence detected (%ss user away); prompting caller",
            config.USER_AWAY_TIMEOUT_SECONDS,
        )
        try:
            await session.say(SILENCE_PROMPT, allow_interruptions=True)
        except Exception as exc:
            logger.debug("Prompt during user away interrupted or failed: %s", exc)

        async def _goodbye_after_silence() -> None:
            await asyncio.sleep(config.SILENCE_GOODBYE_DELAY_SECONDS)
            logger.info(
                "Inactivity timeout reached (%ss after prompt); saying goodbye and ending call",
                config.SILENCE_GOODBYE_DELAY_SECONDS,
            )
            try:
                await session.say(SILENCE_GOODBYE, allow_interruptions=False)
            except Exception as exc:
                logger.debug("Goodbye say interrupted or failed: %s", exc)
            ctx.shutdown(reason="silence / user inactivity")

        goodbye_timer_task = asyncio.create_task(_goodbye_after_silence())

    @session.on("user_state_changed")
    def _on_user_state_changed(ev: Any) -> None:
        nonlocal goodbye_timer_task
        new_state = getattr(ev, "new_state", None)
        if new_state == "away":
            if goodbye_timer_task is None or goodbye_timer_task.done():
                asyncio.create_task(_on_user_away())
        elif new_state in ("speaking", "listening"):
            if goodbye_timer_task is not None and not goodbye_timer_task.done():
                logger.info("Caller resumed activity, cancelling goodbye timer")
                goodbye_timer_task.cancel()
                goodbye_timer_task = None

    @session.on("conversation_item_added")
    def _on_user_activity(ev: Any) -> None:
        nonlocal goodbye_timer_task
        item = getattr(ev, "item", ev)
        if getattr(item, "role", None) == "user":
            if goodbye_timer_task is not None and not goodbye_timer_task.done():
                goodbye_timer_task.cancel()
                goodbye_timer_task = None

    @session.on("error")
    def _on_session_error(ev: Any) -> None:
        logger.error("Session error event: %s (source=%s)", getattr(ev, "error", ev), getattr(ev, "source", None))

    # 6. Handle caller disconnection cleanly without hanging or unhandled errors
    @session.on("close")
    def _on_session_close(ev: Any) -> None:
        logger.info("Agent session closed (reason=%s), shutting down job", getattr(ev, "reason", ev))
        _cancel_timers()
        ctx.shutdown(reason="caller disconnected")

    @ctx.room.on("participant_disconnected")
    def _on_participant_disconnected(participant: Any) -> None:
        logger.info(
            "Caller %s disconnected from room %s, shutting down job",
            getattr(participant, "identity", participant),
            ctx.room.name,
        )
        _cancel_timers()
        ctx.shutdown(reason="participant disconnected")

    # 7. Start the session with our receptionist agent wired to this call's client, room & logger
    agent = SamvaadReceptionist(
        client=clinic_client,
        room_name=ctx.room.name,
        call_logger=call_logger,
    )
    await session.start(
        agent=agent,
        room=ctx.room,
        room_options=room_io.RoomOptions(
            close_on_disconnect=True,
            delete_room_on_close=True,
        ),
    )

    # 8. Greet the caller warmly in Hindi, handling premature disconnect safely
    try:
        await session.say(GREETING, allow_interruptions=True)
    except RuntimeError as exc:
        logger.warning("Greeting interrupted by session close / disconnect: %s", exc)


if __name__ == "__main__":
    agents.cli.run_app(server)
