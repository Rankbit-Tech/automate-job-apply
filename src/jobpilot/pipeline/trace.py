"""What the pipeline did to one row, step by step, with timings.

When a run reports "no matching role" for a company you know is hiring, the useful question
is which step gave up — discovery, role selection, or the fill — and how long each took
before it did. A status alone cannot answer that.

The step context manager records failures and then re-raises. A tracer that swallowed the
exception it was recording would be worse than no tracer at all.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field


@dataclass(slots=True)
class TraceStep:
    name: str
    duration_ms: int = 0
    detail: str | None = None
    failed: bool = False

    def note(self, detail: str) -> None:
        """Record what this step decided, to be read back later."""
        self.detail = detail

    def describe(self) -> str:
        seconds = self.duration_ms / 1000
        text = f"{self.name} {seconds:.1f}s"
        if self.failed:
            text += " FAILED"
        if self.detail:
            text += f" — {self.detail}"
        return text


@dataclass(slots=True)
class RunTrace:
    steps: list[TraceStep] = field(default_factory=list)

    @asynccontextmanager
    async def step(self, name: str) -> AsyncIterator[TraceStep]:
        """Time one step. Records a failure, then lets the exception through."""
        entry = TraceStep(name=name)
        self.steps.append(entry)
        started = time.perf_counter()
        try:
            yield entry
        except Exception as exc:
            entry.failed = True
            entry.detail = f"{type(exc).__name__}: {exc}"[:200]
            raise
        finally:
            entry.duration_ms = int((time.perf_counter() - started) * 1000)

    @property
    def total_ms(self) -> int:
        return sum(step.duration_ms for step in self.steps)

    def slowest(self) -> TraceStep | None:
        return max(self.steps, key=lambda s: s.duration_ms, default=None)

    def as_json(self) -> str:
        return json.dumps(
            [
                {
                    "name": s.name,
                    "duration_ms": s.duration_ms,
                    "detail": s.detail,
                    "failed": s.failed,
                }
                for s in self.steps
            ]
        )


def format_trace(trace: RunTrace) -> str:
    """One line per step, for a log or a terminal."""
    if not trace.steps:
        return "no steps recorded"
    body = "\n".join(f"  {step.describe()}" for step in trace.steps)
    return f"{body}\n  total {trace.total_ms / 1000:.1f}s"
