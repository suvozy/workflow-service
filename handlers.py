"""
Step handler registry.

Each handler is a plain function:

    def my_handler(step_input: dict, context: dict) -> dict:
        ...

- `step_input`  — the static input baked into the workflow definition for this step.
- `context`     — a dict containing the initial execution input plus the merged
                  outputs of every previously completed step.

The returned dict becomes the step's `output` and is also merged into `context`
for subsequent steps to read.

Unknown step names fall back to `_noop`, which echoes the input and reports ok.
To extend the service with new step types, add entries to _REGISTRY or call
`register_handler` at startup.
"""

from __future__ import annotations

from typing import Any, Callable

StepHandler = Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]


# ── Built-in handlers ──────────────────────────────────────────────────────────


def _validate(step_input: dict, context: dict) -> dict:
    """Validate a contract, reading contractId from input or context."""
    contract_id = step_input.get("contractId") or context.get("contractId", "unknown")
    return {"valid": True, "contractId": contract_id}


def _approve(step_input: dict, context: dict) -> dict:
    """Auto-approve; a real implementation would check rules or call an external service."""
    return {"approvedBy": "system"}


def _execute(step_input: dict, context: dict) -> dict:
    """Execute the workflow action; returns success."""
    return {"result": "success"}


def _noop(step_input: dict, context: dict) -> dict:
    """
    Default handler for unrecognised step names.
    Passes input straight through so pipelines with custom steps still run.
    """
    return {"status": "ok", **step_input}


# ── Registry ───────────────────────────────────────────────────────────────────

_REGISTRY: dict[str, StepHandler] = {
    "validate": _validate,
    "approve": _approve,
    "execute": _execute,
}


def get_handler(step_name: str) -> StepHandler:
    """Return the handler for *step_name*, or the noop fallback."""
    return _REGISTRY.get(step_name, _noop)


def register_handler(step_name: str, handler: StepHandler) -> None:
    """Register (or replace) a handler at runtime — useful for tests or plugins."""
    _REGISTRY[step_name] = handler
