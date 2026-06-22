from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class StepDefinition(BaseModel):
    """A single step in a workflow definition."""

    name: str
    input: dict[str, Any] = Field(
        default_factory=dict,
        description="Static input values baked into the workflow definition.",
    )


class WorkflowDefinition(BaseModel):
    """An ordered sequence of named steps stored under a unique ID."""

    workflowId: str
    steps: list[StepDefinition]


class StepExecution(BaseModel):
    """Runtime state for one step within a workflow execution."""

    name: str
    status: str = "pending"  # pending | running | completed | failed
    input: dict[str, Any] = Field(default_factory=dict)
    output: dict[str, Any] = Field(default_factory=dict)
    startedAt: Optional[datetime] = None
    completedAt: Optional[datetime] = None
    error: Optional[str] = None


class WorkflowExecution(BaseModel):
    """Complete runtime record of one workflow execution."""

    executionId: str
    workflowId: str
    status: str = "pending"  # pending | running | completed | failed
    currentStep: Optional[int] = None
    steps: list[StepExecution] = Field(default_factory=list)
    startedAt: Optional[datetime] = None
    completedAt: Optional[datetime] = None


class ExecuteRequest(BaseModel):
    """Optional body when triggering an execution."""

    input: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Key/value pairs seeded into the execution context before the first "
            "step runs. Useful for passing runtime data not known at definition time."
        ),
    )
