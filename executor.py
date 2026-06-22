"""
Workflow execution engine.

Execution model
───────────────
1. `create_execution` allocates an execution record in "pending" state and
   persists it immediately so callers can begin polling before steps run.

2. `run` is called from a FastAPI background task. It iterates steps in order,
   updating status in the store after each one so GET /executions/:id always
   reflects live progress.

3. Step context
   Each step receives:
     - its own static `input` (from the workflow definition)
     - the shared `context` dict, which starts with the caller's initial input
       and accumulates every prior step's output.

   After a step completes, its output is merged into `context` two ways:
     - Namespaced:  context["validate"]["valid"]   — always unambiguous
     - Flat:        context["valid"]               — convenient shorthand

4. On any step failure the execution transitions to "failed" and remaining
   steps are left in "pending".
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from handlers import get_handler
from models import StepExecution, WorkflowDefinition, WorkflowExecution
from store import InMemoryStore


def _now() -> datetime:
    return datetime.now(timezone.utc)


class WorkflowExecutor:
    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    # ── Public API ─────────────────────────────────────────────────────────

    def create_execution(self, workflow: WorkflowDefinition) -> WorkflowExecution:
        """
        Allocate an execution record without running it yet.
        Returns immediately so the caller can hand the executionId to the client.
        """
        execution = WorkflowExecution(
            executionId=str(uuid.uuid4()),
            workflowId=workflow.workflowId,
            status="pending",
            steps=[
                StepExecution(name=step.name, input=step.input or {})
                for step in workflow.steps
            ],
        )
        self._store.save_execution(execution)
        return execution

    def run(self, execution_id: str, initial_context: dict[str, Any]) -> None:
        """
        Run all steps for *execution_id* sequentially.

        Designed to be called from a background task; updates the store
        after every status change so clients see live progress.
        """
        execution = self._store.get_execution(execution_id)
        if execution is None:
            return  # Guard: execution was deleted between creation and run

        workflow = self._store.get_workflow(execution.workflowId)
        if workflow is None:
            return

        execution.status = "running"
        execution.startedAt = _now()
        self._store.save_execution(execution)

        context: dict[str, Any] = {**initial_context}

        for index, step_def in enumerate(workflow.steps):
            step_exec = execution.steps[index]
            execution.currentStep = index
            step_exec.status = "running"
            step_exec.startedAt = _now()
            self._store.save_execution(execution)

            try:
                handler = get_handler(step_def.name)
                output = handler(step_exec.input, context)

                step_exec.status = "completed"
                step_exec.output = output
                step_exec.completedAt = _now()

                # Make this step's output available to later steps both ways:
                #   context["validate"]["valid"]  — namespaced (unambiguous)
                #   context["valid"]              — flat (convenient shorthand)
                context[step_def.name] = output
                context.update(output)

            except Exception as exc:  # noqa: BLE001
                step_exec.status = "failed"
                step_exec.error = str(exc)
                step_exec.completedAt = _now()
                execution.status = "failed"
                execution.completedAt = _now()
                self._store.save_execution(execution)
                return  # Remaining steps stay "pending"

            self._store.save_execution(execution)

        execution.status = "completed"
        execution.completedAt = _now()
        self._store.save_execution(execution)
