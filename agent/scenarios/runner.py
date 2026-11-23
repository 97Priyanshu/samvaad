"""Scripted scenario test harness for Samvaad voice receptionist agent.

Executes conversational scenarios in text mode against the real persona,
tools, and Gemini LLM. Evaluates tool calls, forbidden tools, and expected
substrings. Measures TTFT and total response latencies, supports retries,
and generates agent/scenarios/RESULTS.md.
"""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
import os
from pathlib import Path
import sys
import time
from typing import Any

import yaml

# Ensure agent directory is in sys.path so imports work whether run from repo root or agent/
CURRENT_DIR = Path(__file__).resolve().parent
AGENT_DIR = CURRENT_DIR.parent
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from clinic_client import ClinicClient
from config import get_config
from livekit.agents import AgentSession
from livekit.plugins import google
from main import SamvaadReceptionist, create_agent_session

logger = logging.getLogger("samvaad.scenarios")


# ============================================================================
# Math & Metric Helpers
# ============================================================================


def calculate_percentile(values: list[float], percentile: float) -> float:
    """Calculate the given percentile (0-100) of a list of floats using linear interpolation.

    Args:
        values: List of numerical values.
        percentile: Percentile value between 0.0 and 100.0.

    Returns:
        The calculated percentile value as a float, rounded to 3 decimal places.
        Returns 0.0 if the input list is empty.
    """
    if not values:
        return 0.0
    if len(values) == 1:
        return round(values[0], 3)

    sorted_values = sorted(values)
    k = (len(sorted_values) - 1) * (percentile / 100.0)
    f = int(k)
    c = min(f + 1, len(sorted_values) - 1)
    d = k - f
    result = sorted_values[f] + d * (sorted_values[c] - sorted_values[f])
    return round(result, 3)


# ============================================================================
# Expectation Evaluation
# ============================================================================


def check_expectations(
    tools_called: list[str],
    final_reply: str,
    expectations: dict[str, Any],
) -> tuple[bool, list[str]]:
    """Verify tool call and reply substring expectations for a scenario.

    Args:
        tools_called: Names of tools called during the session.
        final_reply: Text output of the final assistant turn.
        expectations: Dictionary containing required_tools, forbidden_tools,
                      and expected_substrings.

    Returns:
        A tuple of (passed: bool, failure_reasons: list[str]).
    """
    failures: list[str] = []

    # 1. Required tools
    required = expectations.get("required_tools") or []
    for tool in required:
        if tool not in tools_called:
            failures.append(f"Missing required tool '{tool}'. (Tools called: {tools_called})")

    # 2. Forbidden tools
    forbidden = expectations.get("forbidden_tools") or []
    for tool in forbidden:
        if tool in tools_called:
            failures.append(f"Forbidden tool '{tool}' was called.")

    # 3. Expected substrings (any-of check)
    expected_substrings = expectations.get("expected_substrings") or []
    if expected_substrings:
        lower_reply = (final_reply or "").lower()
        matched = any(sub.lower() in lower_reply for sub in expected_substrings)
        if not matched:
            failures.append(
                f"None of expected substrings {expected_substrings} appeared in final reply: '{final_reply}'"
            )

    return (len(failures) == 0, failures)


# ============================================================================
# Scenario Definition & Result Data Structures
# ============================================================================


@dataclass
class ScenarioResult:
    """Result of running a single scenario."""

    id: str
    category: str
    passed: bool
    is_flaky: bool = False
    attempts: int = 1
    tools_called: list[str] = field(default_factory=list)
    final_reply: str = ""
    ttft_values: list[float] = field(default_factory=list)
    total_latencies: list[float] = field(default_factory=list)
    failure_reasons: list[str] = field(default_factory=list)

    @property
    def median_ttft(self) -> float:
        return calculate_percentile(self.ttft_values, 50.0)

    @property
    def median_latency(self) -> float:
        return calculate_percentile(self.total_latencies, 50.0)

    @property
    def p95_latency(self) -> float:
        return calculate_percentile(self.total_latencies, 95.0)


def load_scenarios(path: Path | str) -> list[dict[str, Any]]:
    """Load scenario definitions from a YAML or JSON file."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Scenario file not found: {p}")
    content = p.read_text(encoding="utf-8")
    data = yaml.safe_load(content)
    if isinstance(data, dict):
        return data.get("scenarios", [])
    if isinstance(data, list):
        return data
    return []


# ============================================================================
# Scenario Seeding & Independence
# ============================================================================


async def seed_scenario_data(client: ClinicClient, setup: dict[str, Any]) -> None:
    """Seed test data for a scenario through ClinicClient for test independence."""
    setup_type = setup.get("type")

    if setup_type == "seed_appointment":
        phone = setup.get("phone", "+919826122222")
        name = setup.get("name", "Test Patient")
        doc_id = setup.get("doctor_id", 1)

        # Check if appointment already exists for this phone
        try:
            existing = await client.get_upcoming_appointments(phone)
            if existing:
                return
        except Exception:
            pass

        # Book next available slot tomorrow or day after
        tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
        try:
            slots = await client.get_available_slots(doctor_id=doc_id, date=tomorrow)
            if not slots:
                day_after = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d")
                slots = await client.get_available_slots(doctor_id=doc_id, date=day_after)

            if slots:
                await client.book_appointment(
                    doctor_id=doc_id,
                    start_time=slots[0],
                    patient_name=name,
                    patient_phone=phone,
                )
        except Exception as exc:
            logger.warning("Seeding appointment for %s failed: %s", phone, exc)

    elif setup_type == "seed_conflict_slot":
        phone = setup.get("phone", "+919826199999")
        name = setup.get("name", "Conflict Patient")
        doc_id = setup.get("doctor_id", 1)
        tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
        try:
            slots = await client.get_available_slots(doctor_id=doc_id, date=tomorrow)
            if slots:
                await client.book_appointment(
                    doctor_id=doc_id,
                    start_time=slots[0],
                    patient_name=name,
                    patient_phone=phone,
                )
        except Exception:
            pass


# ============================================================================
# Scenario Runner Engine
# ============================================================================


class ScenarioRunner:
    """Orchestrates test scenarios in text mode against SamvaadReceptionist."""

    def __init__(
        self,
        config: Any | None = None,
        max_retries: int = 1,
        delay_seconds: float = 4.0,
        results_file: Path | str | None = None,
    ) -> None:
        self.config = config or get_config()
        self.max_retries = max_retries
        self.delay_seconds = delay_seconds
        self.results_file = Path(results_file or CURRENT_DIR / "RESULTS.md")

    async def run_single_attempt(
        self,
        scenario: dict[str, Any],
    ) -> tuple[bool, list[str], str, list[float], list[float], list[str]]:
        """Run one conversational attempt for a scenario.

        Returns:
            (passed, tools_called, final_reply, ttft_values, total_latencies, failure_reasons)
        """
        is_backend_down = bool(scenario.get("backend_down", False))

        # Setup client
        if is_backend_down:
            client = ClinicClient(base_url="http://127.0.0.1:59999")
        else:
            client = ClinicClient()

        tools_called: list[str] = []
        ttft_values: list[float] = []
        total_latencies: list[float] = []
        final_reply = ""
        failures: list[str] = []

        try:
            # Seed test data if not simulating backend outage
            if not is_backend_down and "setup" in scenario and scenario["setup"]:
                await seed_scenario_data(client, scenario["setup"])

            # Instantiate receptionist agent with the client
            agent = SamvaadReceptionist(client=client)

            # LLM plugin configuration
            llm_plugin = google.LLM(
                model=self.config.GEMINI_MODEL,
                api_key=self.config.GEMINI_API_KEY,
                max_output_tokens=self.config.GEMINI_MAX_OUTPUT_TOKENS,
                thinking_config={"thinking_level": self.config.GEMINI_THINKING_LEVEL},
            )

            # Text-mode AgentSession with same connect options and timeouts as main.py
            session = create_agent_session(
                llm=llm_plugin,
                config=self.config,
            )
            await session.start(agent)

            turns: list[str] = scenario.get("turns", [])
            for turn_text in turns:
                t0 = time.perf_counter()
                run_result = await session.run(user_input=turn_text)
                t1 = time.perf_counter()
                turn_total = round(t1 - t0, 3)
                total_latencies.append(turn_total)

                turn_ttft: float | None = None
                for ev in run_result.events:
                    ev_type = getattr(ev, "type", None)
                    item = getattr(ev, "item", None)

                    if ev_type == "function_call" and item is not None:
                        tool_name = getattr(item, "name", None)
                        if tool_name and tool_name not in tools_called:
                            tools_called.append(tool_name)

                    elif ev_type == "message" and item is not None:
                        if getattr(item, "role", "") == "assistant":
                            content = getattr(item, "content", [])
                            if isinstance(content, list):
                                final_reply = " ".join(str(c) for c in content)
                            else:
                                final_reply = str(content)

                            metrics = getattr(item, "metrics", {}) or {}
                            ttft = metrics.get("llm_node_ttft")
                            if ttft is not None:
                                turn_ttft = round(float(ttft), 3)

                if turn_ttft is not None:
                    ttft_values.append(turn_ttft)
                else:
                    ttft_values.append(turn_total)

            await session.aclose()

            # Verify expectations
            passed, reasons = check_expectations(
                tools_called=tools_called,
                final_reply=final_reply,
                expectations=scenario.get("expectations", {}),
            )
            return (passed, tools_called, final_reply, ttft_values, total_latencies, reasons)

        except Exception as exc:
            failures.append(f"Scenario execution exception: {exc}")
            return (False, tools_called, final_reply, ttft_values, total_latencies, failures)
        finally:
            await client.aclose()

    async def run_scenario(self, scenario: dict[str, Any]) -> ScenarioResult:
        """Run a scenario with retry support for flaky cases."""
        scenario_id = scenario.get("id", "unknown")
        category = scenario.get("category", "general")

        passed, tools, reply, ttfts, latencies, reasons = await self.run_single_attempt(scenario)

        # Retry once if failed
        is_flaky = False
        attempts = 1
        if not passed and self.max_retries > 0:
            logger.info("Retrying scenario '%s' (attempt 2)...", scenario_id)
            # If failed with rate limit apology, sleep longer to clear quota window
            is_rate_limited = "तकनीकी समस्या" in (reply or "") and not scenario.get("backend_down")
            retry_wait = 22.0 if is_rate_limited else 2.0
            await asyncio.sleep(retry_wait)
            p2, t2, r2, tt2, lat2, re2 = await self.run_single_attempt(scenario)
            attempts = 2
            if p2:
                is_flaky = True
                passed = True
                tools, reply, ttfts, latencies, reasons = t2, r2, tt2, lat2, []
            else:
                reasons = re2

        return ScenarioResult(
            id=scenario_id,
            category=category,
            passed=passed,
            is_flaky=is_flaky,
            attempts=attempts,
            tools_called=tools,
            final_reply=reply,
            ttft_values=ttfts,
            total_latencies=latencies,
            failure_reasons=reasons,
        )

    async def run_all(
        self,
        scenarios: list[dict[str, Any]],
        filter_id: str | None = None,
        filter_category: str | None = None,
    ) -> list[ScenarioResult]:
        """Execute all matching scenarios sequentially."""
        filtered = scenarios
        if filter_id:
            filtered = [s for s in filtered if s.get("id") == filter_id]
        if filter_category:
            filtered = [s for s in filtered if s.get("category") == filter_category]

        print(f"\n============================================================")
        print(f"Running {len(filtered)} Samvaad Voice Receptionist Scenario Tests")
        print(f"Model: {self.config.GEMINI_MODEL} | Max Output Tokens: {self.config.GEMINI_MAX_OUTPUT_TOKENS}")
        print(f"============================================================\n")

        results: list[ScenarioResult] = []
        for i, sc in enumerate(filtered, 1):
            sc_id = sc.get("id")
            sc_cat = sc.get("category")
            print(f"[{i:02d}/{len(filtered):02d}] Running {sc_id} ({sc_cat})...", end=" ", flush=True)

            res = await self.run_scenario(sc)
            results.append(res)

            status_str = "PASS" if res.passed else "FAIL"
            if res.is_flaky:
                status_str = "PASS (FLAKY)"
            print(f"{status_str} [TTFT: {res.median_ttft:.2f}s, Total: {res.median_latency:.2f}s]")

            # Pause between scenarios to respect Gemini Free Tier 15 RPM rate limits
            if i < len(filtered) and self.delay_seconds > 0:
                await asyncio.sleep(self.delay_seconds)

        # Generate markdown report
        self.generate_report(results)
        return results

    def generate_report(self, results: list[ScenarioResult]) -> str:
        """Generate and save RESULTS.md report."""
        total = len(results)
        passed_count = sum(1 for r in results if r.passed)
        flaky_count = sum(1 for r in results if r.is_flaky)
        pass_rate = (passed_count / total * 100.0) if total else 0.0

        all_ttft = [t for r in results for t in r.ttft_values]
        all_latencies = [l for r in results for l in r.total_latencies]

        median_ttft = calculate_percentile(all_ttft, 50.0)
        p95_ttft = calculate_percentile(all_ttft, 95.0)
        median_lat = calculate_percentile(all_latencies, 50.0)
        p95_lat = calculate_percentile(all_latencies, 95.0)

        flaky_scenarios = [r.id for r in results if r.is_flaky]
        failing_scenarios = [r for r in results if not r.passed]

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        lines = [
            "# Voice Agent Scripted Scenario Test Results",
            "",
            f"- **Execution Date**: {now_str}",
            f"- **Model**: `{self.config.GEMINI_MODEL}`",
            f"- **Scenarios Executed**: {total}",
            f"- **Passed**: {passed_count}/{total} (**{pass_rate:.1f}%**)",
            f"- **Flaky Scenarios**: {len(flaky_scenarios)} ({', '.join(flaky_scenarios) if flaky_scenarios else 'None'})",
            f"- **Median TTFT**: {median_ttft:.2f} s (P95: {p95_ttft:.2f} s)",
            f"- **Median Total Latency**: {median_lat:.2f} s (P95: {p95_lat:.2f} s)",
            "",
            "## Results Table",
            "",
            "| ID | Category | Status | Flaky | Median TTFT (s) | Median Total (s) | P95 Total (s) | Tools Called | Final Reply |",
            "|---|---|---|---|---|---|---|---|---|",
        ]

        for r in results:
            status_text = "PASS" if r.passed else "**FAIL**"
            flaky_text = "Yes" if r.is_flaky else "No"
            tools_str = ", ".join(r.tools_called) if r.tools_called else "None"
            # Clean reply text for markdown table (escape pipes and newlines)
            clean_reply = (r.final_reply or "").replace("|", "\\|").replace("\n", " ").strip()
            if len(clean_reply) > 80:
                clean_reply = clean_reply[:77] + "..."
            lines.append(
                f"| `{r.id}` | {r.category} | {status_text} | {flaky_text} | "
                f"{r.median_ttft:.2f} | {r.median_latency:.2f} | {r.p95_latency:.2f} | "
                f"`{tools_str}` | {clean_reply} |"
            )

        if failing_scenarios:
            lines.extend([
                "",
                "## Failures Detail",
                "",
            ])
            for fr in failing_scenarios:
                lines.append(f"### `{fr.id}` ({fr.category})")
                for reason in fr.failure_reasons:
                    lines.append(f"- {reason}")
                lines.append(f"- **Tools Called**: `{fr.tools_called}`")
                lines.append(f"- **Final Reply**: {fr.final_reply}")
                lines.append("")

        report_content = "\n".join(lines) + "\n"
        self.results_file.parent.mkdir(parents=True, exist_ok=True)
        self.results_file.write_text(report_content, encoding="utf-8")
        logger.info("Saved results to %s", self.results_file)
        return report_content


# ============================================================================
# CLI Entrypoint: python -m scenarios.runner
# ============================================================================


def main() -> None:
    """CLI entrypoint for running scenario test harness."""
    parser = argparse.ArgumentParser(description="Samvaad Scripted Scenario Test Runner")
    parser.add_argument(
        "--scenarios-file",
        default=str(CURRENT_DIR / "scenarios.yaml"),
        help="Path to scenarios YAML or JSON file",
    )
    parser.add_argument(
        "--scenario",
        dest="filter_id",
        default=None,
        help="Run a specific scenario by ID",
    )
    parser.add_argument(
        "--category",
        dest="filter_category",
        default=None,
        help="Filter scenarios by category",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=1,
        help="Maximum retries for failed scenarios (default: 1)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=4.0,
        help="Delay in seconds between scenarios to respect API rate limits (default: 4.0)",
    )
    parser.add_argument(
        "--output",
        default=str(CURRENT_DIR / "RESULTS.md"),
        help="Path to write RESULTS.md output",
    )
    args = parser.parse_args()

    scenarios = load_scenarios(args.scenarios_file)
    runner = ScenarioRunner(
        max_retries=args.max_retries,
        delay_seconds=args.delay,
        results_file=args.output,
    )

    results = asyncio.run(
        runner.run_all(
            scenarios=scenarios,
            filter_id=args.filter_id,
            filter_category=args.filter_category,
        )
    )

    total = len(results)
    passed = sum(1 for r in results if r.passed)
    print(f"\nCompleted {total} scenarios. Passed: {passed}/{total} ({(passed/total*100.0) if total else 0:.1f}%)")
    print(f"Results report saved to: {runner.results_file}\n")


if __name__ == "__main__":
    main()

