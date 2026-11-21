"""LLM Latency Benchmark for Samvaad Voice Receptionist.

Benchmarks time to first streamed text chunk (TTFT) and total response time
for candidate Gemini models and thinking levels using the Gemini REST streaming
endpoint (streamGenerateContent with alt=sse).
"""

from __future__ import annotations

import json
import os
import re
import statistics
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

# Benchmark Configuration
MODELS: list[str] = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash",
]
THINKING_LEVELS: list[str] = [
    "minimal",
    "low",
    "default",
]
RUNS_PER_COMBINATION: int = 5
PAUSE_BETWEEN_RUNS_S: float = 1.0
TIMEOUT_SECONDS: float = 20.0
MAX_OUTPUT_TOKENS: int = 60
USER_MESSAGE: str = "mujhe kal doctor se milna hai"

DEFAULT_RECEPTIONIST_INSTRUCTIONS = (
    "You are Samvaad (संवाद), a warm, polite, and helpful voice receptionist for a healthcare clinic. "
    "Your role is to assist patients and callers over the phone.\n\n"
    "Language Guidelines:\n"
    "- Primary language: Hindi and natural conversational Hinglish (Hindi mixed with everyday English terms).\n"
    "- Tone: Warm, respectful, and reassuring. Always use polite Hindi honorifics like 'आप', 'जी', 'नमस्ते'.\n"
    "- Style: Keep sentences short, simple, and conversational. Do not use markdown, emojis, asterisks, or bullet points.\n"
    "- Purpose: Assist patients with clinic inquiries, doctor appointments, timings, and general guidance.\n"
    "- When greeting or acknowledging, be empathetic, patient, and welcoming."
)


def load_receptionist_instructions() -> str:
    """Read receptionist instructions from agent/main.py if available, or fall back to default."""
    main_path = Path(__file__).resolve().parent.parent / "main.py"
    if main_path.exists():
        try:
            content = main_path.read_text(encoding="utf-8")
            match = re.search(r'instructions=\(\s*"(.*?)"\s*\)', content, re.DOTALL)
            if match:
                raw_part = match.group(0).split("instructions=")[1].strip()
                import ast
                extracted = ast.literal_eval(raw_part)
                if isinstance(extracted, str) and extracted.strip():
                    return extracted.strip()
        except Exception:
            pass
    return DEFAULT_RECEPTIONIST_INSTRUCTIONS


def load_gemini_api_key() -> str:
    """Load GEMINI_API_KEY from agent/.env using python-dotenv. Never prints secret values."""
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if env_path.exists():
        load_dotenv(dotenv_path=env_path)
    else:
        load_dotenv()

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        api_key = os.environ.get("GOOGLE_API_KEY", "").strip()

    if not api_key:
        raise ValueError(
            f"GEMINI_API_KEY not found or empty in environment / {env_path}. "
            "Please configure it before running the benchmark."
        )
    return api_key


def build_request_payload(
    thinking_level: str,
    system_instruction: str,
    user_message: str,
) -> dict[str, Any]:
    """Construct the Gemini REST payload for streamGenerateContent."""
    generation_config: dict[str, Any] = {
        "maxOutputTokens": MAX_OUTPUT_TOKENS,
    }

    if thinking_level in ("minimal", "low"):
        generation_config["thinkingConfig"] = {
            "thinkingLevel": thinking_level,
        }
    # For "default", no thinkingConfig is added

    return {
        "systemInstruction": {
            "parts": [{"text": system_instruction}]
        },
        "contents": [
            {
                "role": "user",
                "parts": [{"text": user_message}],
            }
        ],
        "generationConfig": generation_config,
    }


@dataclass
class SingleRunResult:
    """Result of a single API streaming call."""
    success: bool
    ttft_s: float | None = None
    total_time_s: float | None = None
    error_code: str | None = None


@dataclass
class CombinationSummary:
    """Aggregated results for a model + thinking level combination."""
    model: str
    thinking_level: str
    successes: int = 0
    total_runs: int = RUNS_PER_COMBINATION
    ttfts: list[float] = field(default_factory=list)
    total_times: list[float] = field(default_factory=list)
    error_codes: set[str] = field(default_factory=set)

    @property
    def median_ttft_ms(self) -> float | None:
        if self.ttfts:
            return round(statistics.median(self.ttfts) * 1000.0, 1)
        return None

    @property
    def max_ttft_ms(self) -> float | None:
        if self.ttfts:
            return round(max(self.ttfts) * 1000.0, 1)
        return None

    @property
    def median_total_ms(self) -> float | None:
        if self.total_times:
            return round(statistics.median(self.total_times) * 1000.0, 1)
        return None


def execute_single_stream(
    client: httpx.Client,
    model: str,
    headers: dict[str, str],
    payload: dict[str, Any],
) -> SingleRunResult:
    """Execute a single streamGenerateContent call with SSE parsing."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse"

    start_time = time.perf_counter()
    ttft_s: float | None = None
    first_text_received = False

    try:
        with client.stream("POST", url, headers=headers, json=payload, timeout=TIMEOUT_SECONDS) as response:
            if response.status_code == 400:
                return SingleRunResult(
                    success=False,
                    error_code="unsupported",
                )
            if response.status_code != 200:
                return SingleRunResult(
                    success=False,
                    error_code=f"HTTP {response.status_code}",
                )

            for line in response.iter_lines():
                if not line:
                    continue
                line = line.strip()
                if not line.startswith("data: "):
                    continue

                data_str = line[len("data: "):].strip()
                if not data_str or data_str == "[DONE]":
                    continue

                try:
                    chunk = json.loads(data_str)
                except json.JSONDecodeError:
                    continue

                if "error" in chunk:
                    err_code = chunk["error"].get("code", "ERROR")
                    return SingleRunResult(
                        success=False,
                        error_code=f"HTTP {err_code}",
                    )

                candidates = chunk.get("candidates", [])
                for cand in candidates:
                    content = cand.get("content", {})
                    parts = content.get("parts", [])
                    for part in parts:
                        # Exclude internal reasoning thoughts from user-facing TTFT
                        if part.get("thought", False):
                            continue
                        text = part.get("text", "")
                        if text and not first_text_received:
                            ttft_s = time.perf_counter() - start_time
                            first_text_received = True

            total_time_s = time.perf_counter() - start_time

            if not first_text_received:
                return SingleRunResult(
                    success=False,
                    error_code="NO_TEXT",
                )

            return SingleRunResult(
                success=True,
                ttft_s=ttft_s,
                total_time_s=total_time_s,
            )

    except httpx.TimeoutException:
        return SingleRunResult(success=False, error_code="TIMEOUT")
    except httpx.HTTPError as exc:
        code = getattr(getattr(exc, "response", None), "status_code", None)
        return SingleRunResult(
            success=False,
            error_code=f"HTTP {code}" if code else "HTTP_ERR",
        )
    except Exception:
        return SingleRunResult(success=False, error_code="ERR")


def run_benchmark() -> list[CombinationSummary]:
    """Run benchmark matrix across all models and thinking levels."""
    api_key = load_gemini_api_key()
    system_instruction = load_receptionist_instructions()

    # Note: Secret key is sent ONLY in x-goog-api-key header, never in URL
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
    }

    summaries: list[CombinationSummary] = []
    total_combinations = len(MODELS) * len(THINKING_LEVELS)
    combo_idx = 0

    print("=" * 78)
    print("Samvaad LLM Latency Benchmark (Gemini REST streamGenerateContent alt=sse)")
    print(f"Models: {', '.join(MODELS)}")
    print(f"Thinking Levels: {', '.join(THINKING_LEVELS)}")
    print(f"Runs per combo: {RUNS_PER_COMBINATION} | Timeout: {TIMEOUT_SECONDS}s | Max Tokens: {MAX_OUTPUT_TOKENS}")
    print("=" * 78)

    with httpx.Client(timeout=TIMEOUT_SECONDS) as client:
        for model in MODELS:
            for thinking in THINKING_LEVELS:
                combo_idx += 1
                summary = CombinationSummary(model=model, thinking_level=thinking)
                payload = build_request_payload(thinking, system_instruction, USER_MESSAGE)

                print(f"\n[{combo_idx}/{total_combinations}] Testing model='{model}', thinking='{thinking}'...")

                for run_i in range(1, RUNS_PER_COMBINATION + 1):
                    res = execute_single_stream(client, model, headers, payload)

                    if res.success and res.ttft_s is not None and res.total_time_s is not None:
                        summary.successes += 1
                        summary.ttfts.append(res.ttft_s)
                        summary.total_times.append(res.total_time_s)
                        print(f"  Run {run_i}: TTFT = {res.ttft_s * 1000.0:.0f} ms, Total = {res.total_time_s * 1000.0:.0f} ms")
                    else:
                        err = res.error_code or "FAILED"
                        summary.error_codes.add(err)
                        print(f"  Run {run_i}: Failed ({err})")

                        # If combination is unsupported (HTTP 400), record and proceed to next combination
                        if err == "unsupported":
                            print("  -> Combination returned HTTP 400. Recording as 'unsupported' and continuing.")
                            break

                    if run_i < RUNS_PER_COMBINATION:
                        time.sleep(PAUSE_BETWEEN_RUNS_S)

                summaries.append(summary)

    return summaries


def format_table(summaries: list[CombinationSummary]) -> str:
    """Format benchmark results into a clean table sorted by median TTFT."""
    # Sort: combinations with successes by median TTFT ascending; failures at the bottom
    def sort_key(s: CombinationSummary) -> tuple[int, float]:
        if s.successes > 0 and s.median_ttft_ms is not None:
            return (0, s.median_ttft_ms)
        return (1, float("inf"))

    sorted_summaries = sorted(summaries, key=sort_key)

    headers = ["Model", "Thinking", "Successes", "Median TTFT", "Max TTFT", "Error Codes"]
    rows: list[list[str]] = []

    for s in sorted_summaries:
        success_str = f"{s.successes}/{s.total_runs}"
        med_str = f"{s.median_ttft_ms:.0f} ms" if s.median_ttft_ms is not None else "N/A"
        max_str = f"{s.max_ttft_ms:.0f} ms" if s.max_ttft_ms is not None else "N/A"
        err_str = ", ".join(sorted(s.error_codes)) if s.error_codes else "-"

        rows.append([s.model, s.thinking_level, success_str, med_str, max_str, err_str])

    # Calculate column widths
    col_widths = [len(h) for h in headers]
    for row in rows:
        for i, val in enumerate(row):
            col_widths[i] = max(col_widths[i], len(val))

    def make_divider(char: str = "-") -> str:
        return "+" + "+".join(char * (w + 2) for w in col_widths) + "+"

    def make_row(cells: list[str]) -> str:
        return "| " + " | ".join(val.ljust(col_widths[i]) for i, val in enumerate(cells)) + " |"

    lines = [
        make_divider("-"),
        make_row(headers),
        make_divider("="),
    ]
    for row in rows:
        lines.append(make_row(row))
    lines.append(make_divider("-"))

    return "\n".join(lines)


def get_recommendation(summaries: list[CombinationSummary]) -> str:
    """Generate a one-line recommendation of the fastest reliable combination."""
    # Reliable combination: full success rate (or highest available)
    reliable = [s for s in summaries if s.successes == s.total_runs and s.median_ttft_ms is not None]
    if reliable:
        reliable.sort(key=lambda s: s.median_ttft_ms or float("inf"))
        best = reliable[0]
        return (
            f"Recommendation: The fastest reliable combination is '{best.model}' "
            f"with thinking='{best.thinking_level}' (median TTFT: {best.median_ttft_ms:.0f} ms, max TTFT: {best.max_ttft_ms:.0f} ms)."
        )

    # Partial successes fallback
    any_success = [s for s in summaries if s.successes > 0 and s.median_ttft_ms is not None]
    if any_success:
        any_success.sort(key=lambda s: (-s.successes, s.median_ttft_ms or float("inf")))
        best = any_success[0]
        return (
            f"Recommendation: The best performing combination with partial availability is '{best.model}' "
            f"with thinking='{best.thinking_level}' ({best.successes}/{best.total_runs} successes, median TTFT: {best.median_ttft_ms:.0f} ms)."
        )

    return "Recommendation: No candidate combination succeeded. Please verify model availability, network access, and quota limits."


def main() -> None:
    summaries = run_benchmark()
    table = format_table(summaries)
    recommendation = get_recommendation(summaries)

    print("\n" + table)
    print("\n" + recommendation + "\n")


if __name__ == "__main__":
    main()

