"""A record of what the pipeline actually did to each row, and how long it took.

When a run produces "no matching role" for a company you know is hiring, the useful question
is which step gave up — discovery, role selection, or the fill. Without timings and step
boundaries the only evidence is a status and a shrug.

Deliberately built on the events table that already exists rather than a new column: events
are already append-only, already per-application, and already shown in the dashboard.
"""

from __future__ import annotations

from jobpilot.pipeline.trace import RunTrace, TraceStep, format_trace


async def test_a_step_records_its_name_and_duration() -> None:
    trace = RunTrace()

    async with trace.step("discovery"):
        pass

    assert [s.name for s in trace.steps] == ["discovery"]
    assert trace.steps[0].duration_ms >= 0


async def test_steps_are_kept_in_the_order_they_ran() -> None:
    trace = RunTrace()

    async with trace.step("discovery"):
        pass
    async with trace.step("pick role"):
        pass
    async with trace.step("fill"):
        pass

    assert [s.name for s in trace.steps] == ["discovery", "pick role", "fill"]


async def test_a_step_can_record_what_it_decided() -> None:
    trace = RunTrace()

    async with trace.step("pick role") as step:
        step.note("SOC Analyst, high fit")

    assert trace.steps[0].detail == "SOC Analyst, high fit"


async def test_a_failing_step_is_recorded_and_the_error_still_propagates() -> None:
    """A trace that swallows the exception it was recording would be worse than none."""
    trace = RunTrace()

    try:
        async with trace.step("fill"):
            raise RuntimeError("navigation failed")
    except RuntimeError:
        pass

    assert trace.steps[0].failed
    assert "navigation failed" in (trace.steps[0].detail or "")


async def test_a_successful_step_is_not_marked_failed() -> None:
    trace = RunTrace()

    async with trace.step("fill"):
        pass

    assert not trace.steps[0].failed


async def test_the_total_is_the_sum_of_the_steps() -> None:
    trace = RunTrace()

    async with trace.step("a"):
        pass
    async with trace.step("b"):
        pass

    assert trace.total_ms >= sum(s.duration_ms for s in trace.steps) - 1


async def test_the_slowest_step_is_identifiable() -> None:
    """The first question about a slow run is always which step ate the time."""
    trace = RunTrace()
    trace.steps.extend(
        [
            TraceStep(name="discovery", duration_ms=40),
            TraceStep(name="fill", duration_ms=9000),
            TraceStep(name="research", duration_ms=300),
        ]
    )

    assert trace.slowest().name == "fill"


def test_an_empty_trace_has_no_slowest_step() -> None:
    assert RunTrace().slowest() is None


def test_the_trace_renders_as_a_readable_line() -> None:
    trace = RunTrace()
    trace.steps.extend(
        [
            TraceStep(name="discovery", duration_ms=1200),
            TraceStep(name="fill", duration_ms=8000, detail="12/12 fields"),
        ]
    )

    rendered = format_trace(trace)

    assert "discovery" in rendered
    assert "1.2s" in rendered
    assert "12/12 fields" in rendered


def test_a_failed_step_is_marked_in_the_rendering() -> None:
    trace = RunTrace()
    trace.steps.append(TraceStep(name="fill", duration_ms=10, failed=True, detail="timeout"))

    assert "failed" in format_trace(trace).casefold()


def test_the_trace_serialises_for_storage() -> None:
    trace = RunTrace()
    trace.steps.append(TraceStep(name="fill", duration_ms=8000, detail="12/12 fields"))

    payload = trace.as_json()

    assert '"fill"' in payload
    assert "8000" in payload
