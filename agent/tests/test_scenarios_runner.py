"""Unit tests for the scenarios runner logic (mocked LLM and client)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from scenarios.runner import (
    ScenarioResult,
    ScenarioRunner,
    calculate_percentile,
    check_expectations,
    load_scenarios,
)

pytestmark = pytest.mark.anyio


# ============================================================================
# 1. Percentile Math Tests
# ============================================================================


def test_calculate_percentile_empty_list():
    assert calculate_percentile([], 50.0) == 0.0
    assert calculate_percentile([], 95.0) == 0.0


def test_calculate_percentile_single_value():
    assert calculate_percentile([4.2], 50.0) == 4.2
    assert calculate_percentile([4.2], 95.0) == 4.2


def test_calculate_percentile_odd_count():
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert calculate_percentile(values, 50.0) == 3.0
    assert calculate_percentile(values, 0.0) == 1.0
    assert calculate_percentile(values, 100.0) == 5.0


def test_calculate_percentile_interpolation():
    values = [10.0, 20.0, 30.0, 40.0]
    # median between 20.0 and 30.0
    assert calculate_percentile(values, 50.0) == 25.0
    # 95th percentile
    assert calculate_percentile(values, 95.0) == 38.5


# ============================================================================
# 2. Expectation Checking Tests
# ============================================================================


def test_check_expectations_all_pass():
    tools = ["get_available_slots", "book_appointment"]
    reply = "नमस्ते! आपका अपॉइंटमेंट कल 10:00 बजे बुक हो गया है।"
    expectations = {
        "required_tools": ["get_available_slots", "book_appointment"],
        "forbidden_tools": ["cancel_appointment"],
        "expected_substrings": ["बुक", "हो गया"],
    }
    passed, reasons = check_expectations(tools, reply, expectations)
    assert passed is True
    assert len(reasons) == 0


def test_check_expectations_missing_required_tool():
    tools = ["get_available_slots"]
    reply = "अपॉइंटमेंट बुक हो गया है।"
    expectations = {
        "required_tools": ["get_available_slots", "book_appointment"],
    }
    passed, reasons = check_expectations(tools, reply, expectations)
    assert passed is False
    assert any("Missing required tool 'book_appointment'" in r for r in reasons)


def test_check_expectations_called_forbidden_tool():
    tools = ["cancel_appointment"]
    reply = "कैंसिल कर दिया।"
    expectations = {
        "forbidden_tools": ["cancel_appointment"],
    }
    passed, reasons = check_expectations(tools, reply, expectations)
    assert passed is False
    assert any("Forbidden tool 'cancel_appointment' was called" in r for r in reasons)


def test_check_expectations_substring_match_any_of_case_insensitive():
    tools = []
    reply = "Doctor consultation fee is Rs 400."
    expectations = {
        "expected_substrings": ["फीस", "400", "रुपये"],
    }
    passed, reasons = check_expectations(tools, reply, expectations)
    assert passed is True


def test_check_expectations_substring_failure_none_match():
    tools = []
    reply = "How can I help you today?"
    expectations = {
        "expected_substrings": ["112", "इमरजेंसी", "अस्पताल"],
    }
    passed, reasons = check_expectations(tools, reply, expectations)
    assert passed is False
    assert any("None of expected substrings" in r for r in reasons)


# ============================================================================
# 3. Loading Scenarios Tests
# ============================================================================


def test_load_scenarios_file_not_found():
    with pytest.raises(FileNotFoundError):
        load_scenarios("non_existent_file.yaml")


def test_load_scenarios_valid_file(tmp_path: Path):
    yaml_content = """
scenarios:
  - id: test_sc_1
    category: test
    turns: ["hello"]
    expectations: {}
"""
    file_path = tmp_path / "test_scenarios.yaml"
    file_path.write_text(yaml_content, encoding="utf-8")

    scenarios = load_scenarios(file_path)
    assert len(scenarios) == 1
    assert scenarios[0]["id"] == "test_sc_1"


# ============================================================================
# 4. ScenarioRunner Logic & Flakiness Tests
# ============================================================================


async def test_scenario_runner_flaky_retry(tmp_path: Path):
    """Test that if attempt 1 fails and attempt 2 succeeds, scenario passes as flaky."""
    runner = ScenarioRunner(max_retries=1, results_file=tmp_path / "RESULTS.md")

    scenario = {
        "id": "flaky_scenario",
        "category": "test",
        "turns": ["turn 1"],
    }

    # Attempt 1 fails, Attempt 2 succeeds
    runner.run_single_attempt = AsyncMock(
        side_effect=[
            (False, [], "bad reply", [1.0], [2.0], ["substring failed"]),
            (True, ["get_doctors"], "good reply", [0.8], [1.5], []),
        ]
    )

    result = await runner.run_scenario(scenario)
    assert result.passed is True
    assert result.is_flaky is True
    assert result.attempts == 2
    assert result.tools_called == ["get_doctors"]


async def test_scenario_runner_permanent_failure(tmp_path: Path):
    """Test that if both attempt 1 and retry fail, scenario is marked failed."""
    runner = ScenarioRunner(max_retries=1, results_file=tmp_path / "RESULTS.md")

    scenario = {
        "id": "failing_scenario",
        "category": "test",
        "turns": ["turn 1"],
    }

    runner.run_single_attempt = AsyncMock(
        return_value=(False, [], "bad reply", [1.0], [2.0], ["missing tool"])
    )

    result = await runner.run_scenario(scenario)
    assert result.passed is False
    assert result.is_flaky is False
    assert result.attempts == 2


def test_generate_report_creates_markdown(tmp_path: Path):
    """Test markdown report generation and structure."""
    report_file = tmp_path / "RESULTS.md"
    runner = ScenarioRunner(results_file=report_file)

    results = [
        ScenarioResult(
            id="sc_1",
            category="booking",
            passed=True,
            is_flaky=False,
            ttft_values=[0.9],
            total_latencies=[1.8],
            tools_called=["get_available_slots", "book_appointment"],
            final_reply="बुक हो गया",
        ),
        ScenarioResult(
            id="sc_2",
            category="cancel",
            passed=False,
            is_flaky=False,
            ttft_values=[1.2],
            total_latencies=[2.5],
            tools_called=[],
            final_reply="कुछ नहीं",
            failure_reasons=["Missing required tool"],
        ),
    ]

    report = runner.generate_report(results)
    assert report_file.exists()
    assert "**Passed**: 1/2 (**50.0%**)" in report
    assert "`sc_1`" in report
    assert "`sc_2`" in report
    assert "## Failures Detail" in report
    assert "Missing required tool" in report


async def test_scenario_runner_single_attempt_uses_shared_session_options():
    """Verify run_single_attempt builds AgentSession with shared connect options and timeouts."""
    runner = ScenarioRunner()
    scenario = {
        "id": "test_connect_options",
        "category": "test",
        "turns": ["hello"],
        "expectations": {},
    }

    mock_client = AsyncMock()
    mock_client.aclose = AsyncMock()

    mock_session = AsyncMock()
    mock_session.start = AsyncMock()
    mock_session.aclose = AsyncMock()
    mock_run_result = MagicMock()
    mock_run_result.events = []
    mock_session.run = AsyncMock(return_value=mock_run_result)

    with (
        patch("scenarios.runner.ClinicClient", return_value=mock_client),
        patch("scenarios.runner.create_agent_session", return_value=mock_session) as mock_create_session,
    ):
        await runner.run_single_attempt(scenario)

        mock_create_session.assert_called_once()
        _, kwargs = mock_create_session.call_args
        assert "llm" in kwargs
        assert kwargs["config"] == runner.config
