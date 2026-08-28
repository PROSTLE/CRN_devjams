"""
tests/test_safety_gate_latency.py — Section 19: "The safety gate's
combined latency for all three checks has been measured, not assumed,
and is under 200ms." This actually runs the async orchestration in
middleware/safety_gate.py and asserts on the measured elapsed time.
"""

import asyncio

import pytest

from config import settings
from middleware.safety_gate import run_safety_gate_concurrently


@pytest.mark.asyncio
async def test_safety_gate_latency_under_budget():
    result = await run_safety_gate_concurrently(
        context_segments=["I had a fine day, nothing much happened"],
        delta2_R=-0.05,
        suppression_index=0.2,
    )
    assert result.within_budget is True
    assert result.latency_ms < settings.SAFETY_GATE_LATENCY_BUDGET_MS


@pytest.mark.asyncio
async def test_safety_gate_latency_measured_across_many_runs():
    """Run repeatedly to catch any accidental I/O or blocking call that
    only shows up under repeated invocation (e.g. a leaked file handle
    or accumulating state)."""
    latencies = []
    for _ in range(50):
        result = await run_safety_gate_concurrently(
            context_segments=["I want to hurt myself"], delta2_R=-0.2, suppression_index=0.6
        )
        latencies.append(result.latency_ms)
    assert max(latencies) < settings.SAFETY_GATE_LATENCY_BUDGET_MS, (
        f"Max observed latency {max(latencies):.2f}ms exceeded the "
        f"{settings.SAFETY_GATE_LATENCY_BUDGET_MS}ms budget across 50 runs."
    )
