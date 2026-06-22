"""
Workflow Execution Service — FastAPI entry point.

API surface
───────────
  POST   /workflows                          Create a workflow definition
  GET    /workflows/{workflowId}             Retrieve a definition
  POST   /workflows/{workflowId}/executions  Trigger an execution  (202 Accepted)
  GET    /executions/{executionId}           Poll execution state + step detail
  GET    /workflows/{workflowId}/executions  List all executions for a workflow

Execution is asynchronous: the POST returns immediately with the execution in
"pending" state and a background task drives the steps. Clients poll the GET
endpoint for live status.
"""

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request

from executor import WorkflowExecutor
from models import ExecuteRequest, WorkflowDefinition, WorkflowExecution
from store import InMemoryStore

app = FastAPI(
    title="Workflow Execution Service",
    description="Minimal service for defining and executing ordered step workflows.",
    version="0.1.0",
)


@app.get("/", include_in_schema=False)
def root():
    """Health check / discovery endpoint."""
    return {
        "service": "workflow-execution-service",
        "version": "0.1.0",
        "status": "ok",
        "docs": "/docs",
        "endpoints": [
            "POST   /workflows",
            "GET    /workflows/{workflowId}",
            "POST   /workflows/{workflowId}/executions",
            "GET    /executions/{executionId}",
            "GET    /workflows/{workflowId}/executions",
        ],
    }

# Module-level singletons — acceptable for a single-process service.
# For multi-process deployments, replace with a shared durable store.
_store = InMemoryStore()
_executor = WorkflowExecutor(_store)


# ── Workflow endpoints ─────────────────────────────────────────────────────────


@app.post("/workflows", response_model=WorkflowDefinition, status_code=201)
def create_workflow(workflow: WorkflowDefinition) -> WorkflowDefinition:
    """Store a new workflow definition. Returns 409 if the ID already exists."""
    if _store.workflow_exists(workflow.workflowId):
        raise HTTPException(
            status_code=409,
            detail=f"Workflow '{workflow.workflowId}' already exists.",
        )
    _store.save_workflow(workflow)
    return workflow


@app.get("/workflows/{workflow_id}", response_model=WorkflowDefinition)
def get_workflow(workflow_id: str) -> WorkflowDefinition:
    """Retrieve a workflow definition by ID."""
    workflow = _store.get_workflow(workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    return workflow


# ── Execution endpoints ────────────────────────────────────────────────────────


@app.post(
    "/workflows/{workflow_id}/executions",
    response_model=WorkflowExecution,
    status_code=202,
)
def start_execution(
    workflow_id: str,
    body: ExecuteRequest,
    background_tasks: BackgroundTasks,
) -> WorkflowExecution:
    """
    Trigger a new execution of the named workflow.

    Returns 202 Accepted with the execution in *pending* state.
    Steps run in a background task; poll GET /executions/{executionId} for progress.

    Optional body: `{"input": {"key": "value"}}` to inject runtime context
    that all steps can read (e.g. a contractId not known at definition time).
    """
    workflow = _store.get_workflow(workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="Workflow not found.")

    execution = _executor.create_execution(workflow)
    background_tasks.add_task(_executor.run, execution.executionId, body.input)
    return execution


@app.get("/executions/{execution_id}", response_model=WorkflowExecution)
def get_execution(execution_id: str) -> WorkflowExecution:
    """
    Return the current state of an execution.

    Includes top-level status, currentStep index, and per-step detail
    (status, input, output, timing, error).
    """
    execution = _store.get_execution(execution_id)
    if execution is None:
        raise HTTPException(status_code=404, detail="Execution not found.")
    return execution


@app.get(
    "/workflows/{workflow_id}/executions",
    response_model=list[WorkflowExecution],
)
def list_executions(workflow_id: str) -> list[WorkflowExecution]:
    """Return all executions (past and current) for a workflow, oldest first."""
    if not _store.workflow_exists(workflow_id):
        raise HTTPException(status_code=404, detail="Workflow not found.")
    return _store.list_executions_for_workflow(workflow_id)
