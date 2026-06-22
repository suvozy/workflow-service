"""
Tests for the Workflow Execution Service.

Run with:  pytest tests/ -v

Each test generates a unique workflowId so tests are independent and can run
in any order without sharing state.

Note: FastAPI's TestClient (backed by Starlette) runs BackgroundTasks
synchronously before returning the response, so we can assert final execution
state immediately after the POST that triggers it.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


# ── Helpers ────────────────────────────────────────────────────────────────────


def wid(prefix: str = "wf") -> str:
    """Generate a unique workflow ID for test isolation."""
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def create_contract_workflow(workflow_id: str) -> dict:
    """Create the canonical contract-review workflow and return the response body."""
    payload = {
        "workflowId": workflow_id,
        "steps": [
            {"name": "validate", "input": {"contractId": "123"}},
            {"name": "approve", "input": {}},
            {"name": "execute", "input": {}},
        ],
    }
    res = client.post("/workflows", json=payload)
    assert res.status_code == 201
    return res.json()


# ── Workflow CRUD ──────────────────────────────────────────────────────────────


def test_create_workflow_returns_definition():
    workflow_id = wid()
    create_contract_workflow(workflow_id)
    res = client.get(f"/workflows/{workflow_id}")
    assert res.status_code == 200
    data = res.json()
    assert data["workflowId"] == workflow_id
    assert len(data["steps"]) == 3
    assert data["steps"][0]["name"] == "validate"


def test_create_workflow_duplicate_returns_409():
    workflow_id = wid()
    create_contract_workflow(workflow_id)
    payload = {"workflowId": workflow_id, "steps": [{"name": "validate"}]}
    res = client.post("/workflows", json=payload)
    assert res.status_code == 409


def test_get_unknown_workflow_returns_404():
    res = client.get("/workflows/does-not-exist")
    assert res.status_code == 404


# ── Execution lifecycle ────────────────────────────────────────────────────────


def test_execute_workflow_returns_202_with_execution_id():
    workflow_id = wid()
    create_contract_workflow(workflow_id)
    res = client.post(f"/workflows/{workflow_id}/executions", json={})
    assert res.status_code == 202
    body = res.json()
    assert "executionId" in body
    assert body["workflowId"] == workflow_id


def test_execute_workflow_completes_all_steps():
    workflow_id = wid()
    create_contract_workflow(workflow_id)
    res = client.post(f"/workflows/{workflow_id}/executions", json={})
    exec_id = res.json()["executionId"]

    poll = client.get(f"/executions/{exec_id}")
    assert poll.status_code == 200
    data = poll.json()

    assert data["status"] == "completed"
    assert len(data["steps"]) == 3
    for step in data["steps"]:
        assert step["status"] == "completed", f"Step '{step['name']}' did not complete"
        assert step["startedAt"] is not None
        assert step["completedAt"] is not None


def test_validate_step_output_contains_valid_flag_and_contract_id():
    workflow_id = wid()
    create_contract_workflow(workflow_id)
    res = client.post(f"/workflows/{workflow_id}/executions", json={})
    exec_id = res.json()["executionId"]

    data = client.get(f"/executions/{exec_id}").json()
    validate = next(s for s in data["steps"] if s["name"] == "validate")

    assert validate["output"]["valid"] is True
    assert validate["output"]["contractId"] == "123"


def test_approve_step_output_contains_approvedBy():
    workflow_id = wid()
    create_contract_workflow(workflow_id)
    res = client.post(f"/workflows/{workflow_id}/executions", json={})
    exec_id = res.json()["executionId"]

    data = client.get(f"/executions/{exec_id}").json()
    approve = next(s for s in data["steps"] if s["name"] == "approve")

    assert approve["output"]["approvedBy"] == "system"


def test_execute_step_output_contains_result():
    workflow_id = wid()
    create_contract_workflow(workflow_id)
    res = client.post(f"/workflows/{workflow_id}/executions", json={})
    exec_id = res.json()["executionId"]

    data = client.get(f"/executions/{exec_id}").json()
    execute = next(s for s in data["steps"] if s["name"] == "execute")

    assert execute["output"]["result"] == "success"


# ── Context propagation ────────────────────────────────────────────────────────


def test_initial_context_flows_into_steps():
    """contractId passed via ExecuteRequest.input should reach the validate handler."""
    workflow_id = wid()
    payload = {
        "workflowId": workflow_id,
        "steps": [
            {"name": "validate"},   # no static input — reads from context
            {"name": "approve"},
            {"name": "execute"},
        ],
    }
    client.post("/workflows", json=payload)
    res = client.post(
        f"/workflows/{workflow_id}/executions",
        json={"input": {"contractId": "999"}},
    )
    exec_id = res.json()["executionId"]
    data = client.get(f"/executions/{exec_id}").json()

    validate = next(s for s in data["steps"] if s["name"] == "validate")
    assert validate["output"]["contractId"] == "999"


def test_unknown_step_uses_noop_handler_and_still_completes():
    """Steps with no registered handler should fall back to noop and not fail."""
    workflow_id = wid()
    payload = {
        "workflowId": workflow_id,
        "steps": [{"name": "unknown-custom-step", "input": {"foo": "bar"}}],
    }
    client.post("/workflows", json=payload)
    res = client.post(f"/workflows/{workflow_id}/executions", json={})
    exec_id = res.json()["executionId"]
    data = client.get(f"/executions/{exec_id}").json()

    assert data["status"] == "completed"
    step = data["steps"][0]
    assert step["status"] == "completed"
    assert step["output"]["foo"] == "bar"   # noop echoes input


# ── Execution history ──────────────────────────────────────────────────────────


def test_list_executions_returns_all_for_workflow():
    workflow_id = wid()
    create_contract_workflow(workflow_id)
    client.post(f"/workflows/{workflow_id}/executions", json={})
    client.post(f"/workflows/{workflow_id}/executions", json={})

    res = client.get(f"/workflows/{workflow_id}/executions")
    assert res.status_code == 200
    assert len(res.json()) == 2


def test_list_executions_for_unknown_workflow_returns_404():
    res = client.get("/workflows/ghost-workflow/executions")
    assert res.status_code == 404


def test_get_execution_not_found_returns_404():
    res = client.get("/executions/00000000-0000-0000-0000-000000000000")
    assert res.status_code == 404


def test_execute_unknown_workflow_returns_404():
    res = client.post("/workflows/ghost/executions", json={})
    assert res.status_code == 404


# ── Multiple independent executions ───────────────────────────────────────────


def test_two_executions_are_independent():
    """Each execution gets its own executionId and step records."""
    workflow_id = wid()
    create_contract_workflow(workflow_id)

    res1 = client.post(f"/workflows/{workflow_id}/executions", json={})
    res2 = client.post(f"/workflows/{workflow_id}/executions", json={})

    id1 = res1.json()["executionId"]
    id2 = res2.json()["executionId"]
    assert id1 != id2

    data1 = client.get(f"/executions/{id1}").json()
    data2 = client.get(f"/executions/{id2}").json()
    assert data1["status"] == "completed"
    assert data2["status"] == "completed"
