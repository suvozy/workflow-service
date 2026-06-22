from __future__ import annotations

from threading import Lock
from typing import Optional

from models import WorkflowDefinition, WorkflowExecution


class InMemoryStore:
    """
    Thread-safe in-memory store for workflow definitions and executions.

    Both background-task writes and request-thread reads share the same store
    instance, so a lock guards all mutations.
    """

    def __init__(self) -> None:
        self._workflows: dict[str, WorkflowDefinition] = {}
        self._executions: dict[str, WorkflowExecution] = {}
        # workflowId → ordered list of executionIds for that workflow
        self._workflow_executions: dict[str, list[str]] = {}
        self._lock = Lock()

    # ── Workflow operations ────────────────────────────────────────────────

    def save_workflow(self, workflow: WorkflowDefinition) -> None:
        with self._lock:
            self._workflows[workflow.workflowId] = workflow
            self._workflow_executions.setdefault(workflow.workflowId, [])

    def get_workflow(self, workflow_id: str) -> Optional[WorkflowDefinition]:
        return self._workflows.get(workflow_id)

    def workflow_exists(self, workflow_id: str) -> bool:
        return workflow_id in self._workflows

    # ── Execution operations ───────────────────────────────────────────────

    def save_execution(self, execution: WorkflowExecution) -> None:
        with self._lock:
            self._executions[execution.executionId] = execution
            bucket = self._workflow_executions.setdefault(execution.workflowId, [])
            if execution.executionId not in bucket:
                bucket.append(execution.executionId)

    def get_execution(self, execution_id: str) -> Optional[WorkflowExecution]:
        return self._executions.get(execution_id)

    def list_executions_for_workflow(self, workflow_id: str) -> list[WorkflowExecution]:
        ids = self._workflow_executions.get(workflow_id, [])
        return [self._executions[eid] for eid in ids if eid in self._executions]
