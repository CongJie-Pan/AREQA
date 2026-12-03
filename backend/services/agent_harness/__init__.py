"""Bounded agent harness: a small tool loop for learner-chosen agentic routes.

The harness is not an answering agent. A deterministic route (``turn_plan``)
decides when it runs and which tool tags it may use; inside those limits the
model chooses its next tool call. Results are evidence (for example page-cited
reading notes) that the existing teaching answer pipeline consumes.
"""

from services.agent_harness.loop import HarnessError, run_harness
from services.agent_harness.registry import ToolRegistry
from services.agent_harness.types import (
    HarnessBudget,
    HarnessResult,
    HarnessStep,
    ToolResult,
    ToolSpec,
)

__all__ = [
    "HarnessBudget",
    "HarnessError",
    "HarnessResult",
    "HarnessStep",
    "ToolRegistry",
    "ToolResult",
    "ToolSpec",
    "run_harness",
]
